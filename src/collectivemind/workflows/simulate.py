"""Try a candidate before anyone can publish it. Everything lives in memory: the real database is not even passed here.

The same approval and execution code as a real mission is used, on an imaginary business system.
"""

import copy
import logging
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from collectivemind.config import LabMode, Settings
from collectivemind.missions.execution import ActingEngine
from collectivemind.missions.model import Claim, MissionError, Status
from collectivemind.storage.models import Base, Call
from collectivemind.tools.registry import ActionRefused, Document, build_registry
from collectivemind.workflows.dsl import FACT, NotApplicable, Workflow, plan
from collectivemind.workflows.learn import Trace

SILENT = logging.Logger("simulation")  # attached to nothing: imagined failures must not look like real ones
SILENT.addHandler(logging.NullHandler())
ELSEWHERE = "NOT_APPLICABLE"


class Sandbox:
    """An imaginary business system. `fault` may break the last kind of change."""

    url = "lab://sandbox"

    def __init__(self, domain, tools: dict, facts: dict[str, int], fault: Callable | None = None):
        self.domain, self.facts, self.fault = domain, dict(facts), fault
        self.limits = {t.kind: domain.workflow_tools[k].limit for k, t in tools.items() if k in domain.workflow_tools}
        self.documents: dict[str, Document] = {}

    def read(self, contract: dict) -> list[Claim]:
        kinds = {limit: kind for kind, limit in self.limits.items()}
        claims = []
        for subject, unit in self.domain.required(contract).items():
            kind, place, sku = subject.split("/", 2)
            value = self.available(kinds[kind], place, sku) if kind in kinds else self.facts[subject]
            claims.append(Claim(subject, value, unit, "simulated system"))
        return claims

    def available(self, kind: str, place: str, sku: str) -> int:
        taken = sum(d.quantity for d in self.documents.values() if (d.kind, d.place, d.sku) == (kind, place, sku))
        return self.facts[f"{self.limits[kind]}/{place}/{sku}"] - taken

    def find(self, key: str) -> Document | None:
        return self.documents.get(key)

    def write(self, key: str, kind: str, place: str, sku: str, quantity: int) -> Document:
        def record() -> Document:
            if quantity > self.available(kind, place, sku):
                raise ActionRefused("not_enough")
            # No deduplication on purpose: a second write for the same key must show.
            unique = key if key not in self.documents else f"{key}#{len(self.documents)}"
            self.documents[unique] = Document(f"SIM-{len(self.documents) + 1}", kind, place, sku, quantity)
            return self.documents[unique]

        return self.fault(kind, record) if self.fault else record()


@dataclass(frozen=True)
class Outcome:
    status: str
    done: list[tuple[str, str, int]]  # kind, place, quantity


@dataclass(frozen=True)
class Case:
    name: str
    expected: str
    actual: str
    ok: bool


@dataclass(frozen=True)
class Report:
    cases: list[Case] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return bool(self.cases) and all(c.ok for c in self.cases)


def play(
    w: Workflow, domain, request: dict, facts: dict[str, int],
    approve: bool = True, before_approval: Callable[[Sandbox], None] | None = None, fault: Callable | None = None,
) -> Outcome:
    """One whole imaginary mission, planned by the workflow."""
    db = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    try:
        Base.metadata.create_all(db)
        with Session(db) as s, s.begin():
            s.add(Call(call_sid="SIM", status="simulated"))
        guard = Settings(_env_file=None, lab_mode=LabMode.LAB_WRITE, write_host_allowlist="sandbox").check_write
        box = Sandbox(domain, build_registry(None, guard), facts, fault)
        guided = copy.copy(domain)
        guided.plan = lambda contract, known: plan(w, contract, known)
        engine = ActingEngine(db, guided, box, build_registry(box, guard), pause=0)
        engine.log = SILENT

        mission = engine.open("SIM")
        engine.amend(mission, **request)
        engine.confirm(mission)
        engine.read_systems(mission)
        needed = domain.required(request)
        checks = [c.removeprefix(FACT).split(".") for c in w.human_checks]
        subjects = [f"{kind}/{place}/{request['sku']}" for kind, place in checks]
        subjects = subjects or [x for x in needed if domain.may_report(w.approver, x)][:1]
        try:
            for x in subjects:
                review = engine.contribute(mission, w.approver, x, facts[x], needed[x], True)
            if review.status == Status.WAIT_APPROVAL:
                if before_approval:
                    before_approval(box)
                review = engine.decide(mission, w.approver, "SIM", approve, review.plan_hash)
            status = str(review.status)
        except NotApplicable:
            status = ELSEWHERE
        except MissionError:
            status = "REFUSED"
        return Outcome(status, [(d.kind, d.place, d.quantity) for d in box.documents.values()])
    finally:
        db.dispose()


def simulate(w: Workflow, t: Trace, domain, tools: dict) -> Report:
    """Variants are derived from the mission itself, so a workflow is tried on what it claims to know."""
    sku, need, cases = t.request["sku"], t.request["quantity"], []
    changes = [(tools[x["tool_key"]].kind, domain.workflow_tools[x["tool_key"]], x["input"]) for x in t.steps]
    original = [(kind, x[use.place], x["quantity"]) for kind, use, x in changes]
    sources = [f"{use.limit}/{x[use.place]}/{sku}" for _, use, x in changes]
    exact = t.facts | {s: q for s, (_, _, q) in zip(sources, original, strict=True)}  # every used source just suffices

    def total(o: Outcome) -> int:
        return sum(q for _, _, q in o.done)

    def check(name: str, expected: str, o: Outcome, ok: bool) -> None:
        cases.append(Case(name, expected, f"{o.status}, {len(o.done)} documents, {total(o)} units", ok))

    def nothing(o: Outcome, *statuses: str) -> bool:
        return o.status in statuses and not o.done

    o = play(w, domain, t.request, t.facts)
    check("same mission again", "the very same documents", o, o.status == "COMPLETED" and o.done == original)

    # Another item, other quantities: any figure or item copied from the mission would show here.
    small = [(k, p, max(1, q * 3 // 4)) for k, p, q in original]
    other = t.request | {"sku": f"{sku[:60]}-NEW", "quantity": sum(q for _, _, q in small)}

    def renamed(facts: dict[str, int]) -> dict[str, int]:
        return {s.rsplit("/", 1)[0] + "/" + other["sku"]: v for s, v in facts.items()}

    known = renamed(t.facts | {s: q for s, (_, _, q) in zip(sources, small, strict=True)})
    o = play(w, domain, other, known)
    check("another item and quantity", "recomputed and complete", o, o.status == "COMPLETED" and o.done == small)
    same = [s["input"] for s in plan(w, other, known)["steps"]] == [s["input"] for s in domain.plan(other, known)["steps"]]
    check("independent planner", "the same plan", o, same)

    o = play(w, domain, t.request, t.facts | {sources[0]: need * 2})
    first = [(*original[0][:2], need)]
    check("more than enough at the first place", "one document, nothing useless", o, o.status == "COMPLETED" and o.done == first)

    o = play(w, domain, t.request, exact | {sources[-1]: exact[sources[-1]] - 1})
    check("one unit short", "never announced as complete", o,
          o.status == ELSEWHERE and not o.done or o.status in ("PARTIAL", "BLOCKED") and total(o) == need - 1)

    def one_less(box: Sandbox) -> None:
        box.facts[sources[0]] -= 1

    o = play(w, domain, t.request, exact, before_approval=one_less)
    check("stock changes before the approval", "nothing written", o, nothing(o, "REFUSED", ELSEWHERE))

    o = play(w, domain, t.request, t.facts, approve=False)
    check("approval refused", "nothing written", o, nothing(o, "BLOCKED"))

    last = original[-1][0]

    def down(kind: str, record: Callable) -> Document:
        if kind == last:
            raise TimeoutError
        return record()

    o = play(w, domain, t.request, t.facts, fault=down)
    before = [d for d in original if d[0] != last]
    check("last system down", "earlier steps kept, not complete", o, o.status == "PARTIAL" and o.done == before)

    lost = [last]

    def answer_lost(kind: str, record: Callable) -> Document:
        doc = record()
        if kind in lost:
            lost.remove(kind)
            raise TimeoutError
        return doc

    o = play(w, domain, t.request, t.facts, fault=answer_lost)
    check("answer lost after writing", "no duplicate", o, o.status == "COMPLETED" and o.done == original)

    for kind, use, x in changes:
        if use.delay:
            late = {f"{use.delay}/{x[use.place]}/{sku}": t.request["deadline_hours"] + 1}
            o = play(w, domain, t.request, t.facts | late)
            check("delivery too late", "not ordered, not complete", o,
                  o.status != "COMPLETED" and all(d[0] != kind for d in o.done))

    for c in w.conditions:
        if c.left.startswith(FACT) and c.right == 0:
            subject = "/".join([*c.left.removeprefix(FACT).split("."), sku])
            o = play(w, domain, t.request, t.facts | {subject: 1})
        elif c.left == "$quantity":
            subject = "/".join([*str(c.right).removeprefix(FACT).split("."), sku])
            o = play(w, domain, t.request, t.facts | {subject: need - 1})
        else:
            place = next(n for k in domain.first_sources for n in sorted(domain.fact_names())
                         if n.startswith(f"{k}.") and not n.endswith(f".{c.right}")).split(".")[1]
            o = play(w, domain, t.request | {c.left[1:]: place}, t.facts)
        check(f"outside what was learned: {c.left} {c.op} {c.right}", "back to the normal path", o, nothing(o, ELSEWHERE))
    return Report(cases)
