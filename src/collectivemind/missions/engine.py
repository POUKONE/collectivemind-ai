"""Durable mission engine. The model may propose; every rule and transition is decided here."""

import hashlib
import json
import logging
import secrets
from dataclasses import dataclass, field
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import Engine, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from collectivemind.missions.model import TRANSITIONS, Claim, Knowledge, MissionError, Status, reconcile
from collectivemind.storage.models import ActionRow, ClaimRow, Event, Invite, Mission, Participant, ResolutionRow

log = logging.getLogger(__name__)

REQUESTER = "requester"
MAX_JOIN_ATTEMPTS = 3  # per call; the daily call cap bounds the rest
OVER = {Status.COMPLETED, Status.PARTIAL, Status.FAILED}
OPEN = {Status.PLANNING, Status.COLLECTING, Status.WAIT_APPROVAL, Status.BLOCKED}


@dataclass(frozen=True)
class Review:
    """Where the mission stands and what to say next."""

    status: Status
    questions: list[str] = field(default_factory=list)
    plan: dict | None = None
    request: dict = field(default_factory=dict)
    plan_hash: str | None = None  # only while the plan can be approved
    actions: dict[str, str] | None = None  # step id -> status, once execution is over
    approver: str | None = None  # the role that may approve this plan


@dataclass(frozen=True)
class Link:
    """What a call is to a mission."""

    mission_id: str
    role: str
    consent: bool
    changed_turn: int


def plan_hash(m: Mission) -> str:
    """Identifies one exact plan for one exact request. An approval is worth nothing for any other."""
    content = {"mission": m.id, "version": m.plan_version, "request": m.contract, "plan": m.plan}
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def delegated(m: Mission) -> bool:
    """The approver authorised this kind of plan in advance, within limits, by publishing a procedure."""
    return bool((m.plan or {}).get("workflow", {}).get("delegated"))


class MissionEngine:
    can_execute = False  # planning only: see execution.py
    identity = None  # who may decide: see identity.py. None in simulations and when nothing can be written
    library = None  # learned procedures: see workflows/library.py

    def __init__(self, engine: Engine, pack, source):
        self.db = engine
        self.pack = pack
        self.source = source

    # --- request --------------------------------------------------------------------------------

    def open(self, call_sid: str) -> str:
        """Create a mission. The call becomes its requester; one code per role lets others in."""
        mission_id = str(uuid4())
        with Session(self.db) as s, s.begin():
            m = Mission(
                id=mission_id, call_sid=call_sid, domain=self.pack.domain, status=Status.NEW, contract={}, plan_version=0
            )
            s.add(m)
            s.flush()
            self._move(s, m, Status.CLARIFY)
            s.add(Participant(call_sid=call_sid, mission_id=mission_id, role=REQUESTER, consent=True))
            for role in (REQUESTER, *self.pack.roles):
                s.add(Invite(code=self._new_code(s), mission_id=mission_id, role=role))
                s.flush()
        return mission_id

    # --- who is calling -------------------------------------------------------------------------

    def link(self, call_sid: str) -> Link | None:
        with Session(self.db) as s:
            p = s.get(Participant, call_sid)
            return p and Link(p.mission_id, p.role, p.consent, p.changed_turn)

    def join(self, call_sid: str, code: str, turn: int = 0) -> Link:
        with Session(self.db) as s:
            if s.get(Participant, call_sid):
                raise MissionError("this call already belongs to a mission")
            failed = select(func.count()).where(Event.call_sid == call_sid, Event.type == "join_failed")
            if s.scalar(failed) >= MAX_JOIN_ATTEMPTS:
                raise MissionError("too many wrong codes, the caller must hang up")
            invite = s.get(Invite, code)
            if invite is None:
                s.add(Event(event_id=str(uuid4()), call_sid=call_sid, type="join_failed", data={}))
                s.commit()
                raise MissionError("unknown code")
            m = self._get(s, invite.mission_id)
            if m.status in OVER and invite.role != REQUESTER:  # the requester may call back to hear the result
                raise MissionError("this mission is over")
            link = Link(m.id, invite.role, invite.role == REQUESTER, turn)
            s.add(Participant(call_sid=call_sid, mission_id=m.id, role=link.role, consent=link.consent, changed_turn=turn))
            self._event(s, m, "joined", {"role": link.role}, call_sid)
            s.commit()
            return link

    def set_consent(self, call_sid: str, agreed: bool) -> None:
        with Session(self.db) as s, s.begin():
            p = s.get(Participant, call_sid)
            p.consent = agreed
            self._event(s, self._get(s, p.mission_id), "consent", {"role": p.role, "agreed": agreed}, call_sid)

    def mark_changed(self, call_sid: str, turn: int) -> None:
        with Session(self.db) as s, s.begin():
            s.get(Participant, call_sid).changed_turn = turn

    def codes(self, mission_id: str) -> dict[str, str]:
        with Session(self.db) as s:
            return {i.role: i.code for i in s.scalars(select(Invite).where(Invite.mission_id == mission_id))}

    @staticmethod
    def _new_code(s: Session) -> str:
        while s.get(Invite, code := f"{secrets.randbelow(1_000_000):06d}"):
            pass
        return code

    # --- the request itself ---------------------------------------------------------------------

    def amend(self, mission_id: str, **fields) -> Review:
        """Set or correct the request. A changed request must be confirmed again."""
        with Session(self.db) as s, s.begin():
            m = self._get(s, mission_id, {Status.CLARIFY} | OPEN)
            try:
                contract = self.pack.contract_model.model_validate({**m.contract, **fields})
            except ValidationError as e:
                raise MissionError("; ".join(f"{x['loc'][0]}: {x['msg']}" for x in e.errors())) from None
            new = contract.model_dump(exclude_none=True)
            if new != m.contract:
                self._event(s, m, "request_changed", {k: v for k, v in new.items() if m.contract.get(k) != v})
                m.contract, m.plan = new, None
                self._move(s, m, Status.CLARIFY)
            return self._review(s, m)

    def confirm(self, mission_id: str) -> Review:
        """The caller agreed with the restated request."""
        with Session(self.db) as s, s.begin():
            m = self._get(s, mission_id, {Status.CLARIFY})
            if missing := self._missing_fields(m):
                raise MissionError(f"cannot confirm, missing: {', '.join(missing)}")
            self._move(s, m, Status.PLANNING)
            return self._review(s, m)

    # --- collective knowledge -------------------------------------------------------------------

    def read_systems(self, mission_id: str) -> Review:
        with Session(self.db) as s:
            contract = dict(self._get(s, mission_id, OPEN).contract)
        try:
            claims = self.source.read(contract)  # outside any transaction: it may be slow
        except Exception as e:
            log.error("source_failed mission=%s error=%s", mission_id, type(e).__name__)
            with Session(self.db) as s, s.begin():
                m = self._get(s, mission_id, OPEN)
                self._event(s, m, "source_failed", {"error": type(e).__name__})
                return self._review(s, m)
        return self._add(mission_id, claims)

    def contribute(
        self, mission_id: str, role: str, subject: str, value: int, unit: str, consent: bool, call_sid: str | None = None
    ) -> Review:
        """A person's statement, recorded under their role and only with their consent."""
        if not consent:
            raise MissionError("the participant has not consented")
        return self._add(mission_id, [Claim(subject, value, unit, role, human=True)], call_sid)

    def resolve(self, mission_id: str, subject: str, value: int, decided_by: str, evidence: str) -> Review:
        """Settle a contradiction. Only a value that a source gave can be chosen."""
        if not evidence.strip():
            raise MissionError("evidence is required")
        with Session(self.db) as s, s.begin():
            m = self._get(s, mission_id, OPEN)
            conflict = next((c for c in self._knowledge(s, m).conflicts if c.subject == subject), None)
            if conflict is None:
                raise MissionError("no open contradiction on this subject")
            if value not in {c.value for c in conflict.claims}:
                raise MissionError("the value was not given by any source")
            s.add(
                ResolutionRow(
                    mission_id=m.id, subject=subject, value=value, decided_by=decided_by, evidence=evidence.strip()
                )
            )
            self._event(s, m, "conflict_resolved", {"subject": subject, "value": value, "by": decided_by})
            if self.library and any(not c.human and c.value != value for c in conflict.claims):
                self.library.doubt(s, m, "system_figure_wrong", {subject})
            return self._review(s, m)

    def block(self, mission_id: str, reason: str) -> Review:
        """Nobody can answer for now. New information reopens the mission."""
        with Session(self.db) as s, s.begin():
            m = self._get(s, mission_id, {Status.CLARIFY} | OPEN)
            m.plan = None
            self._move(s, m, Status.BLOCKED, reason=reason)
            return Review(Status.BLOCKED, [reason], request=m.contract)

    def review(self, mission_id: str) -> Review:
        with Session(self.db) as s, s.begin():
            return self._review(s, self._get(s, mission_id))

    def note(self, call_sid: str, type: str, data: dict) -> None:
        """A counter for later measures. Losing one must not disturb the call."""
        try:
            with Session(self.db) as s, s.begin():
                s.add(Event(event_id=str(uuid4()), call_sid=call_sid, type=type, data=data))
        except SQLAlchemyError as e:
            log.error("note_failed call_sid=%s error=%s", call_sid, e.__class__.__name__)

    # --- internals ------------------------------------------------------------------------------

    def _add(self, mission_id: str, claims: list[Claim], call_sid: str | None = None) -> Review:
        with Session(self.db) as s, s.begin():
            m = self._get(s, mission_id, OPEN)
            required = self.pack.required(m.contract)
            latest = {(c.subject, c.source): c.value for c in self._claims(s, m)}
            changed = False
            for c in claims:
                if c.subject not in required:
                    raise MissionError(f"not relevant to this mission: {c.subject}")
                if c.unit != required[c.subject]:
                    raise MissionError(f"expected {required[c.subject]}, got {c.unit}")
                if type(c.value) is not int or c.value < 0:
                    raise MissionError("the value must be a whole number, zero or more")
                if latest.get((c.subject, c.source)) == c.value:
                    continue  # nothing new
                changed = True
                s.add(
                    ClaimRow(
                        mission_id=m.id, subject=c.subject, value=c.value, unit=c.unit, source=c.source, human=c.human
                    )
                )
                self._event(
                    s, m, "claim", {"subject": c.subject, "value": c.value, "source": c.source, "human": c.human}, call_sid
                )
                if old := s.get(ResolutionRow, (m.id, c.subject)):
                    s.delete(old)  # settled on information that has since changed
            s.flush()
            if changed and m.status in (Status.WAIT_APPROVAL, Status.BLOCKED):
                m.plan = None
                self._move(s, m, Status.PLANNING)
            return self._review(s, m)

    def _review(self, s: Session, m: Mission) -> Review:
        """Move as far as the facts allow, and no further."""
        if m.status == Status.CLARIFY:
            questions = [self.pack.questions[f] for f in self._missing_fields(m)]
            return Review(Status.CLARIFY, questions, request=m.contract)
        if m.status == Status.BLOCKED:
            blocked = select(Event.data).where(Event.mission_id == m.id, Event.type == "mission_status")
            why = s.scalars(blocked.order_by(Event.id.desc()).limit(1)).one()
            return Review(Status.BLOCKED, [why["reason"]], request=m.contract)
        if m.status == Status.WAIT_APPROVAL and self.library and self.library.outdated(s, m):
            m.plan = None
            self._move(s, m, Status.PLANNING)
        if m.status not in (Status.PLANNING, Status.COLLECTING):
            return self._settled(s, m)
        s.flush()
        known = self._knowledge(s, m)
        required = self.pack.required(m.contract)
        questions = [self.pack.conflict_question(c) for c in known.conflicts]
        disputed = {c.subject for c in known.conflicts}
        questions += [self.pack.missing_fact(x) for x in required if x not in known.facts and x not in disputed]
        if disputed and self.library and self.library.follows(s, m):
            self.library.doubt(s, m, "contradiction", disputed)
        learned = self.library.propose(s, m, known) if self.library and not questions else None
        if learned:
            questions = learned.questions
        elif not questions and not known.human_subjects:
            questions = [self.pack.human_check(m.contract, known)]
        if questions:
            self._move(s, m, Status.COLLECTING)
            return Review(Status.COLLECTING, questions, request=m.contract)
        self._move(s, m, Status.PLANNING)
        plan = learned.plan if learned else self.pack.plan(m.contract, known.facts)
        if not plan["steps"]:
            reason = "No source can supply this request in time."
            self._move(s, m, Status.BLOCKED, reason=reason)
            return Review(Status.BLOCKED, [reason], request=m.contract)
        m.plan, m.plan_version = plan, m.plan_version + 1
        self._event(s, m, "plan_proposed", {"version": m.plan_version, "plan": plan})
        self._move(s, m, Status.WAIT_APPROVAL)
        return self._settled(s, m)

    def _settled(self, s: Session, m: Mission) -> Review:
        """A plan exists: waiting, running or finished."""
        rows = s.scalars(select(ActionRow).where(ActionRow.mission_id == m.id)) if m.status in OVER else None
        waiting = m.status == Status.WAIT_APPROVAL
        return Review(
            Status(m.status), plan=m.plan, request=m.contract,
            plan_hash=plan_hash(m) if waiting else None,
            approver=(REQUESTER if delegated(m) else self.pack.approver) if waiting else None,
            actions=None if rows is None else {r.step_id: r.status for r in rows},
        )

    def _knowledge(self, s: Session, m: Mission) -> Knowledge:
        required = self.pack.required(m.contract)  # claims about a previous version of the request do not count
        resolutions = s.scalars(select(ResolutionRow).where(ResolutionRow.mission_id == m.id))
        return reconcile(
            (c for c in self._claims(s, m) if required.get(c.subject) == c.unit),
            {r.subject: r.value for r in resolutions},
        )

    @staticmethod
    def _claims(s: Session, m: Mission) -> list[Claim]:
        rows = s.scalars(select(ClaimRow).where(ClaimRow.mission_id == m.id).order_by(ClaimRow.id))
        return [Claim(r.subject, r.value, r.unit, r.source, r.human) for r in rows]

    def _missing_fields(self, m: Mission) -> list[str]:
        return [f for f in self.pack.questions if f not in m.contract]

    @staticmethod
    def _get(s: Session, mission_id: str, allowed: set[Status] | None = None) -> Mission:
        # The row lock serialises everything that happens to one mission.
        m = s.get(Mission, mission_id, with_for_update=True)
        if m is None:
            raise MissionError("unknown mission")
        if allowed is not None and m.status not in allowed:
            raise MissionError(f"not possible while the mission is {m.status}")
        return m

    def _move(self, s: Session, m: Mission, to: Status, **data) -> None:
        if m.status == to:
            return
        if to not in TRANSITIONS[Status(m.status)]:
            raise MissionError(f"forbidden transition {m.status} -> {to}")
        self._event(s, m, "mission_status", {"from": str(m.status), "to": str(to), **data})
        m.status = to

    @staticmethod
    def _event(s: Session, m: Mission, type: str, data: dict, call_sid: str | None = None) -> None:
        s.add(Event(event_id=str(uuid4()), call_sid=call_sid or m.call_sid, mission_id=m.id, type=type, data=data))
