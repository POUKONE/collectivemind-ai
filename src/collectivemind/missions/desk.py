"""Between the model and the engine: which tools a caller gets, and whether a request is admissible now."""

import asyncio
import json
import logging
import re
import time

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from collectivemind.llm.base import Tool, ToolResult
from collectivemind.missions.engine import OVER, REQUESTER, Link, MissionEngine, Review
from collectivemind.missions.execution import RUNNING, PlanChanged
from collectivemind.missions.model import MissionError, Status

log = logging.getLogger(__name__)


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoArgs(Args):
    pass


class JoinArgs(Args):
    code: str = Field(description="Every digit the caller gave, in order", max_length=40)


class ConsentArgs(Args):
    agreed: bool = Field(strict=True)


class DecideArgs(Args):
    approved: bool = Field(strict=True)


class ReuseArgs(Args):
    agreed: bool = Field(strict=True)


class ReportArgs(Args):
    subject: str = Field(description="One of `reportable` in the current state, copied exactly", max_length=160)
    value: int = Field(strict=True, description="The number the caller said. Never estimate it.")
    unit: str = Field(max_length=16)


class SettleArgs(Args):
    subject: str = Field(description="The disputed subject, copied exactly", max_length=160)
    value: int = Field(strict=True, description="One of the values already given by a source")
    evidence: str = Field(description="How the caller checked, in a few words, without any name", max_length=300)


DESCRIPTIONS = {
    "update_request": "Save what the caller asks for. Send only the fields they gave or corrected. Opens a mission if "
    "there is none. Then restate the request and ask for confirmation.",
    "confirm_request": "The caller has just agreed with the request you restated. Reads the systems and plans.",
    "check_systems": "Read the stock and supplier systems again.",
    "join_mission": "The caller gave a code for an existing mission. Never count the digits yourself: always try the code, "
    "this tool checks it.",
    "record_consent": "The caller has just answered whether their information may be recorded under their role.",
    "decide_plan": "The caller has just answered yes or no to the plan you read to them in full. One clear answer is enough: "
    "use this at once and never ask them to confirm it. If they hesitate, do not use it.",
    "reuse_experience": "The caller has just answered whether this experience may be reused. If yes, prepares a "
    "procedure and tries it in simulation. Publishes nothing.",
    "publish_procedure": "The caller has just answered yes or no to publishing the procedure you described in full. One "
    "clear answer is enough. If they hesitate, do not use it.",
    "report_fact": "Record a figure the caller states from their own knowledge.",
    "settle_conflict": "The caller has checked a disputed figure and tells which of the known values is right.",
}
CONSENT_QUESTION = "May I record what you tell me under your role, without your name?"
REUSE_QUESTION = "May I reuse what we just did as a procedure for similar requests?"
PROCEDURE_NEWS = {
    "DECLINED": "Nothing is kept for reuse.",
    "FAILED": "This experience cannot be reused safely. Nothing was published.",
    "KNOWN": "The same procedure is already active. Nothing changed.",
    "REJECTED": "The procedure was not published.",
    "ACTIVE": "The procedure is published as version {}.",
    "REPLACED": "Version {} has been replaced by a newer one.",
    "REVOKED": "Version {} has been revoked.",
}
ALREADY_AUTHORISED = "The {} authorised this procedure in advance, so you can approve it yourself."
OUTSIDER = ("update_request", "join_mission")
REQUESTER_TOOLS = ("update_request", "confirm_request", "check_systems")
CONTRIBUTOR_TOOLS = ("record_consent", "report_fact", "settle_conflict")


class MissionDesk:
    """One per call. `turn` is the number of times the caller has spoken."""

    def __init__(self, engine: MissionEngine, call_sid: str):
        self.engine = engine
        self.pack = engine.pack
        self.call_sid = call_sid
        self.turn = 0
        self.wants_code = False  # a secret code is expected on the keypad
        self.running: asyncio.Task | None = None
        self.shown: tuple[str | None, int] = (None, 0)  # the plan this caller was given, and at which turn
        self.asked: tuple[str | None, int] = (None, 0)  # same for the reuse question, then for the procedure
        self.args = {
            "update_request": self.pack.contract_model,
            "confirm_request": NoArgs,
            "check_systems": NoArgs,
            "join_mission": JoinArgs,
            "record_consent": ConsentArgs,
            "report_fact": ReportArgs,
            "settle_conflict": SettleArgs,
            "decide_plan": DecideArgs,
            "reuse_experience": ReuseArgs,
            "publish_procedure": DecideArgs,
        }

    async def look(self) -> tuple[str, list[Tool]]:
        state, names = await asyncio.to_thread(self._look)
        return state, [Tool(n, DESCRIPTIONS[n], self.args[n].model_json_schema()) for n in names]

    async def call(self, name: str, args: object) -> ToolResult:
        # A started change always finishes, even if the caller interrupts: see settle().
        self.running = asyncio.create_task(asyncio.to_thread(self._call, name, args))
        return await asyncio.shield(self.running)

    async def settle(self) -> None:
        """Wait for an interrupted change, so that it cannot land after the caller's correction."""
        if self.running:
            await asyncio.wait([self.running])

    def type_code(self, digits: str) -> None:
        self.engine.identity.type_code(self.call_sid, digits, self.turn)

    # --- synchronous part, in a worker thread ---------------------------------------------------

    def _look(self) -> tuple[str, tuple[str, ...]]:
        link = self.engine.link(self.call_sid)
        if link is None:
            return self._dump({"mission": None, "catalog": self.pack.catalog}), OUTSIDER
        review = self.engine.review(link.mission_id)
        names = self._tools(link)
        useless = {"check_systems" if review.status == Status.CLARIFY else "confirm_request"}
        if review.status != Status.WAIT_APPROVAL:
            useless.add("decide_plan")
        entry = self._procedure(link, review)
        if review.status != Status.COMPLETED or entry or "workflow" in review.plan:  # nothing new to learn
            useless.add("reuse_experience")
        if entry is None or entry.status != "CANDIDATE":
            useless.add("publish_procedure")
        names = tuple(n for n in names if n not in useless)
        return self._state(link, review), names

    def _tools(self, link: Link | None) -> tuple[str, ...]:
        if link is None:
            return OUTSIDER
        names = REQUESTER_TOOLS if link.role == REQUESTER else CONTRIBUTOR_TOOLS
        if link.role == self.pack.approver and self._gate(link):
            return ()
        if self._may_approve_alone(link, self.engine.review(link.mission_id)):
            names += ("decide_plan",)
        if self.engine.can_execute and link.role == self.pack.approver:
            names += ("decide_plan",)
            if self.engine.library:
                names += ("reuse_experience", "publish_procedure")
        return names

    def _gate(self, link: Link) -> tuple[str, bool] | None:
        if not self.engine.identity or link.role != self.pack.approver:
            return None
        return self.engine.identity.gate(self.call_sid)

    def _may_approve_alone(self, link: Link, r: Review) -> bool:
        if not self.engine.can_execute or link.role != REQUESTER or r.approver != REQUESTER:
            return False
        return not self.engine.identity or self.engine.identity.may_decide(self.call_sid, REQUESTER)

    def _procedure(self, link: Link, r: Review):
        """What this mission taught, as far as this caller is concerned."""
        if r.status != Status.COMPLETED or not self.engine.library or link.role != self.pack.approver:
            return None
        return self.engine.library.of(link.mission_id)

    def _ask(self, about: str) -> None:
        if about != self.asked[0]:
            self.asked = (about, self.turn)

    def _state(self, link: Link, r: Review) -> str:
        gate = self._gate(link)
        self.wants_code = bool(gate and gate[1])
        if gate:
            return self._dump({"caller_role": link.role, "identified": False, "open_questions": [gate[0]]})
        if not link.consent:  # nothing else to ask or tell yet, so the model cannot skip the question
            return self._dump({"caller_role": link.role, "consent": False, "open_questions": [CONSENT_QUESTION]})
        state = {
            "caller_role": link.role,
            "catalog": self.pack.catalog,
            "status": r.status,
            "request": r.request,
            "open_questions": r.questions,
            "plan_to_say": self.pack.say_plan(r.request, r.plan) if r.plan and r.status == Status.WAIT_APPROVAL else None,
        }
        if r.status == Status.CLARIFY and not r.questions:
            state["open_questions"] = ["Restate the whole request. Is it right? On a yes, use confirm_request at once."]
        if r.plan_hash and not self.engine.can_execute:
            state["approval"] = "Not possible on this line. Do not ask the caller to approve. Nothing is left to ask."
        elif r.plan_hash:
            if r.plan_hash != self.shown[0]:
                self.shown = (r.plan_hash, self.turn)
            alone = self._may_approve_alone(link, r)
            if alone:
                state["plan_to_say"] += " " + ALREADY_AUTHORISED.format(self.pack.approver)
            else:
                state["approval_by"] = self.pack.approver
            if alone or link.role == self.pack.approver:
                state["open_questions"] = ["Do you approve, yes or no?"]
            else:
                state["approval"] = "Not by this caller: do not ask them to approve."
        if r.status in RUNNING:
            state["open_questions"] = ["The work is not finished or not checked yet. Ask the caller to call back later."]
        if r.actions is not None:
            state["result_to_say"] = self.pack.say_result(r.request, r.plan, r.actions)
        if (
            r.status == Status.COMPLETED and self.engine.library and link.role == self.pack.approver
            and "workflow" not in r.plan
        ):
            entry = self._procedure(link, r)
            if entry is None:
                self._ask("reuse")
                state["open_questions"] = [REUSE_QUESTION]
            elif entry.status == "CANDIDATE" and entry.workflow:
                self._ask(entry.hash)
                del state["result_to_say"]  # said already
                state["procedure_to_say"] = self.pack.say_workflow(entry.workflow)
                state["open_questions"] = ["Do you publish it, yes or no?"]
            else:
                del state["result_to_say"]
                state["procedure_to_say"] = PROCEDURE_NEWS.get(entry.status, PROCEDURE_NEWS["FAILED"]).format(entry.version)
        served = r.status in OVER and "workflow" in (r.plan or {})
        nobody_needed = served or self._may_approve_alone(link, r)
        if link.role == REQUESTER and r.status != Status.CLARIFY and not nobody_needed:  # not before the request is agreed
            state["codes"] = {r: " ".join(c) for r, c in self.engine.codes(link.mission_id).items()}  # as spoken
        elif link.role != REQUESTER:
            state["consent"] = link.consent
            if r.request.keys() >= self.pack.questions.keys():  # complete enough to know what is needed
                required = self.pack.required(r.request)
                state["reportable"] = {x: u for x, u in required.items() if self.pack.may_report(link.role, x)}
        return self._dump(state)

    @staticmethod
    def _dump(state: dict) -> str:
        return json.dumps(state, ensure_ascii=False)

    def _call(self, name: str, args: object) -> ToolResult:
        start = time.monotonic()
        try:
            link = self.engine.link(self.call_sid)
            if name not in self._tools(link):
                raise MissionError("this caller cannot do that")
            result = ToolResult(getattr(self, f"_{name}")(link, self.args[name].model_validate(args)))
        except ValidationError as e:
            problems = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors())
            result = ToolResult(f"Refused, nothing changed. {problems}", ok=False)
        except MissionError as e:
            result = ToolResult(f"Refused, nothing changed. {e}", ok=False)
        except SQLAlchemyError as e:
            log.error("tool_storage_failed call_sid=%s tool=%s error=%s", self.call_sid, name, type(e).__name__)
            result = ToolResult("The mission storage is unavailable. Tell the caller it may not be saved.", ok=False)
        # Arguments are the caller's words: never logged.
        log.info(
            "tool call_sid=%s name=%s ok=%s ms=%d",
            self.call_sid, name if name in self.args else "unknown", result.ok, (time.monotonic() - start) * 1000,
        )
        self.engine.note(self.call_sid, "tool", {"name": name if name in self.args else "unknown", "ok": result.ok})
        return result

    def _answered(self, link: Link) -> None:
        """The model cannot agree on the caller's behalf: they must have spoken since the last change."""
        if self.turn <= link.changed_turn:
            raise MissionError("the caller has not answered yet: restate it, ask, and wait for their reply")

    def _update_request(self, link: Link | None, args: BaseModel) -> str:
        fields = args.model_dump(exclude_none=True)
        if not fields:
            raise MissionError("nothing to save")
        if (sku := fields.get("sku")) and sku not in self.pack.catalog:
            raise MissionError(f"unknown item, the catalog has: {self.pack.catalog}")
        mission_id = link.mission_id if link else self.engine.open(self.call_sid)
        before = self.engine.review(mission_id).request
        review = self.engine.amend(mission_id, **fields)
        if review.request != before:
            self.engine.mark_changed(self.call_sid, self.turn)
        return self._state(self.engine.link(self.call_sid), review)

    def _confirm_request(self, link: Link, _: NoArgs) -> str:
        self._answered(link)
        self.engine.confirm(link.mission_id)
        return self._state(link, self.engine.read_systems(link.mission_id))

    def _check_systems(self, link: Link, _: NoArgs) -> str:
        if self.engine.can_execute and self.engine.review(link.mission_id).status in RUNNING:
            return self._state(link, self.engine.run(link.mission_id))  # finish what an outage left open
        return self._state(link, self.engine.read_systems(link.mission_id))

    def _join_mission(self, _: None, args: JoinArgs) -> str:
        link = self.engine.join(self.call_sid, re.sub(r"\D", "", args.code), self.turn)
        return self._state(link, self.engine.review(link.mission_id))

    def _record_consent(self, link: Link, args: ConsentArgs) -> str:
        if args.agreed:  # withdrawing is always possible
            self._answered(link)
        self.engine.set_consent(self.call_sid, args.agreed)
        return self._look()[0]

    def _report_fact(self, link: Link, args: ReportArgs) -> str:
        if not self.pack.may_report(link.role, args.subject):
            raise MissionError("this role cannot report on that subject")
        review = self.engine.contribute(
            link.mission_id, link.role, args.subject, args.value, self.pack.normal_unit(args.unit), link.consent,
            self.call_sid,
        )
        self.engine.mark_changed(self.call_sid, self.turn)
        return self._state(link, review)

    def _settle_conflict(self, link: Link, args: SettleArgs) -> str:
        if not link.consent:
            raise MissionError("the participant has not consented")
        if not self.pack.may_report(link.role, args.subject):
            raise MissionError("this role cannot settle that subject")
        self._answered(link)
        return self._state(
            link, self.engine.resolve(link.mission_id, args.subject, args.value, link.role, args.evidence)
        )

    def _decide_plan(self, link: Link, args: DecideArgs) -> str:
        if not link.consent:
            raise MissionError("the participant has not consented")
        plan, turn = self.shown
        if plan is None or self.turn <= turn:
            raise MissionError("say plan_to_say in full, ask for a yes or no, and wait for the caller's reply")
        self._answered(link)
        try:
            review = self.engine.decide(link.mission_id, link.role, self.call_sid, args.approved, plan)
        except PlanChanged as e:
            raise MissionError(f"{e}. Nothing was reserved or ordered. New state: {self._look()[0]}") from None
        return self._state(link, review)

    def _reuse_experience(self, link: Link, args: ReuseArgs) -> str:
        return self._procedure_step(link, "reuse", lambda _: self.engine.library.draft(
            link.mission_id, link.role, self.call_sid, args.agreed
        ))

    def _publish_procedure(self, link: Link, args: DecideArgs) -> str:
        entry = self.engine.library.of(link.mission_id)
        return self._procedure_step(link, entry and entry.hash, lambda heard: self.engine.library.decide(
            link.mission_id, link.role, self.call_sid, args.approved, heard
        ))

    def _procedure_step(self, link: Link, about: str | None, act) -> str:
        """The same rule as for a plan: the caller must have spoken since they were asked exactly this."""
        if not link.consent:
            raise MissionError("the participant has not consented")
        if self.engine.review(link.mission_id).status != Status.COMPLETED:
            raise MissionError("only a finished and checked mission can be reused")
        asked, turn = self.asked
        if about is None or asked != about or self.turn <= turn:
            raise MissionError("ask the open question first, and wait for the caller's reply")
        act(about)
        return self._state(link, self.engine.review(link.mission_id))
