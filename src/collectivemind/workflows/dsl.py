"""A reusable workflow: plain data, checked before any use. No loop, no code, no URL, no free expression.

`load` accepts or refuses a definition; `plan` computes the steps of a new mission from fresh facts. Neither writes.
"""

import hashlib
import json
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

READ, VERIFY = "stock.read", "action.verify"
FACT = "$fact."


class InvalidWorkflow(Exception):
    """Refused. `problems` name the faults and are safe to show."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


class NotApplicable(Exception):
    """This workflow says nothing about this mission: use the normal path."""


class Part(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Rule(Part):
    """What is still needed, but never more than what this source has."""

    min: list[str] = Field(min_length=2, max_length=2)


class Condition(Part):
    left: str = Field(max_length=80)
    op: Literal["eq", "le"]
    right: int | str = Field(union_mode="left_to_right")


class Step(Part):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    tool_key: str = Field(max_length=80)
    deps: list[str] = Field(max_length=10)
    requires_approval: bool = False
    facts: list[str] = Field(default=[], max_length=20)  # what the reading step reads
    when: list[Condition] = Field(default=[], max_length=5)  # otherwise the step is left out
    input_map: dict[str, str | Rule] = {}


class Limits(Part):
    max_quantity: int = Field(gt=0, le=100_000)
    valid_days: int = Field(gt=0, le=90)
    max_runs_per_day: int = Field(gt=0, le=100)


class Workflow(Part):
    schema_version: Literal[1]
    workflow_type: Literal["replenishment"]
    variables: dict[str, Literal["text", "positive_integer"]]
    conditions: list[Condition] = Field(max_length=10)  # otherwise the whole workflow does not apply
    steps: list[Step] = Field(min_length=3, max_length=10)
    human_checks: list[str] = Field(max_length=10)  # facts a person must confirm each time
    approver: str
    limits: Limits
    postcondition: Literal["verified_total == $quantity"]

    @property
    def hash(self) -> str:
        """An approval covers one exact definition."""
        return hashlib.sha256(json.dumps(self.model_dump(), sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class ToolUse:
    """How a domain lets workflows use a tool that changes something."""

    place: str  # the input naming where
    limit: str  # the kind of fact that bounds the quantity
    delay: str | None = None  # the kind of fact that must fit in the deadline


class Domain(Protocol):
    approver: str
    workflow_tools: dict[str, ToolUse]
    first_sources: tuple[str, ...]  # kinds that must never be passed over in silence

    def fact_names(self) -> set[str]: ...

    def workflow_variables(self) -> dict[str, str]: ...

    def may_report(self, role: str, subject: str) -> bool: ...


def load(raw: object, domain: Domain, tools: dict) -> Workflow:
    """`tools` is the closed registry: what is not in it does not exist."""
    try:
        w = Workflow.model_validate(raw)
    except ValidationError as e:
        raise InvalidWorkflow([f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()]) from None
    if problems := _structure(w, tools) or _meaning(w, domain, tools):  # the meaning of a broken graph is undefined
        raise InvalidWorkflow(problems)
    return w


def _structure(w: Workflow, tools: dict) -> list[str]:
    ids = [s.id for s in w.steps]
    if len(set(ids)) < len(ids):
        return ["two steps have the same id"]
    if unknown := {d for s in w.steps for d in s.deps} - set(ids):
        return [f"unknown dependency: {', '.join(sorted(unknown))}"]
    if unknown := {s.tool_key for s in w.steps} - {READ, VERIFY, *tools}:
        return [f"unregistered tool: {', '.join(sorted(unknown))}"]
    try:
        order = list(TopologicalSorter({s.id: s.deps for s in w.steps}).static_order())
    except CycleError:
        return ["the steps form a cycle"]
    if order != ids and any(ids.index(d) > ids.index(s.id) for s in w.steps for d in s.deps):
        return ["a step comes before one it depends on"]
    kinds = [s.tool_key for s in w.steps]
    if kinds[0] != READ or kinds[-1] != VERIFY or kinds.count(READ) != 1 or kinds.count(VERIFY) != 1:
        return ["a workflow reads first, verifies last, and does each once"]
    # `$remaining` only has a meaning if each change comes after all the previous ones.
    before: dict[str, set[str]] = {}
    for i, s in enumerate(w.steps):
        before[s.id] = set(s.deps).union(*(before[d] for d in s.deps))
        if before[s.id] != set(ids[:i]):
            return [f"{s.id}: must come after every earlier step"]
    return []


def _meaning(w: Workflow, domain: Domain, tools: dict) -> list[str]:
    bad = []
    fields = domain.workflow_variables()
    known = {FACT + n for n in domain.fact_names()}
    read, *changes, verify = w.steps
    if w.variables != fields:
        bad.append(f"variables must be exactly: {fields}")
    if set(read.facts) != known:
        bad.append(f"{read.id}: must read exactly: {', '.join(sorted(known))}")
    for s in (read, verify):
        if s.input_map or s.when or s.requires_approval:
            bad.append(f"{s.id}: takes no input, condition or approval")
    if verify.facts:
        bad.append(f"{verify.id}: reads no fact")
    if w.approver != domain.approver:
        bad.append(f"only the {domain.approver} approves")
    for ref in w.human_checks:
        if ref not in known or not domain.may_report(w.approver, _subject(ref, "")):
            bad.append(f"nobody can check {ref}")
    for c in [*w.conditions, *(c for s in changes for c in s.when)]:
        if not _typed(c, fields, known):
            bad.append(f"invalid condition: {c.left} {c.op} {c.right}")

    used, nearest = set(), []
    for s in changes:
        use = domain.workflow_tools.get(s.tool_key)
        if use is None:
            bad.append(f"{s.id}: this domain does not use {s.tool_key}")
            continue
        if not s.requires_approval:
            bad.append(f"{s.id}: a change requires an approval")
        if s.facts:
            bad.append(f"{s.id}: only the first step reads facts")
        if set(s.input_map) != set(tools[s.tool_key].input_model.model_fields):
            bad.append(f"{s.id}: wrong inputs")
            continue
        place = s.input_map[use.place]
        source = f"{FACT}{use.limit}.{place}"
        if s.input_map["sku"] != "$sku":
            bad.append(f"{s.id}: the item must be the variable $sku")
        if source not in known:
            bad.append(f"{s.id}: unknown place")
        if source in used:
            bad.append(f"{s.id}: {place} is already used")
        used.add(source)
        if use.limit in domain.first_sources:
            nearest.append((Condition(left=f"${use.place}", op="eq", right=str(place)), source))
        if s.input_map["quantity"] != Rule(min=["$remaining", source]):  # a copied figure ends here
            bad.append(f"{s.id}: the quantity must be the smaller of $remaining and {source}")
        in_time = use.delay and Condition(left=f"{FACT}{use.delay}.{place}", op="le", right="$deadline_hours")
        if s.when != ([in_time] if in_time else []):
            bad.append(f"{s.id}: must depend on its delivery time, and on nothing else")
    if len(nearest) > 1 and nearest[0][0] not in w.conditions:  # what is already on site goes first
        bad.append(f"with several places, the first one must be the destination: {nearest[0][0].right}")
    if not changes:
        bad.append("a workflow must change something")
    # A stock may be ignored if it is empty, or if the destination itself has enough.
    enough = Condition(left="$quantity", op="le", right=nearest[0][1]) if nearest else None
    if enough in w.conditions and nearest[0][0] in w.conditions:
        return bad
    excluded = {c.left for c in w.conditions if c.op == "le" and c.right == 0}
    for ref in sorted(known - used - excluded):
        if ref.split(".")[1] in domain.first_sources:
            bad.append(f"{ref} is neither used nor excluded")
    return bad


def _typed(c: Condition, fields: dict[str, str], known: set[str]) -> bool:
    def number(x: int | str) -> bool:
        return x in known or fields.get(str(x).removeprefix("$")) == "positive_integer" and str(x).startswith("$")

    if c.op == "le":
        return number(c.left) and (type(c.right) is int and c.right == 0 or number(c.right))
    text = c.left.startswith("$") and fields.get(c.left[1:]) == "text"
    return text and isinstance(c.right, str) and 0 < len(c.right) <= 64 and not c.right.startswith("$")


def _subject(ref: str, sku: str) -> str:
    _, kind, place = ref.split(".")
    return f"{kind}/{place}/{sku}"


def plan(w: Workflow, contract: dict, facts: dict[str, int]) -> dict:
    """Same shape as `StockPack.plan`, so that approval and execution do not change. Only for a loaded workflow."""
    if missing := [n for n in w.variables if contract.get(n) is None]:
        raise NotApplicable(f"missing: {', '.join(missing)}")

    def value(x: int | str) -> int | str:
        if isinstance(x, str) and x.startswith(FACT):
            subject = _subject(x, contract["sku"])
            if subject not in facts:
                raise NotApplicable(f"unknown fact: {subject}")
            return facts[subject]
        return contract[x[1:]] if isinstance(x, str) and x.startswith("$") else x

    def holds(c: Condition) -> bool:
        left, right = value(c.left), value(c.right)
        return left == right if c.op == "eq" else left <= right

    for ref in w.steps[0].facts:
        value(ref)
    for c in w.conditions:
        if not holds(c):
            raise NotApplicable(f"not covered: {c.left} {c.op} {c.right}")

    left, steps, on_time = contract["quantity"], [], True
    for s in w.steps[1:-1]:
        if not all(map(holds, s.when)):
            on_time = False
            continue
        if quantity := min(left, value(s.input_map["quantity"].min[1])):
            args = {k: quantity if isinstance(v, Rule) else value(v) for k, v in s.input_map.items()}
            steps.append(_planned(s, [x["id"] for x in steps], args))
            left -= quantity
    if steps:
        steps.append(_planned(w.steps[-1], [x["id"] for x in steps], {}))
    return {"steps": steps, "requested": contract["quantity"], "shortfall": left, "supplier_on_time": on_time}


def _planned(s: Step, deps: list[str], args: dict) -> dict:
    return {"id": s.id, "tool_key": s.tool_key, "deps": deps, "requires_approval": s.requires_approval, "input": args}
