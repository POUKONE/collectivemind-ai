"""A fictional business system: synthetic stock, minus the documents recorded in our own database.

Nothing leaves this application. It stands in for a test ERP and is always presented as a test system.

    python -m collectivemind.adapters.ledger --reset    # forget every document: the stock is full again
"""

import argparse
import json
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from sqlalchemy import Engine, create_engine, delete, func, select
from sqlalchemy.orm import Session

from collectivemind.config import Settings, WriteForbidden
from collectivemind.missions.model import Claim, Status
from collectivemind.packs.stock import SUPPLIER, FixtureStock, StockPack
from collectivemind.storage.models import LabDocument, Mission, now
from collectivemind.tools.registry import ActionRefused, Document

_LOCK = 7202  # arbitrary PostgreSQL advisory lock key


class LabLedger(FixtureStock):
    url = "lab://lab-ledger"  # "lab-ledger" is the name to put in WRITE_HOST_ALLOWLIST

    def __init__(self, engine: Engine, path: Path, refill_minutes: int = 0):
        super().__init__(path)
        self.db = engine
        self.refill = timedelta(minutes=refill_minutes)  # 0: documents hold the stock until a reset

    def read(self, contract: dict) -> list[Claim]:
        """Same claims as the snapshot, with what is left once earlier documents are deducted."""
        sku = contract["sku"]
        kinds = {StockPack.supply(sku): ("test_order", SUPPLIER)}
        claims = []
        for c in super().read(contract):
            if c.subject.startswith("stock/"):
                kinds[c.subject] = ("reservation", c.subject.split("/")[1])
            if where := kinds.get(c.subject):
                c = Claim(c.subject, self.available(*where, sku), c.unit, c.source)
            claims.append(c)
        return claims

    def available(self, kind: str, place: str, sku: str) -> int:
        with Session(self.db) as s:
            return self._left(s, kind, place, sku)

    def find(self, key: str) -> Document | None:
        with Session(self.db) as s:
            row = s.get(LabDocument, key)
            return row and self._document(row)

    def write(self, key: str, kind: str, place: str, sku: str, quantity: int) -> Document:
        """At most one document per key, never more than what is left."""
        with Session(self.db) as s, s.begin():
            if s.bind.dialect.name == "postgresql":
                s.execute(select(func.pg_advisory_xact_lock(_LOCK)))
            if row := s.get(LabDocument, key):
                doc = self._document(row)
                if (doc.kind, doc.place, doc.sku, doc.quantity) != (kind, place, sku, quantity):
                    raise ActionRefused("key_reused")
                return doc
            prefix = "RES" if kind == "reservation" else "TEST-PO"
            row = LabDocument(
                key=key, ref=f"{prefix}-{uuid4().hex[:10]}", kind=kind, place=place, sku=sku, quantity=quantity
            )
            s.add(row)
            s.flush()  # inserting first makes SQLite take its write lock before we count
            if self._left(s, kind, place, sku) < 0:
                raise ActionRefused("not_enough")
            return self._document(row)

    def _left(self, s: Session, kind: str, place: str, sku: str) -> int:
        data = json.loads(self.path.read_text(encoding="utf-8"))
        start = 0
        if data["request"]["sku"] == sku:
            if kind == "reservation":
                start = data["stock"].get(place, 0)
            elif kind == "test_order" and data["supplier"]["id"] == place:
                start = data["supplier"]["available"]
        used = select(func.coalesce(func.sum(LabDocument.quantity), 0)).where(
            LabDocument.kind == kind, LabDocument.place == place, LabDocument.sku == sku
        )
        if self.refill:  # older documents stay readable, but no longer hold the stock
            used = used.where(LabDocument.created_at > now() - self.refill)
        return start - s.scalar(used)

    def reset(self) -> int:
        """Delete every document. Refused while a mission may still need to read one back."""
        with Session(self.db) as s, s.begin():
            if s.scalar(select(func.count()).where(Mission.status.in_((Status.EXECUTING, Status.VERIFYING)))):
                raise ActionRefused("mission_running")
            return s.execute(delete(LabDocument)).rowcount

    @staticmethod
    def _document(row: LabDocument) -> Document:
        return Document(row.ref, row.kind, row.place, row.sku, row.quantity)


def main(argv: list[str] | None = None, settings: Settings | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m collectivemind.adapters.ledger", description="Fictional ledger.")
    p.add_argument("--reset", action="store_true", required=True, help="delete every fictional document")
    p.parse_args(argv)
    settings = settings or Settings()
    url = settings.database_url.get_secret_value()
    if not url:
        print("DATABASE_URL is missing.")
        return 2
    engine = create_engine(url)
    try:
        settings.check_write(LabLedger.url)
        print(f"{LabLedger(engine, settings.stock_fixture).reset()} fictional documents deleted. The stock is full again.")
        return 0
    except (WriteForbidden, ActionRefused) as e:
        print(f"Refused, nothing deleted: {e}")
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
