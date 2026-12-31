"""Procedures learned from missions: drafted, tried, published by a person, revoked.

    python -m collectivemind.workflows.library --list
    python -m collectivemind.workflows.library --revoke 2      # always possible, takes effect at once
    python -m collectivemind.workflows.library --rollback 1    # back to a replaced or suspended version, never to a revoked one
"""

import argparse
import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from uuid import uuid4

from sqlalchemy import Engine, create_engine, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from collectivemind.config import Settings, WriteForbidden
from collectivemind.missions.model import Knowledge, MissionError
from collectivemind.storage.models import Event, Mission, WorkflowRun, WorkflowVersion, now
from collectivemind.workflows.dsl import FACT, InvalidWorkflow, NotApplicable, Workflow, load, plan
from collectivemind.workflows.learn import NotLearnable, extract, read_trace
from collectivemind.workflows.simulate import simulate

log = logging.getLogger(__name__)

_LOCK = 7203  # arbitrary PostgreSQL advisory lock key
TYPE = "replenishment"


class State(StrEnum):
    DECLINED = "DECLINED"  # the approver did not want this mission to be reused
    FAILED = "FAILED"  # nothing could be learned, or a simulated test failed
    KNOWN = "KNOWN"  # the active version already says the same
    CANDIDATE = "CANDIDATE"  # tried, waiting for a decision
    REJECTED = "REJECTED"
    ACTIVE = "ACTIVE"  # one per type at most
    REPLACED = "REPLACED"
    SUSPENDED = "SUSPENDED"  # something went wrong: automatic, until an operator or a new experience brings it back
    REVOKED = "REVOKED"


class Mode(StrEnum):
    DELEGATED = "DELEGATED"  # the requester may approve
    ASSISTED = "ASSISTED"  # planned by the procedure, checked and approved by the approver
    FALLBACK = "FALLBACK"  # the normal path


@dataclass(frozen=True)
class Proposal:
    """What the procedure brings to a mission: questions first, then a plan."""

    questions: list[str]
    plan: dict | None = None


@dataclass(frozen=True)
class Entry:
    status: State
    version: int | None
    hash: str | None
    workflow: Workflow | None


class Library:
    def __init__(self, db: Engine, pack, tools: dict, clock: Callable[[], datetime] = now):
        self.db, self.pack, self.tools, self.clock = db, pack, tools, clock
        self.identity = None

    # --- by voice, by the approver ----------------------------------------------------------------

    def of(self, mission_id: str) -> Entry | None:
        with Session(self.db) as s:
            row = s.scalars(select(WorkflowVersion).where(WorkflowVersion.mission_id == mission_id)).one_or_none()
            return row and self._entry(row)

    def draft(self, mission_id: str, role: str, call_sid: str, agreed: bool) -> Entry:
        """Learn from a mission and try the result, once, if the approver agrees. Publishes nothing."""
        self._only_approver(role)
        if known := self.of(mission_id):
            return known
        workflow, tests, status = None, [], State.DECLINED
        if agreed:
            try:
                trace = read_trace(self.db, mission_id, self.pack)
                workflow = extract(trace, self.pack, self.tools)
                report = simulate(workflow, trace, self.pack, self.tools)  # in memory, outside any transaction
                tests = [asdict(c) for c in report.cases]
                status = State.CANDIDATE if report.passed else State.FAILED
            except (NotLearnable, InvalidWorkflow) as e:
                tests, status = [{"name": "learn", "ok": False, "actual": str(e)}], State.FAILED
            if status == State.CANDIDATE and (active := self.active()) and active.hash == workflow.hash:
                status = State.KNOWN
        try:
            with Session(self.db) as s, s.begin():
                if s.get(Mission, mission_id) is None:
                    raise MissionError("unknown mission")
                row = WorkflowVersion(
                    mission_id=mission_id, workflow_type=TYPE, status=status, tests=tests,
                    definition=workflow and workflow.model_dump(), content_hash=workflow and workflow.hash,
                )
                s.add(row)
                s.flush()
                self._event(s, row, call_sid, by=role)
        except IntegrityError:  # the same mission was drafted at the same moment
            pass
        return self.of(mission_id)

    def decide(self, mission_id: str, role: str, call_sid: str, approved: bool, heard: str) -> Entry:
        """`heard` is the hash of the definition that was described to the approver."""
        self._only_approver(role)
        with Session(self.db) as s, s.begin():
            self._lock(s)
            row = s.scalars(
                select(WorkflowVersion).where(WorkflowVersion.mission_id == mission_id).with_for_update()
            ).one_or_none()
            if row is None or row.status != State.CANDIDATE:
                raise MissionError("no procedure is waiting for a decision")
            workflow = self._intact(row)
            if workflow is None or row.content_hash != heard:
                raise MissionError("the procedure is not the one that was described")
            if not row.tests or not all(t["ok"] for t in row.tests):
                raise MissionError("the procedure did not pass its tests")
            row.decided_by, row.call_sid, row.decided_at = role, call_sid, self.clock()
            if approved:
                latest = select(func.max(WorkflowVersion.version)).where(WorkflowVersion.workflow_type == TYPE)
                row.version = (s.scalar(latest) or 0) + 1
                row.expires_at = row.decided_at + timedelta(days=workflow.limits.valid_days)
                self._activate(s, row)
            else:
                row.status = State.REJECTED
            self._event(s, row, call_sid, by=role)
            s.flush()
            return self._entry(row)

    # --- use ----------------------------------------------------------------------------------------

    def active(self) -> Entry | None:
        """The version that may be used now. Anything doubtful means none."""
        with Session(self.db) as s:
            row = self._usable(s)
            return row and self._entry(row)

    def _usable(self, s: Session) -> WorkflowVersion | None:
        row = s.scalars(self._active_row()).one_or_none()
        if row is None or self.clock() >= _aware(row.expires_at):
            return None
        if self._intact(row) is None:
            log.error("workflow_not_intact version=%s", row.version)
            return None
        return row

    # The methods below run inside the engine's transaction, which holds the lock on the mission.

    def propose(self, s: Session, m: Mission, known: Knowledge) -> Proposal | None:
        """Plan a mission from the active procedure. None: use the normal path, and remember why."""
        row = self._usable(s)
        if row is None:
            return None
        w = self._intact(row)
        steps, reason = None, None
        try:
            steps = plan(w, m.contract, known.facts)
        except NotApplicable:
            reason = "not_covered"
        if m.contract["quantity"] > w.limits.max_quantity:
            reason = "quantity_limit"
        elif self._runs_today(s) >= w.limits.max_runs_per_day:
            reason = "daily_limit"
        elif steps and steps["shortfall"]:
            reason = "shortfall"
        if not (reason or w.human_checks or self.identity is None or self.identity.knows(s, m.call_sid, "requester")):
            reason = "unknown_caller"
        mode = Mode.FALLBACK if reason else Mode.ASSISTED if w.human_checks else Mode.DELEGATED
        self._run(s, m, row, mode, reason)
        if reason:
            return None
        subjects = ["/".join([*x.removeprefix(FACT).split("."), m.contract["sku"]]) for x in w.human_checks]
        if missing := [self.pack.ask_check(x) for x in subjects if x not in known.human_subjects]:
            return Proposal(missing)
        used = {"version": row.version, "hash": row.content_hash, "delegated": mode == Mode.DELEGATED}
        return Proposal([], steps | {"workflow": used})

    def outdated(self, s: Session, m: Mission) -> bool:
        """The plan comes from a procedure that may no longer be used: revoked, replaced, expired or used up."""
        if not (used := (m.plan or {}).get("workflow")):
            return False
        row = self._usable(s)
        if row is None or (row.version, row.content_hash) != (used["version"], used["hash"]):
            return True
        return self._runs_today(s) >= self._intact(row).limits.max_runs_per_day

    def start(self, s: Session, m: Mission) -> bool:
        """Count the run, one decision at a time. False if the procedure may no longer be used."""
        if not (m.plan or {}).get("workflow"):
            return True
        self._lock(s)
        if self.outdated(s, m):
            return False
        s.get(WorkflowRun, m.id).started_at = self.clock()
        return True

    def revoked(self, s: Session, m: Mission) -> bool:
        """Checked before each change of a delegated plan: a person said stop."""
        used = (m.plan or {}).get("workflow")
        return bool(used and used["delegated"]) and self._published(s, used["version"]).status == State.REVOKED

    def doubt(self, s: Session, m: Mission, reason: str, subjects: set[str] | None = None) -> None:
        """Stop trusting the active procedure. `subjects`: only if it trusts one of these figures without a check."""
        self._lock(s)
        row = s.scalars(self._active_row()).one_or_none()
        if row is None:
            return
        checked = {x.removeprefix(FACT).replace(".", "/", 1) for x in row.definition["human_checks"]}
        if subjects is not None and all(x.rsplit("/", 1)[0] in checked for x in subjects):
            return
        row.status = State.SUSPENDED
        self._event(s, row, by=reason)

    def follows(self, s: Session, m: Mission) -> bool:
        """This mission is being served by the active procedure."""
        run, row = s.get(WorkflowRun, m.id), s.scalars(self._active_row()).one_or_none()
        return bool(run and row and run.version_id == row.id and run.mode != Mode.FALLBACK)

    def _runs_today(self, s: Session) -> int:
        """Over the last 24 hours, whatever the version: publishing again must not reset the limit."""
        since = self.clock() - timedelta(days=1)
        return s.scalar(select(func.count()).select_from(WorkflowRun).where(WorkflowRun.started_at > since))

    def _run(self, s: Session, m: Mission, row: WorkflowVersion, mode: Mode, reason: str | None) -> None:
        run = s.get(WorkflowRun, m.id)
        if run and (run.version_id, run.mode, run.reason) == (row.id, mode, reason):
            return
        s.merge(WorkflowRun(mission_id=m.id, version_id=row.id, mode=mode, reason=reason))
        data = {"version": row.version, "mode": str(mode), "reason": reason}
        s.add(Event(event_id=str(uuid4()), call_sid=m.call_sid, mission_id=m.id, type="workflow_run", data=data))

    # --- by an operator -----------------------------------------------------------------------------

    def revoke(self, version: int) -> None:
        with Session(self.db) as s, s.begin():
            self._lock(s)
            row = self._published(s, version)
            row.status = State.REVOKED
            self._event(s, row, by="operator")

    def rollback(self, version: int) -> None:
        """The approver's decision on that version still holds, limits and expiry included."""
        with Session(self.db) as s, s.begin():
            self._lock(s)
            row = self._published(s, version)
            if row.status not in (State.REPLACED, State.SUSPENDED):
                raise MissionError(f"version {version} is {row.status}, only a replaced or suspended version can come back")
            if self.clock() >= _aware(row.expires_at):
                raise MissionError(f"version {version} has expired")
            if self._intact(row) is None:
                raise MissionError(f"version {version} is no longer valid")
            self._activate(s, row)
            self._event(s, row, by="operator")

    def published(self) -> list[tuple[int, str, datetime]]:
        with Session(self.db) as s:
            rows = s.scalars(
                select(WorkflowVersion).where(WorkflowVersion.version.is_not(None)).order_by(WorkflowVersion.version)
            )
            return [(r.version, r.status, _aware(r.expires_at)) for r in rows]

    # ------------------------------------------------------------------------------------------------

    def _only_approver(self, role: str) -> None:
        if role != self.pack.approver:
            raise MissionError(f"only the {self.pack.approver} can decide")

    @staticmethod
    def _lock(s: Session) -> None:
        """One decision at a time, so that there is never more than one active version."""
        if s.bind.dialect.name == "postgresql":
            s.execute(select(func.pg_advisory_xact_lock(_LOCK)))

    @staticmethod
    def _active_row():
        return select(WorkflowVersion).where(
            WorkflowVersion.workflow_type == TYPE, WorkflowVersion.status == State.ACTIVE
        )

    def _activate(self, s: Session, row: WorkflowVersion) -> None:
        for other in s.scalars(self._active_row()).all():
            other.status = State.REPLACED
        row.status = State.ACTIVE

    @staticmethod
    def _published(s: Session, version: int) -> WorkflowVersion:
        row = s.scalars(
            select(WorkflowVersion).where(WorkflowVersion.workflow_type == TYPE, WorkflowVersion.version == version)
        ).one_or_none()
        if row is None:
            raise MissionError(f"there is no version {version}")
        return row

    def _intact(self, row: WorkflowVersion) -> Workflow | None:
        """Checked again at each use: the stored text, the tools or the rules may have changed since."""
        try:
            workflow = load(row.definition, self.pack, self.tools)
        except InvalidWorkflow:
            return None
        return workflow if workflow.hash == row.content_hash else None

    def _entry(self, row: WorkflowVersion) -> Entry:
        return Entry(State(row.status), row.version, row.content_hash, self._intact(row) if row.definition else None)

    @staticmethod
    def _event(s: Session, row: WorkflowVersion, call_sid: str | None = None, by: str = "") -> None:
        mission = s.get(Mission, row.mission_id)
        data = {"status": str(row.status), "version": row.version, "hash": row.content_hash, "by": by}
        s.add(Event(
            event_id=f"workflow:{row.id}:{uuid4().hex}", call_sid=call_sid or mission.call_sid, mission_id=mission.id,
            type="workflow", data=data,
        ))


def _aware(at: datetime) -> datetime:
    return at if at.tzinfo else at.replace(tzinfo=UTC)  # SQLite drops it


def main(argv: list[str] | None = None, settings: Settings | None = None) -> int:
    from collectivemind.adapters.ledger import LabLedger
    from collectivemind.packs.stock import StockPack
    from collectivemind.tools.registry import build_registry

    p = argparse.ArgumentParser(prog="python -m collectivemind.workflows.library", description="Learned procedures.")
    do = p.add_mutually_exclusive_group(required=True)
    do.add_argument("--list", action="store_true")
    do.add_argument("--revoke", type=int, metavar="VERSION")
    do.add_argument("--rollback", type=int, metavar="VERSION")
    a = p.parse_args(argv)
    settings = settings or Settings()
    url = settings.database_url.get_secret_value()
    if not url:
        print("DATABASE_URL is missing.")
        return 2
    engine = create_engine(url)
    try:
        library = Library(engine, StockPack(), build_registry(None, settings.check_write))
        if a.revoke is not None:  # stopping something is allowed in every mode
            library.revoke(a.revoke)
        elif a.rollback is not None:
            settings.check_write(LabLedger.url)
            library.rollback(a.rollback)
        for version, status, expires in library.published():
            print(f"version {version}: {status}, expires {expires:%Y-%m-%d}")
        return 0
    except (MissionError, WriteForbidden) as e:
        print(f"Refused, nothing changed: {e}")
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
