"""Who is calling: a registered phone number, and a secret code typed on the keypad by the approver.

A number can be faked, so it never authorises anything alone for the approver. Only a keyed fingerprint of
registered numbers is kept; for other callers, nothing at all.

    python -m collectivemind.missions.identity --add "stock manager"    # asks for the number, without showing it
    python -m collectivemind.missions.identity --list
    python -m collectivemind.missions.identity --remove 1a2b3c4d
"""

import argparse
import getpass
import hashlib
import hmac
import logging
import re
from uuid import uuid4

from sqlalchemy import Engine, create_engine, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from collectivemind.config import Settings
from collectivemind.missions.model import MissionError
from collectivemind.storage.models import Call, Event, KnownCaller, Participant

log = logging.getLogger(__name__)

MAX_CODE_ATTEMPTS = 3  # per call; the daily call cap bounds the rest
TYPE_IT = "Ask them to type their secret code on the phone keypad, and never to say it."


def fingerprint(key: str, number: str) -> str:
    """Without the key, the few billion possible numbers could simply all be tried."""
    if len(key) < 32:
        raise ValueError("CALLER_HASH_KEY must have at least 32 characters")
    return hmac.new(key.encode(), number.encode(), hashlib.sha256).hexdigest()


class Identity:
    def __init__(self, db: Engine, approver: str, pin: str, key: str = "", need_number: bool = True):
        if not re.fullmatch(r"[0-9]{6,12}", pin) or len(set(pin)) < 3:
            raise ValueError("MANAGER_PIN must have 6 to 12 digits, at least 3 of them different")
        if need_number:
            fingerprint(key, "")  # refuse to start with a weak key
        self.db, self.approver, self.pin, self.key, self.need_number = db, approver, pin, key, need_number

    def recognise(self, call_sid: str, number: str, attestation: str = "") -> None:
        """Remember which roles this phone is registered for. A number the operators dispute is an unknown number."""
        if not self.need_number or attestation.startswith("TN-Validation-Failed") or attestation == "No-TN-Validation":
            return
        try:
            with Session(self.db) as s, s.begin():
                known = select(KnownCaller.role).where(KnownCaller.fingerprint == fingerprint(self.key, number))
                s.get(Call, call_sid).known_as = sorted(s.scalars(known))
        except SQLAlchemyError as e:  # the call goes on, as from an unknown phone
            log.error("recognition_failed call_sid=%s error=%s", call_sid, type(e).__name__)

    def knows(self, s: Session, call_sid: str, role: str) -> bool:
        return not self.need_number or role in s.get(Call, call_sid).known_as

    def proven(self, s: Session, call_sid: str, role: str) -> bool:
        """This call may decide under this role."""
        if not self.knows(s, call_sid, role):
            return False
        p = s.get(Participant, call_sid)
        return role != self.approver or bool(p and p.role == role and p.verified)

    def may_decide(self, call_sid: str, role: str) -> bool:
        with Session(self.db) as s:
            return self.proven(s, call_sid, role)

    def gate(self, call_sid: str) -> tuple[str, bool] | None:
        """What stands between this approver and the mission: what to say, and whether a code is expected."""
        with Session(self.db) as s:
            if self.proven(s, call_sid, self.approver):
                return None
            if not self.knows(s, call_sid, self.approver):
                return f"This phone is not registered for the {self.approver}: they must call from their own.", False
            failed = self._failures(s, call_sid)
        if failed >= MAX_CODE_ATTEMPTS:
            return "Too many wrong codes. The caller must hang up.", False
        return ("The code was wrong. " if failed else "") + TYPE_IT, True

    def type_code(self, call_sid: str, digits: str, turn: int) -> None:
        with Session(self.db) as s, s.begin():
            p = s.get(Participant, call_sid, with_for_update=True)
            if p is None or p.role != self.approver or p.verified or self._failures(s, call_sid) >= MAX_CODE_ATTEMPTS:
                return
            p.verified = hmac.compare_digest(digits.encode(), self.pin.encode())
            p.changed_turn = turn  # typing is not an answer to any question
            kind = "code_accepted" if p.verified else "code_refused"
            s.add(Event(event_id=str(uuid4()), call_sid=call_sid, mission_id=p.mission_id, type=kind, data={}))

    @staticmethod
    def _failures(s: Session, call_sid: str) -> int:
        return s.scalar(select(func.count()).where(Event.call_sid == call_sid, Event.type == "code_refused"))


def main(argv: list[str] | None = None, settings: Settings | None = None) -> int:
    from collectivemind.missions.engine import REQUESTER
    from collectivemind.packs.stock import StockPack

    p = argparse.ArgumentParser(prog="python -m collectivemind.missions.identity", description="Registered phones.")
    do = p.add_mutually_exclusive_group(required=True)
    do.add_argument("--add", choices=(REQUESTER, *StockPack.roles), metavar="ROLE", help="requester or stock manager")
    do.add_argument("--list", action="store_true")
    do.add_argument("--remove", metavar="ID", help="as shown by --list")
    a = p.parse_args(argv)
    settings = settings or Settings()
    url = settings.database_url.get_secret_value()
    if not url:
        print("DATABASE_URL is missing.")
        return 2
    engine = create_engine(url)
    try:
        with Session(engine) as s, s.begin():
            if a.add:
                fingerprint(settings.caller_hash_key.get_secret_value(), "")
                number = re.sub(r"[\s().-]", "", getpass.getpass("Phone number, with + and country code (hidden): "))
                if not re.fullmatch(r"\+[1-9][0-9]{7,14}", number):
                    raise MissionError("expected a number such as +15550100000")
                if input("Did this person agree to be recognised by their number? (yes/no) ").strip().lower() != "yes":
                    raise MissionError("their agreement is required")
                s.merge(KnownCaller(fingerprint=fingerprint(settings.caller_hash_key.get_secret_value(), number), role=a.add))
            rows = s.scalars(select(KnownCaller).order_by(KnownCaller.created_at)).all()
            if a.remove:
                found = [r for r in rows if len(a.remove) >= 8 and r.fingerprint.startswith(a.remove)]
                if not found:
                    raise MissionError("no such registered phone")
                for r in found:
                    s.delete(r)
                rows = [r for r in rows if r not in found]
            for r in rows:
                print(f"{r.fingerprint[:8]}  {r.role}")
        return 0
    except (MissionError, ValueError) as e:
        print(f"Refused, nothing changed: {e}")
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
