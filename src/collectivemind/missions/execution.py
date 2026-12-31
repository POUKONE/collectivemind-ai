"""Approval and execution. Only loaded when writing to the test system is allowed: see `create_app`.

Every change is journaled before it is attempted, carries a unique key, and counts only once read back.
"""

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from collectivemind.config import WriteForbidden
from collectivemind.missions.engine import REQUESTER, MissionEngine, Review, delegated, plan_hash
from collectivemind.missions.model import MissionError, Status
from collectivemind.storage.models import ActionRow, ApprovalRow, Mission, now
from collectivemind.tools.registry import ActionRefused, Document, Tool

log = logging.getLogger(__name__)

RUNNING = {Status.EXECUTING, Status.VERIFYING}
CHECK = "action.verify"  # not a change: it is what _verify does


class PlanChanged(MissionError):
    """What the approver heard is no longer the plan."""


class ActingEngine(MissionEngine):
    can_execute = True
    log = log  # simulations use another one

    def __init__(
        self, engine, pack, source, tools: dict[str, Tool], retries: int = 2,
        approval_ttl: timedelta = timedelta(minutes=15), clock: Callable[[], datetime] = now, pause: float = 0.2,
    ):
        super().__init__(engine, pack, source)
        self.tools, self.retries, self.ttl, self.clock, self.pause = tools, retries, approval_ttl, clock, pause

    # --- decision -------------------------------------------------------------------------------

    def decide(self, mission_id: str, role: str, call_sid: str, approved: bool, heard: str) -> Review:
        """`heard` is the hash of the plan that was read to the approver. Approving runs it at once."""
        if role not in (self.pack.approver, REQUESTER):
            raise MissionError(f"only the {self.pack.approver} can decide")
        if approved:
            self._still_true(mission_id, heard)
        with Session(self.db) as s, s.begin():
            m = self._get(s, mission_id, {Status.WAIT_APPROVAL})
            if plan_hash(m) != heard:
                raise PlanChanged("the plan has changed")
            if role == REQUESTER and not delegated(m):
                raise MissionError(f"only the {self.pack.approver} can decide")
            if self.identity and not self.identity.proven(s, call_sid, role):
                raise MissionError("this caller is not identified")
            if approved and self.library and not self.library.start(s, m):
                raise PlanChanged("the procedure behind this plan can no longer be used")
            at = self.clock()
            if approved:
                for step in m.plan["steps"]:
                    self._check_step(step)
            s.add(
                ApprovalRow(
                    mission_id=m.id, plan_hash=heard, role=role, call_sid=call_sid, approved=approved,
                    created_at=at, expires_at=at + self.ttl,
                )
            )
            self._event(s, m, "approval", {"approved": approved, "role": role, "plan_hash": heard}, call_sid)
            if not approved:
                m.plan = None
                self._move(s, m, Status.BLOCKED, reason=f"The {role} refused the plan. Nothing was reserved or ordered.")
                return self._review(s, m)
            self._move(s, m, Status.EXECUTING)
        return self.run(mission_id)

    def _still_true(self, mission_id: str, heard: str) -> None:
        """Read the systems again: approving a plan built on old figures would be meaningless."""
        with Session(self.db) as s:
            contract = dict(self._get(s, mission_id, {Status.WAIT_APPROVAL}).contract)
        try:
            claims = self.source.read(contract)
        except Exception as e:
            self.log.error("source_failed mission=%s error=%s", mission_id, type(e).__name__)
            raise MissionError("the systems cannot be read right now, so the plan cannot be approved") from None
        if self._add(mission_id, claims).plan_hash != heard:
            raise PlanChanged("the figures have changed since this plan")

    def _check_step(self, step: dict) -> None:
        if step["tool_key"] == CHECK:
            return
        if step["tool_key"] not in self.tools:
            raise MissionError("the plan uses an unregistered tool")
        try:
            self.tools[step["tool_key"]].input_model.model_validate(step["input"])
        except ValidationError:
            raise MissionError("the plan has an invalid step") from None

    # --- execution ------------------------------------------------------------------------------

    def resume_all(self) -> None:
        """After a restart: finish what had started. Finding out what happened comes before trying again."""
        with Session(self.db) as s:
            ids = s.scalars(select(Mission.id).where(Mission.status.in_(RUNNING))).all()
        for mission_id in ids:
            try:
                self.run(mission_id)
            except Exception as e:  # one bad mission must not prevent the service from starting
                self.log.error("resume_failed mission=%s error=%s", mission_id, type(e).__name__)

    def run(self, mission_id: str) -> Review:
        """Safe to call again at any point, even twice at once."""
        with Session(self.db) as s:
            m = self._get(s, mission_id)
            status, steps = m.status, [x for x in (m.plan or {}).get("steps", []) if x["tool_key"] != CHECK]
            version = m.plan_version
        if status == Status.EXECUTING:
            for step in steps:  # in dependency order; the first problem stops the rest
                if self._do(mission_id, f"{mission_id}:{version}:{step['id']}", step) != "DONE":
                    break
            with Session(self.db) as s, s.begin():
                m = self._get(s, mission_id)
                if m.status == Status.EXECUTING:
                    self._move(s, m, Status.VERIFYING)
        return self._verify(mission_id)

    def _do(self, mission_id: str, key: str, step: dict) -> str:
        with Session(self.db) as s, s.begin():
            m = self._get(s, mission_id, RUNNING)
            row = s.get(ActionRow, key)
            if row and row.status != "STARTED":
                return row.status
            may_write = self._approval_valid(s, m)
            if row is None:
                if not may_write:
                    self._event(s, m, "approval_expired", {"step": step["id"]})
                    return "EXPIRED"
                tool = self.tools[step["tool_key"]]
                s.add(
                    ActionRow(
                        key=key, mission_id=m.id, step_id=step["id"], tool=f"{tool.key}@{tool.version}",
                        input=step["input"], status="STARTED",
                    )
                )
        try:
            doc = self._attempt(key, step, first_look=row is not None, may_write=may_write)
            status, ref, error = ("DONE", doc.ref, None) if doc else ("UNKNOWN", None, "no_answer")
        except ActionRefused as e:
            status, ref, error = "FAILED", None, e.code
        except WriteForbidden:
            status, ref, error = "FAILED", None, "write_forbidden"
        self._journal(mission_id, key, status, ref, error)
        return status

    def _attempt(self, key: str, step: dict, first_look: bool, may_write: bool) -> Document | None:
        """After a failure without a clear answer, look for the document before sending the same key again."""
        tool = self.tools[step["tool_key"]]
        for attempt in range(self.retries + 1):
            if attempt:
                time.sleep(self.pause)
            try:
                if (first_look or attempt) and (doc := tool.verify(key, step["input"])):
                    return doc
                if may_write:
                    return tool.execute(key, step["input"])
            except (ActionRefused, WriteForbidden):
                raise
            except Exception as e:
                self.log.warning("action_uncertain key=%s attempt=%d error=%s", key, attempt + 1, type(e).__name__)
        return None

    def _verify(self, mission_id: str) -> Review:
        """A write that answered 'ok' is only a promise: read every document back."""
        with Session(self.db) as s:
            verifying = self._get(s, mission_id).status == Status.VERIFYING
            rows = [
                (r.key, r.tool, r.input, r.status)
                for r in s.scalars(select(ActionRow).where(ActionRow.mission_id == mission_id))
            ]
        if not verifying:
            return self.review(mission_id)  # outside the session above, which locks the mission
        for key, tool, args, status in rows:
            if status not in ("DONE", "UNKNOWN"):
                continue
            try:
                doc = self.tools[tool.split("@")[0]].verify(key, args)
            except ActionRefused as e:
                self._journal(mission_id, key, "FAILED", None, e.code)
                continue
            except Exception as e:
                self.log.error("verification_failed key=%s error=%s", key, type(e).__name__)
                return self.review(mission_id)  # still VERIFYING: said as such, and tried again later
            if doc:
                self._journal(mission_id, key, "VERIFIED", doc.ref, None)
            elif status == "DONE":
                self._journal(mission_id, key, "FAILED", None, "not_found")
        with Session(self.db) as s, s.begin():
            m = self._get(s, mission_id)
            if m.status == Status.VERIFYING:
                rows = s.scalars(select(ActionRow).where(ActionRow.mission_id == mission_id)).all()
                total = sum(r.input["quantity"] for r in rows if r.status == "VERIFIED")
                unsure = any(r.status == "UNKNOWN" for r in rows)
                clean = all(r.status == "VERIFIED" for r in rows)
                if clean and total == m.contract["quantity"]:
                    self._move(s, m, Status.COMPLETED)
                else:
                    self._move(s, m, Status.PARTIAL if total or unsure else Status.FAILED)
                    if self.library and self.library.follows(s, m):
                        self.library.doubt(s, m, "run_not_complete")
            return self._review(s, m)

    def _approval_valid(self, s: Session, m: Mission) -> bool:
        latest = select(ApprovalRow).where(ApprovalRow.mission_id == m.id).order_by(ApprovalRow.id.desc()).limit(1)
        a = s.scalars(latest).one_or_none()
        if a is None or not a.approved or a.plan_hash != plan_hash(m):
            return False
        if self.library and self.library.revoked(s, m):
            return False
        expires = a.expires_at if a.expires_at.tzinfo else a.expires_at.replace(tzinfo=UTC)  # SQLite drops it
        return self.clock() < expires

    def _journal(self, mission_id: str, key: str, status: str, ref: str | None, error: str | None) -> None:
        with Session(self.db) as s, s.begin():
            m = self._get(s, mission_id)
            row = s.get(ActionRow, key)
            if row.status == "VERIFIED":
                return  # a slower concurrent run must not undo a proof
            row.status, row.error_code = status, error
            row.external_ref = ref or row.external_ref
            if status == "VERIFIED":
                row.verified_at = self.clock()
            self._event(s, m, "action", {"key": key, "status": status, "ref": ref, "error": error})
