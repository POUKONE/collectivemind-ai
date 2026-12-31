"""A fictional business system: synthetic stock, minus the documents recorded in our own database.

Nothing leaves this application. It stands in for a test ERP and is always presented as a test system.
"""

import json
from pathlib import Path
from uuid import uuid4

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from collectivemind.missions.model import Claim
from collectivemind.packs.stock import SUPPLIER, FixtureStock, StockPack
from collectivemind.storage.models import LabDocument
from collectivemind.tools.registry import ActionRefused, Document

_LOCK = 7202  # arbitrary PostgreSQL advisory lock key


class LabLedger(FixtureStock):
    url = "lab://lab-ledger"  # "lab-ledger" is the name to put in WRITE_HOST_ALLOWLIST

    def __init__(self, engine: Engine, path: Path):
        super().__init__(path)
        self.db = engine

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
        return start - s.scalar(used)

    @staticmethod
    def _document(row: LabDocument) -> Document:
        return Document(row.ref, row.kind, row.place, row.sku, row.quantity)
