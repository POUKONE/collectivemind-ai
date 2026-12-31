"""From a real (fictional-ledger) mission to a tried candidate. No phone, no model."""

import dataclasses
import json
import time

import pytest
from test_actions import A1, MANAGER, documents, shop  # noqa: F401  fixtures

from collectivemind.missions.model import Status
from collectivemind.packs.stock import StockPack
from collectivemind.workflows.dsl import InvalidWorkflow, load
from collectivemind.workflows.learn import NotLearnable, extract, read_trace
from collectivemind.workflows.simulate import simulate

PACK = StockPack()


@pytest.fixture
def lived(shop, tmp_path):  # noqa: F811
    """Live one mission through approval and execution, in an invented situation."""
    n = 0

    def go(a=0, b=120, supplier=80, need=200, says=None, settles=None, site="LAB-A", approved=True):
        nonlocal n
        n += 1
        path = tmp_path / f"world{n}"
        request = {"sku": "SKU-CIM-01", "quantity": need, "unit": "bag", "site": site, "deadline_hours": 24}
        world = {"request": request, "stock": {"LAB-A": a, "LAB-B": b},
                 "supplier": {"id": "LAB-F01", "available": supplier, "lead_time_hours": 24}}
        path.with_suffix(".json").write_text(json.dumps(world), encoding="utf-8")
        x = shop(name=str(path))
        x.ledger.reset()  # each experience starts with full stock
        sid = f"CA{n}"
        x.store.admit(sid)
        id = x.engine.open(sid)
        x.engine.amend(id, **request)
        x.engine.confirm(id)
        x.engine.read_systems(id)
        subject = "stock/LAB-B/SKU-CIM-01"
        r = x.engine.contribute(id, MANAGER, subject, b if says is None else says, "bag", True)
        if settles is not None:
            r = x.engine.resolve(id, subject, settles, MANAGER, "I counted 777 bags with Alice")
        x.engine.decide(id, MANAGER, sid, approved, r.plan_hash)
        return x, id

    return go


def learned(x, id):
    t = read_trace(x.store.engine, id, PACK)
    return t, extract(t, PACK, x.engine.tools)


def test_a_success_becomes_a_workflow_without_its_figures(lived):
    x, id = lived()
    t, w = learned(x, id)
    assert [(s.id, s.tool_key) for s in w.steps] == [
        ("read", "stock.read"), ("reserve_LAB-B", "stock.reserve"),
        ("order", "purchase.create_test_order"), ("verify", "action.verify"),
    ]
    assert w.limits.max_quantity == 200 and w.human_checks == [] and w.approver == MANAGER
    text = json.dumps(w.model_dump(exclude={"limits"}))
    assert not any(leak in text for leak in ("120", "80", "200", "24", "CIM", id))


EXPERIENCES = {  # situation -> changes learned, conditions beside the destination, human checks
    "canonical": ({}, ["reserve_LAB-B", "order"], ["$fact.stock.LAB-A le 0"], []),
    "no supplier needed": ({"need": 100}, ["reserve_LAB-B"], ["$fact.stock.LAB-A le 0"], []),
    "both sites": ({"a": 50, "need": 170}, ["reserve_LAB-A", "reserve_LAB-B"], [], []),
    "both sites and supplier": ({"a": 50, "need": 250}, ["reserve_LAB-A", "reserve_LAB-B", "order"], [], []),
    "on site is enough": ({"a": 300}, ["reserve_LAB-A"], ["$quantity le $fact.stock.LAB-A"], []),
    "supplier only": ({"b": 0, "need": 80}, ["order"], ["$fact.stock.LAB-A le 0", "$fact.stock.LAB-B le 0"], []),
    "other destination": ({"site": "LAB-B", "need": 100}, ["reserve_LAB-B"], ["$fact.stock.LAB-A le 0"], []),
    "system proved right": ({"says": 80, "settles": 120}, ["reserve_LAB-B", "order"], ["$fact.stock.LAB-A le 0"], []),
    "system proved wrong": ({"says": 90, "settles": 90, "need": 160}, ["reserve_LAB-B", "order"],
                            ["$fact.stock.LAB-A le 0"], ["$fact.stock.LAB-B"]),
}


@pytest.mark.parametrize("name", EXPERIENCES)
def test_each_experience_teaches_its_own_workflow_and_survives_simulation(lived, query, name):
    situation, changes, conditions, checks = EXPERIENCES[name]
    x, id = lived(**situation)
    assert x.engine.review(id).status == Status.COMPLETED
    t, w = learned(x, id)
    assert [s.id for s in w.steps[1:-1]] == changes
    assert [f"{c.left} {c.op} {c.right}" for c in w.conditions[1:]] == conditions
    assert w.conditions[0].right == situation.get("site", "LAB-A") and w.human_checks == checks

    tables = ("calls", "events", "missions", "claims", "approvals", "actions", "lab_documents")
    count = lambda: [query(f"SELECT count(*) FROM {table}") for table in tables]  # noqa: E731
    before, start = count(), time.monotonic()
    report = simulate(w, t, PACK, x.engine.tools)
    assert report.passed, [c for c in report.cases if not c.ok]
    assert len(report.cases) >= 10 and count() == before  # L09: nothing was written
    assert time.monotonic() - start < 10


def test_different_experiences_give_different_workflows(lived):
    hashes = {learned(*lived(**s))[1].hash for s, *_ in list(EXPERIENCES.values()) if s != {"says": 80, "settles": 120}}
    assert len(hashes) == len(EXPERIENCES) - 1


def test_no_word_of_the_people_is_kept(lived):
    t, w = learned(*lived(says=80, settles=120))
    kept = json.dumps(w.model_dump()) + str(t)
    assert "Alice" not in kept and "777" not in kept


# --- what teaches nothing -----------------------------------------------------------------------


@pytest.mark.parametrize("situation,why", [
    ({"need": 240}, "PARTIAL"), ({"approved": False}, "BLOCKED"),
])
def test_only_a_complete_success_teaches(lived, situation, why):
    x, id = lived(**situation)
    with pytest.raises(NotLearnable, match=why):
        read_trace(x.store.engine, id, PACK)
    with pytest.raises(NotLearnable, match="unknown"):
        read_trace(x.store.engine, "ghost", PACK)


@pytest.mark.parametrize("sql,why", [
    ("UPDATE actions SET status = 'DONE' WHERE step_id = 'order'", "no proof"),
    ("UPDATE actions SET verified_at = NULL", "no proof"),
    ("DELETE FROM actions WHERE step_id = 'order'", "match the plan"),
    ("DELETE FROM approvals", "nobody approved"),
])
def test_a_trace_with_a_hole_teaches_nothing(lived, sql, why):
    from sqlalchemy import text

    x, id = lived()
    with x.store.engine.begin() as c:
        c.execute(text(sql))
    with pytest.raises(NotLearnable, match=why):
        read_trace(x.store.engine, id, PACK)


def test_unexplained_figures_are_refused(lived):
    x, id = lived()
    t = read_trace(x.store.engine, id, PACK)
    step = t.steps[0] | {"input": t.steps[0]["input"] | {"quantity": 119}}
    with pytest.raises(NotLearnable, match="no rule explains"):
        extract(dataclasses.replace(t, steps=[step, *t.steps[1:]]), PACK, x.engine.tools)
    with pytest.raises(NotLearnable, match="add up"):
        extract(dataclasses.replace(t, steps=t.steps[:1]), PACK, x.engine.tools)
    with pytest.raises(InvalidWorkflow, match="approves"):
        extract(dataclasses.replace(t, approver="requester"), PACK, x.engine.tools)


# --- the simulation must be able to say no ------------------------------------------------------


def test_simulation_catches_a_workflow_that_does_not_fit_the_mission(lived):
    x, id = lived()
    t, w = learned(x, id)
    other = learned(*lived(need=100))[1]  # valid, but knows nothing about ordering
    failed = {c.name for c in simulate(other, t, PACK, x.engine.tools).cases if not c.ok}
    assert "same mission again" in failed and "another item and quantity" in failed
    raw = w.model_dump()
    raw["conditions"] = [c for c in raw["conditions"] if c["left"] != "$site"]
    looser = load(raw, PACK, x.engine.tools)
    assert simulate(looser, t, PACK, x.engine.tools).passed  # only its own claims are tried
