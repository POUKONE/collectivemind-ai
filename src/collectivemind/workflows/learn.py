"""From one verified success to a candidate workflow. Done by code: reproducible, and nothing can be invented.

Only what the mission showed is kept. Its figures become rules, or disappear; no spoken word is ever copied.
"""

from dataclasses import dataclass

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from collectivemind.missions.model import Claim, Status, reconcile
from collectivemind.storage.models import ActionRow, ApprovalRow, ClaimRow, Mission, ResolutionRow
from collectivemind.workflows.dsl import FACT, READ, VERIFY, Workflow, load

VALID_DAYS, RUNS_PER_DAY = 30, 5  # proposed to the approver, who may refuse


class NotLearnable(Exception):
    """This mission is not a proof that anything works."""


@dataclass(frozen=True)
class Trace:
    """What a finished mission established."""

    request: dict
    facts: dict[str, int]  # settled values, by subject
    steps: list[dict]  # verified changes, in order: id, tool_key, input
    overruled: set[str]  # subjects where a person proved a system wrong
    approver: str


def read_trace(db: Engine, mission_id: str, domain) -> Trace:
    with Session(db) as s:
        m = s.get(Mission, mission_id)
        if m is None or m.domain != domain.domain:
            raise NotLearnable("unknown mission")
        if m.status != Status.COMPLETED:
            raise NotLearnable(f"only a complete success can be reused, this mission is {m.status}")
        done = {a.step_id: a for a in s.scalars(select(ActionRow).where(ActionRow.mission_id == m.id))}
        planned = [x for x in m.plan["steps"] if x["tool_key"] != VERIFY]
        if [x["id"] for x in planned if x["id"] in done] != [x["id"] for x in planned] or len(done) != len(planned):
            raise NotLearnable("the actions do not match the plan")
        for x in planned:
            a = done[x["id"]]
            if a.status != "VERIFIED" or a.verified_at is None or a.input != x["input"]:
                raise NotLearnable(f"{a.step_id} has no proof")
        approvals = select(ApprovalRow).where(ApprovalRow.mission_id == m.id).order_by(ApprovalRow.id.desc()).limit(1)
        approval = s.scalars(approvals).one_or_none()
        if approval is None or not approval.approved:
            raise NotLearnable("nobody approved this mission")
        rows = s.scalars(select(ClaimRow).where(ClaimRow.mission_id == m.id).order_by(ClaimRow.id))
        needed = domain.required(m.contract)
        claims = [Claim(r.subject, r.value, r.unit, r.source, r.human) for r in rows if needed.get(r.subject) == r.unit]
        settled = s.scalars(select(ResolutionRow).where(ResolutionRow.mission_id == m.id))
        facts = reconcile(claims, {r.subject: r.value for r in settled}).facts
        disputed = {c.subject for c in claims if c.human and any(
            x.subject == c.subject and not x.human and x.value != c.value for x in claims)}
        overruled = {c.subject for c in claims if c.subject in disputed and not c.human and c.value != facts.get(c.subject)}
        steps = [{k: x[k] for k in ("id", "tool_key", "input")} for x in planned]
        return Trace(dict(m.contract), facts, steps, overruled, approval.role)


def extract(t: Trace, domain, tools: dict) -> Workflow:
    """Generalise, then submit the result to the same checks as any other definition."""
    sku, left = t.request["sku"], t.request["quantity"]

    def ref(subject: str) -> str:
        return FACT + ".".join(subject.split("/")[:2])

    changes, used = [], []
    for step in t.steps:
        use = domain.workflow_tools.get(step["tool_key"])
        if use is None:
            raise NotLearnable(f"{step['tool_key']} cannot be reused")
        place = step["input"][use.place]
        source = f"{use.limit}/{place}/{sku}"
        # One example fits many rules: 80 may be what was missing, or all the supplier had. The smaller of the two
        # is the only one that can never take too much, and it must give back exactly what was done.
        if source not in t.facts or step["input"] != {
            use.place: place, "sku": sku, "quantity": min(left, t.facts[source])
        }:
            raise NotLearnable(f"no rule explains {step['id']}")
        left -= step["input"]["quantity"]
        changes.append({
            "id": step["id"], "tool_key": step["tool_key"], "deps": ["read", *(c["id"] for c in changes)],
            "requires_approval": True,
            "when": [{"left": f"{FACT}{use.delay}.{place}", "op": "le", "right": "$deadline_hours"}] if use.delay else [],
            "input_map": {use.place: place, "sku": "$sku", "quantity": {"min": ["$remaining", ref(source)]}},
        })
        used.append(source)
    if left:
        raise NotLearnable("the verified actions do not add up to the request")

    first_kinds = [u for u in domain.workflow_tools.values() if u.limit in domain.first_sources]
    conditions = [{"left": f"${u.place}", "op": "eq", "right": t.request[u.place]} for u in first_kinds]
    for subject in sorted(t.facts.keys() - set(used)):
        if subject.split("/")[0] in domain.first_sources:
            if t.facts[subject] == 0:
                conditions.append({"left": ref(subject), "op": "le", "right": 0})
            else:  # it had some, but was not needed: only true again if the first place is enough
                enough = {"left": "$quantity", "op": "le", "right": ref(used[0])}
                conditions += [enough] if enough not in conditions else []

    return load({
        "schema_version": 1,
        "workflow_type": "replenishment",
        "variables": domain.workflow_variables(),
        "conditions": conditions,
        "steps": [
            {"id": "read", "tool_key": READ, "deps": [], "facts": sorted(FACT + n for n in domain.fact_names())},
            *changes,
            {"id": "verify", "tool_key": VERIFY, "deps": [c["id"] for c in changes]},
        ],
        "human_checks": sorted(ref(x) for x in t.overruled),
        "approver": t.approver,
        "limits": {
            "max_quantity": t.request["quantity"], "valid_days": VALID_DAYS, "max_runs_per_day": RUNS_PER_DAY,
        },
        "postcondition": "verified_total == $quantity",
    }, domain, tools)
