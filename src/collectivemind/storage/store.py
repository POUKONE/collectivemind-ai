"""Synchronous store. Async callers go through `asyncio.to_thread`."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import create_engine, delete, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from collectivemind.llm.base import Turn
from collectivemind.storage.models import Call, Event, TurnRow, now

TERMINAL = {"completed", "busy", "failed", "no-answer", "canceled"}
_ADMISSION_LOCK = 7201  # arbitrary PostgreSQL advisory lock key


class Store:
    def __init__(self, url: str, max_calls_per_day: int, max_minutes_per_day: int, max_call_seconds: int):
        self.engine = create_engine(url, pool_pre_ping=True)
        self.max_calls = max_calls_per_day
        self.max_seconds = max_minutes_per_day * 60
        self.max_call_seconds = max_call_seconds

    def ping(self) -> bool:
        try:
            with self.engine.connect() as c:
                c.execute(text("SELECT 1"))
            return True
        except Exception:
            return False

    def admit(self, call_sid: str) -> bool:
        """Reserve today's budget (UTC day) for a call. Safe to repeat for the same call."""
        self.purge_stale_turns()
        with Session(self.engine) as s, s.begin():
            if s.bind.dialect.name == "postgresql":
                s.execute(select(func.pg_advisory_xact_lock(_ADMISSION_LOCK)))
            if s.get(Call, call_sid):
                return True
            midnight = now().replace(hour=0, minute=0, second=0, microsecond=0)
            # A call without a reported duration counts at its maximum.
            count, seconds = s.execute(
                select(
                    func.count(),
                    func.coalesce(func.sum(func.coalesce(Call.duration_seconds, self.max_call_seconds)), 0),
                ).where(Call.started_at >= midnight)
            ).one()
            if count >= self.max_calls or seconds + self.max_call_seconds > self.max_seconds:
                s.add(Event(event_id=str(uuid4()), call_sid=call_sid, type="refused_daily_limit", data={}))
                return False
            s.add(Call(call_sid=call_sid, status="admitted"))
            s.add(Event(event_id=str(uuid4()), call_sid=call_sid, type="admitted", data={}))
            return True

    def remaining_seconds(self, call_sid: str) -> float | None:
        """Time left for this call, counted from its admission; None if it may not talk."""
        with Session(self.engine) as s:
            call = s.get(Call, call_sid)
            if call is None or call.status in TERMINAL:
                return None
            started = call.started_at
            if started.tzinfo is None:  # SQLite drops the timezone
                started = started.replace(tzinfo=UTC)
            return self.max_call_seconds - (now() - started).total_seconds()

    def record(self, call_sid: str, type: str, data: dict | None = None, event_id: str | None = None) -> bool:
        """Append to the journal. False if this event was already recorded."""
        try:
            with Session(self.engine) as s, s.begin():
                s.add(Event(event_id=event_id or str(uuid4()), call_sid=call_sid, type=type, data=data or {}))
            return True
        except IntegrityError:
            return False

    def update_status(self, call_sid: str, status: str, duration: int | None) -> bool:
        """Apply a status callback once. A late event never reopens a finished call."""
        try:
            with Session(self.engine) as s, s.begin():
                s.add(
                    Event(
                        event_id=f"status:{call_sid}:{status}",
                        call_sid=call_sid,
                        type="status",
                        data={"status": status, "duration_seconds": duration},
                    )
                )
                s.flush()
                values = {"status": status}
                if duration is not None:
                    values["duration_seconds"] = duration
                s.execute(
                    update(Call).where(Call.call_sid == call_sid, Call.status.not_in(TERMINAL)).values(values)
                )
                if status in TERMINAL:
                    s.execute(delete(TurnRow).where(TurnRow.call_sid == call_sid))
            return True
        except IntegrityError:
            return False

    def save_turn(self, call_sid: str, position: int, turn: Turn) -> None:
        with Session(self.engine) as s, s.begin():
            # Locking the call serialises this with update_status, which erases the turns.
            call = s.get(Call, call_sid, with_for_update=True)
            if call is None or call.status in TERMINAL:
                return
            if turn.role == "user":  # that they spoke, never what they said
                s.add(Event(event_id=str(uuid4()), call_sid=call_sid, type="heard", data={}))
            s.merge(TurnRow(call_sid=call_sid, position=position, role=turn.role, text=turn.text))

    def load_turns(self, call_sid: str) -> list[Turn]:
        with Session(self.engine) as s:
            rows = s.scalars(select(TurnRow).where(TurnRow.call_sid == call_sid).order_by(TurnRow.position))
            return [Turn(r.role, r.text) for r in rows]

    def purge_stale_turns(self, older_than: timedelta = timedelta(days=1)) -> None:
        """Covers calls whose final status callback never arrived."""
        cutoff: datetime = now() - older_than
        with Session(self.engine) as s, s.begin():
            old = select(Call.call_sid).where(Call.started_at < cutoff)
            s.execute(delete(TurnRow).where(TurnRow.call_sid.in_(old)).execution_options(synchronize_session=False))
