"""The workflow language: what it refuses, and what it computes. Nothing here can write."""

import copy
import json
import random
from itertools import product

import pytest
from test_missions import FIXTURES

from collectivemind.packs.stock import StockPack
from collectivemind.tools.registry import build_registry
from collectivemind.workflows.dsl import InvalidWorkflow, NotApplicable, load, plan

PACK = StockPack()
TOOLS = build_registry(None, None)
FACTS = ["$fact.stock.LAB-A", "$fact.stock.LAB-B", "$fact.supplier.LAB-F01", "$fact.lead_time.LAB-F01"]
IN_TIME = {"left": FACTS[3], "op": "le", "right": "$deadline_hours"}
NO_STOCK_A = {"left": FACTS[0], "op": "le", "right": 0}
FOR_A = {"left": "$site", "op": "eq", "right": "LAB-A"}


def reserve(site, *deps):
    return {
        "id": f"reserve_{site}", "tool_key": "stock.reserve", "deps": ["read", *deps], "requires_approval": True,
        "input_map": {"site": site, "sku": "$sku", "quantity": {"min": ["$remaining", f"$fact.stock.{site}"]}},
    }


def order(*deps):
    return {
        "id": "order", "tool_key": "purchase.create_test_order", "deps": ["read", *deps], "requires_approval": True,
        "when": [IN_TIME],
        "input_map": {"supplier": "LAB-F01", "sku": "$sku", "quantity": {"min": ["$remaining", FACTS[2]]}},
    }


def workflow(*changes, conditions=(NO_STOCK_A, FOR_A)):
    return copy.deepcopy({
        "schema_version": 1,
        "workflow_type": "replenishment",
        "variables": {
            "sku": "text", "quantity": "positive_integer", "unit": "text", "site": "text",
            "deadline_hours": "positive_integer",
        },
        "conditions": list(conditions),
        "steps": [
            {"id": "read", "tool_key": "stock.read", "deps": [], "facts": FACTS},
            *changes,
            {"id": "verify", "tool_key": "action.verify", "deps": [c["id"] for c in changes] or ["read"]},
        ],
        "human_checks": [],
        "approver": "stock manager",
        "limits": {"max_quantity": 200, "valid_days": 30, "max_runs_per_day": 5},
        "postcondition": "verified_total == $quantity",
    })


A1 = workflow(reserve("LAB-B"), order("reserve_LAB-B"))


def request(quantity=200, sku="SKU-CIM-01", site="LAB-A", deadline=24):
    return {"sku": sku, "quantity": quantity, "unit": "bag", "site": site, "deadline_hours": deadline}


def facts(a, b, supplier, lead, sku="SKU-CIM-01"):
    return {f"stock/LAB-A/{sku}": a, f"stock/LAB-B/{sku}": b, f"supplier/LAB-F01/{sku}": supplier, f"lead_time/LAB-F01/{sku}": lead}


# --- what it computes ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["stock_a1", "stock_a2", "stock_a2_surplus", "stock_a2_shortfall"])
def test_one_workflow_covers_new_items_and_quantities(name):
    fx = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    p = plan(load(A1, PACK, TOOLS), fx["request"], facts(
        *fx["stock"].values(), fx["supplier"]["available"], fx["supplier"]["lead_time_hours"], fx["request"]["sku"]))
    done = {s["tool_key"]: s["input"]["quantity"] for s in p["steps"][:-1]}
    want = fx["expected_state"]
    assert (done.get("stock.reserve", 0), done.get("purchase.create_test_order", 0), p["shortfall"]) == (
        want["reserved"], want["ordered"], want["shortfall"])


@pytest.mark.parametrize("raw", [
    A1,
    workflow(reserve("LAB-A"), reserve("LAB-B", "reserve_LAB-A"), order("reserve_LAB-A", "reserve_LAB-B"), conditions=[FOR_A]),
    workflow(reserve("LAB-B"), reserve("LAB-A", "reserve_LAB-B"), order("reserve_LAB-A", "reserve_LAB-B"),
             conditions=[FOR_A | {"right": "LAB-B"}]),
])
def test_it_agrees_with_the_planner_wherever_it_applies(raw):
    """Two independent computations of the same plan, over 2 x 5 x 5 x 4 x 4 x 2 situations."""
    w, applied = load(raw, PACK, TOOLS), 0
    levels = (0, 1, 80, 120, 500)
    for site, a, b, supplier, need, lead in product(
        ("LAB-A", "LAB-B"), levels, levels, (0, 1, 80, 500), (1, 120, 200, 501), (24, 25)
    ):
        contract, known = request(need, site=site), facts(a, b, supplier, lead)
        expected = PACK.plan(contract, known)
        try:
            got = plan(w, contract, known)
        except NotApplicable:
            assert site != raw["conditions"][-1]["right"] or a > 0 and raw is A1
            continue
        applied += 1
        for p in (expected, got):
            for s in p["steps"]:
                s.pop("deps")  # the workflow keeps the learned order, the planner does not need one
        assert got == expected
    assert applied >= 160


def test_a_workflow_without_supplier_admits_what_is_missing():
    p = plan(load(workflow(reserve("LAB-B")), PACK, TOOLS), request(), facts(0, 120, 80, 24))
    assert [s["id"] for s in p["steps"]] == ["reserve_LAB-B", "verify"] and p["shortfall"] == 80


@pytest.mark.parametrize("contract,known,why", [
    (request(), facts(1, 120, 80, 24), "stock.LAB-A"),
    (request(site="LAB-B"), facts(0, 120, 80, 24), "site"),
    (request(), {}, "unknown fact"),
    (request(), facts(0, 120, 80, 24, sku="OTHER"), "unknown fact"),
    (request() | {"deadline_hours": None}, facts(0, 120, 80, 24), "missing: deadline_hours"),
])
def test_outside_what_was_learned_it_does_not_apply(contract, known, why):
    with pytest.raises(NotApplicable, match=why):
        plan(load(A1, PACK, TOOLS), contract, known)


# --- what it refuses (L08) ----------------------------------------------------------------------


def broken(change):
    raw = copy.deepcopy(A1)
    change(raw, *raw["steps"])
    return raw


def put(d, **kw):
    d.update(kw)


BAD = {
    "cycle": (lambda w, r, b, o, v: put(b, deps=["read", "order"]), "cycle"),
    "wrong type": (lambda w, r, b, o, v: put(w["limits"], max_quantity="200"), "max_quantity"),
    "missing tool": (lambda w, r, b, o, v: put(b, tool_key="stock.steal"), "unregistered tool"),
    "shell": (lambda w, r, b, o, v: put(b, command="rm -rf /"), "command"),
    "url as a place": (lambda w, r, b, o, v: put(b["input_map"], site="http://evil"), "unknown place"),
    "unknown dependency": (lambda w, r, b, o, v: put(o, deps=["read", "ghost"]), "ghost"),
    "duplicate id": (lambda w, r, b, o, v: put(o, id="read"), "same id"),
    "copied figure": (lambda w, r, b, o, v: put(b["input_map"], quantity=120), "quantity"),
    "copied figure as text": (lambda w, r, b, o, v: put(b["input_map"], quantity="120"), "smaller of"),
    "copied figure in a condition": (lambda w, r, b, o, v: w["conditions"].append(NO_STOCK_A | {"right": 120}), "invalid condition"),
    "copied item": (lambda w, r, b, o, v: put(b["input_map"], sku="SKU-CIM-01"), "variable"),
    "another source's figure": (lambda w, r, b, o, v: put(b["input_map"], quantity={"min": ["$remaining", FACTS[2]]}), "smaller of"),
    "the whole need": (lambda w, r, b, o, v: put(b["input_map"], quantity={"min": ["$quantity", FACTS[1]]}), "smaller of"),
    "no approval": (lambda w, r, b, o, v: put(o, requires_approval=False), "requires an approval"),
    "other approver": (lambda w, r, b, o, v: put(w, approver="requester"), "only the stock manager"),
    "late supplier accepted": (lambda w, r, b, o, v: o.pop("when"), "delivery time"),
    "order beside the reservation": (lambda w, r, b, o, v: put(o, deps=["read"]), "after every earlier"),
    "not everything verified": (lambda w, r, b, o, v: put(v, deps=["reserve_LAB-B"]), "after every earlier"),
    "no verification": (lambda w, r, b, o, v: w["steps"].pop(), "verifies last"),
    "a source not read": (lambda w, r, b, o, v: put(r, facts=FACTS[1:]), "must read"),
    "stock passed over": (lambda w, r, b, o, v: w["conditions"].pop(0), "neither used nor excluded"),
    "check nobody can do": (lambda w, r, b, o, v: w["human_checks"].append(FACTS[2]), "nobody can check"),
    "missing variable": (lambda w, r, b, o, v: w["variables"].pop("site"), "variables"),
    "endless validity": (lambda w, r, b, o, v: put(w["limits"], valid_days=100000), "valid_days"),
    "reserved twice": (lambda w, r, b, o, v: (put(o, **reserve("LAB-B", "reserve_LAB-B") | {"id": "again"}), o.pop("when"), put(v, deps=["again"])), "already used"),
    "weaker promise": (lambda w, r, b, o, v: put(w, postcondition="true"), "postcondition"),
    "true for zero": (lambda w, r, b, o, v: put(w["conditions"][0], right=False), "right"),
}


@pytest.mark.parametrize("name", BAD)
def test_an_invalid_workflow_is_refused_for_the_right_reason(name):
    change, why = BAD[name]
    with pytest.raises(InvalidWorkflow, match=why.replace("$", r"\$")):
        load(broken(change), PACK, TOOLS)


def spots(x, path=()):
    """Every place in a definition that can be changed."""
    for k, v in x.items() if isinstance(x, dict) else enumerate(x) if isinstance(x, list) else ():
        yield (*path, k)
        yield from spots(v, (*path, k))


def test_whatever_is_accepted_still_plans_correctly():
    """4000 random corruptions of two valid workflows: refused cleanly, or still equal to the planner."""
    rng = random.Random(42)
    both = workflow(reserve("LAB-A"), reserve("LAB-B", "reserve_LAB-A"), order("reserve_LAB-A", "reserve_LAB-B"), conditions=[FOR_A])
    pool = [None, 0, 1, 120, True, "", "x", "$sku", "$site", "$quantity", "$remaining", "LAB-A", "LAB-B", *FACTS, [], {}, "read", "verify"]
    situations = [(request(n, site=site), facts(a, b, s, lead))
                  for site, a, b, s, n, lead in product(("LAB-A", "LAB-B"), (0, 50), (0, 90), (0, 80), (60, 200), (24, 25))]
    accepted = compared = 0
    for i in range(4000):
        raw = copy.deepcopy((A1, both)[i % 2])
        for _ in range(rng.choice((1, 1, 2))):
            *path, last = rng.choice(list(spots(raw)))
            target = raw
            for k in path:
                target = target[k]
            if rng.random() < 0.3:
                del target[last]
            else:
                target[last] = rng.choice(pool)
        try:
            w = load(raw, PACK, TOOLS)
        except InvalidWorkflow:
            continue
        accepted += 1
        for contract, known in situations:
            try:
                got = plan(w, contract, known)
            except NotApplicable:
                continue
            compared += 1
            done = [(s["tool_key"], s["input"], s["requires_approval"]) for s in got["steps"]]
            assert done == [(s["tool_key"], s["input"], s["requires_approval"]) for s in PACK.plan(contract, known)["steps"]], raw
    assert accepted > 50 and compared > 500


def test_a_full_site_may_be_ignored_only_when_the_destination_is_enough():
    enough = {"left": "$quantity", "op": "le", "right": FACTS[0]}
    w = load(workflow(reserve("LAB-A"), conditions=[FOR_A, enough]), PACK, TOOLS)
    assert plan(w, request(), facts(200, 500, 80, 24))["shortfall"] == 0
    with pytest.raises(NotApplicable):
        plan(w, request(), facts(199, 500, 80, 24))
    for conditions in ([enough], [FOR_A], [FOR_A | {"right": "LAB-B"}, enough]):
        with pytest.raises(InvalidWorkflow, match="neither used nor excluded"):
            load(workflow(reserve("LAB-A"), conditions=conditions), PACK, TOOLS)


def test_several_places_need_a_known_destination():
    raw = workflow(reserve("LAB-A"), reserve("LAB-B", "reserve_LAB-A"), conditions=[])
    with pytest.raises(InvalidWorkflow, match="destination"):
        load(raw, PACK, TOOLS)


@pytest.mark.parametrize("raw", [None, [], "x", {}, workflow()])
def test_nonsense_is_refused_without_crashing(raw):
    with pytest.raises(InvalidWorkflow):
        load(raw, PACK, TOOLS)


def test_the_hash_identifies_one_exact_definition():
    w = load(A1, PACK, TOOLS)
    assert load(json.loads(json.dumps(A1, sort_keys=True)), PACK, TOOLS).hash == w.hash
    assert load(broken(lambda w, *_: put(w["limits"], max_quantity=201)), PACK, TOOLS).hash != w.hash


def test_a_person_can_be_required_to_confirm_a_figure():
    w = load(broken(lambda w, *_: w["human_checks"].append(FACTS[1])), PACK, TOOLS)
    assert w.human_checks == [FACTS[1]]
