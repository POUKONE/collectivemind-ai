"""A second mission served by what the first one taught. Fictional ledger, scripted callers, no phone."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import anthropic
import httpx2
import pytest
from sqlalchemy import text
from test_actions import MANAGER, WRITE, documents  # noqa: F401  fixture
from test_desk import ScriptedClaude, exchange, tool_names
from test_library import finished_mission
from test_voice import Line

from collectivemind.adapters.ledger import LabLedger
from collectivemind.api.app import build_missions
from collectivemind.config import Settings
from collectivemind.llm.claude import ClaudeLLM
from collectivemind.missions.engine import REQUESTER
from collectivemind.missions.execution import PlanChanged
from collectivemind.missions.model import MissionError, Status
from collectivemind.storage.models import now
from collectivemind.storage.store import Store
from collectivemind.workflows import measure as m
from collectivemind.workflows.measure import A1, A2, Phone, live, measure

DEMO = Path(__file__).parent.parent / "lab/fixtures/demo.json"
WHITE_B = "stock/LAB-B/SKU-CIM-02"
A2_DOCUMENTS = [("reservation", "LAB-B", 100), ("test_order", "LAB-F01", 60)]


class Lab:
    """A1 has been lived and its procedure published. The stock is full again."""

    def __init__(self, db_url, **first):
        settings = Settings(_env_file=None, database_url=db_url, stock_fixture=DEMO, **WRITE)
        self.store = Store(db_url, 500, 6000, 60)
        self.engine = build_missions(settings, self.store)
        self.engine.pause = 0
        self.library, self.ledger = self.engine.library, self.engine.source
        self.n = 0
        self.first = live(self.engine, self.store, "first", A1, publish=True, **first)
        self.ledger.reset()

    def ask(self, **change):
        """A new caller, up to the plan. Returns the phone, the mission and what the agent sees."""
        self.n += 1
        p = Phone(self.engine, self.store, f"B{self.n}")
        p.says("update_request", **A2 | change)
        state = p.says("confirm_request")
        return p, self.engine.link(p.sid).mission_id, state

    def manager(self, id, sid="M1"):
        p = Phone(self.engine, self.store, sid)
        p.says("join_mission", code=self.engine.codes(id)[MANAGER])
        p.types_code()
        p.says("record_consent", agreed=True)
        return p

    def version(self):
        return self.library.published()[0][1]


@pytest.fixture
def lab(db_url):
    made = []

    def make(**first):
        made.append(Lab(db_url, **first))
        return made[-1]

    yield make
    for x in made:
        x.store.engine.dispose()


@pytest.fixture
def runs(query):
    return lambda: query("SELECT mode, reason, started_at IS NOT NULL FROM workflow_runs ORDER BY created_at")


# --- one call -----------------------------------------------------------------------------------


def test_the_second_mission_takes_one_call(lab, documents, runs, query):  # noqa: F811  L10
    x = lab()
    p, id, state = x.ask()
    assert state["status"] == "WAIT_APPROVAL" and "codes" not in state and "approval_by" not in state
    assert state["plan_to_say"] == (
        "The plan is to reserve 100 bags at Lab B and order 60 bags from the supplier. Nothing is reserved yet. "
        "The stock manager authorised this procedure in advance, so you can approve it yourself."
    )
    assert documents() == [] and runs() == [("DELEGATED", None, False)]
    state = p.says("decide_plan", approved=True)
    assert state["status"] == "COMPLETED" and "60 bags from the supplier is recorded and checked" in state["result_to_say"]
    assert documents() == A2_DOCUMENTS and [bool(r[2]) for r in runs()] == [True]
    assert query("SELECT role FROM approvals ORDER BY id") == [(MANAGER,), (REQUESTER,)]


def test_the_plan_really_comes_from_the_procedure(lab, monkeypatch):
    x = lab()
    monkeypatch.setattr(x.engine.pack, "plan", lambda *_: pytest.fail("the built-in planner was used"))
    p, _, _ = x.ask()
    assert p.says("decide_plan", approved=True)["status"] == "COMPLETED"


def test_the_requester_can_refuse_and_ask_the_manager(lab, documents):  # noqa: F811
    x = lab()
    p, id, _ = x.ask()
    state = p.says("decide_plan", approved=False)
    assert state["status"] == "BLOCKED" and "requester refused" in state["open_questions"][0] and MANAGER in state["codes"]
    assert documents() == [] and x.version() == "ACTIVE"


def test_the_model_cannot_approve_in_the_same_breath(lab, documents):  # noqa: F811
    x = lab()
    p, _, _ = x.ask()
    r = p.desk._call("decide_plan", {"approved": True})  # nobody spoke since the plan was given
    assert not r.ok and "wait for the caller's reply" in r.text and documents() == []


def test_from_first_mission_to_reuse_on_the_phone(db_url, documents):  # noqa: F811
    claude = ScriptedClaude()
    http = anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(claude))
    line = Line(db_url, ClaudeLLM("test-key", "claude-haiku-5-5", http), stock_fixture=DEMO, **WRITE)
    with line.http:
        with finished_mission(line, claude) as ws:
            exchange(ws, claude, "Yes", ("decide_plan", {"approved": True}), "Reuse it?")
            exchange(ws, claude, "Sure", ("reuse_experience", {"agreed": True}), "Publish it?")
            exchange(ws, claude, "Yes", ("publish_procedure", {"approved": True}), "Published.")
        store = Store(db_url, 1, 1, 1)
        LabLedger(store.engine, DEMO).reset()
        line.sid = "CA3"
        with line.dial() as ws:
            exchange(ws, claude, "160 bags of white cement to Lab A by tomorrow", ("update_request", A2), "Right?")
            exchange(ws, claude, "Yes", ("confirm_request", {}), "Here is the plan. Do you approve?")
            exchange(ws, claude, "Yes", ("decide_plan", {"approved": True}), "Done.")
            assert claude.last_result()["status"] == "COMPLETED"
            exchange(ws, claude, "Bye", "Goodbye.")
            assert "decide_plan" not in tool_names(claude)
        with store.engine.connect() as c:
            id = c.execute(text("SELECT mission_id FROM participants WHERE call_sid = 'CA3'")).scalar()
        got = measure(store.engine, id)
        store.engine.dispose()
    assert (got.calls, got.turns, got.tools, got.refused, got.procedure) == (1, 3, 3, 0, "DELEGATED")
    assert documents() == A2_DOCUMENTS


# --- back to the normal path --------------------------------------------------------------------


@pytest.mark.parametrize("change,reason", [
    ({"quantity": 180}, "shortfall"),
    ({"quantity": 201}, "quantity_limit"),
    ({"deadline_hours": 12}, "shortfall"),
    ({"site": "LAB-B", "quantity": 90}, "not_covered"),
])
def test_outside_its_limits_the_manager_decides(lab, runs, documents, change, reason):  # noqa: F811
    x = lab()
    p, id, state = x.ask(**change)
    assert state["status"] == "COLLECTING" and MANAGER in state["codes"] and runs() == [("FALLBACK", reason, False)]
    assert not p.may("decide_plan")
    boss = x.manager(id)
    boss.says("report_fact", subject=WHITE_B, value=100, unit="bag")
    assert not p.may("decide_plan") and "cannot do that" in p.desk._call("decide_plan", {"approved": True}).text
    with pytest.raises(MissionError, match="only the stock manager"):
        x.engine.decide(id, REQUESTER, p.sid, True, x.engine.review(id).plan_hash)
    assert documents() == []
    assert boss.says("decide_plan", approved=True)["status"] in ("COMPLETED", "PARTIAL")
    assert x.version() == "ACTIVE"  # an announced shortage is not a failure of the procedure


def test_the_limit_itself_is_allowed(lab):
    x = lab()
    assert x.ask(sku="SKU-CIM-01", quantity=200)[2]["status"] == "WAIT_APPROVAL"


def test_runs_per_day_are_limited(lab, runs):
    x = lab()
    waiting = x.ask(quantity=1)
    for _ in range(5):
        p, _, _ = x.ask(quantity=1)
        assert p.says("decide_plan", approved=True)["status"] == "COMPLETED"
    p, id, _ = waiting  # planned before the limit was reached
    assert x.engine.review(id).status == Status.COLLECTING
    assert x.ask(quantity=1)[2]["status"] == "COLLECTING" and ("FALLBACK", "daily_limit", False) in runs()
    x.library.clock = lambda: now() + timedelta(days=1, minutes=1)
    assert x.ask(quantity=1)[2]["status"] == "WAIT_APPROVAL"


def test_a_figure_once_wrong_is_checked_every_time(lab, runs, documents):  # noqa: F811
    """The first mission showed the system wrong at Lab B: the procedure plans, a person still checks and approves."""
    x = lab(miscounts=None)
    d = x.library.active().workflow.model_dump()
    d["human_checks"] = ["$fact.stock.LAB-B"]
    w = m_load(d, x)
    with x.library.db.begin() as c:
        c.execute(text("UPDATE workflow_versions SET definition = :d, content_hash = :h"), {"d": json.dumps(d), "h": w.hash})
    p, id, state = x.ask()
    assert state["open_questions"] == ["Can the stock manager confirm the stock of SKU-CIM-02 at LAB-B?"]
    assert runs() == [("ASSISTED", None, False)] and not p.may("decide_plan")
    boss = x.manager(id)
    boss.says("report_fact", subject="stock/LAB-A/SKU-CIM-02", value=0, unit="bag")
    assert x.engine.review(id).status == Status.COLLECTING  # not the figure that must be checked
    boss.says("report_fact", subject=WHITE_B, value=90, unit="bag")
    assert x.version() == "ACTIVE"  # that this figure is wrong again is no surprise
    boss.says("report_fact", subject=WHITE_B, value=100, unit="bag")
    with pytest.raises(MissionError, match="only the stock manager"):
        x.engine.decide(id, REQUESTER, p.sid, True, x.engine.review(id).plan_hash)
    state = boss.says("decide_plan", approved=True)
    assert state["status"] == "COMPLETED" and state["open_questions"] == []
    assert not boss.may("reuse_experience")  # nothing new to learn from it
    assert documents() == A2_DOCUMENTS


def m_load(d, x):
    from collectivemind.workflows.dsl import load

    return load(d, x.engine.pack, x.engine.tools)


# --- stop ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("stop", ["revoke", "expire", "tamper"])
def test_a_plan_does_not_outlive_its_procedure(lab, documents, stop):  # noqa: F811
    x = lab()
    p, id, _ = x.ask()
    heard = x.engine.review(id).plan_hash
    if stop == "revoke":
        x.library.revoke(1)
    elif stop == "expire":
        x.library.clock = lambda: now() + timedelta(days=31)
    else:
        with x.library.db.begin() as c:
            c.execute(text("UPDATE workflow_versions SET content_hash = 'other'"))
    with pytest.raises(PlanChanged):
        x.engine.decide(id, REQUESTER, p.sid, True, heard)
    p.desk.turn += 1
    r = p.desk._call("decide_plan", {"approved": True})
    assert not r.ok and documents() == []
    state = json.loads(p.desk._look()[0])
    assert state["status"] == "COLLECTING" and MANAGER in state["codes"]


def test_revoked_between_the_last_check_and_the_decision(lab, documents, monkeypatch):  # noqa: F811
    x = lab()
    p, id, _ = x.ask()
    still_true = x.engine._still_true

    def then_revoked(*a):
        still_true(*a)
        x.library.revoke(1)

    monkeypatch.setattr(x.engine, "_still_true", then_revoked)
    with pytest.raises(PlanChanged, match="procedure"):
        x.engine.decide(id, REQUESTER, p.sid, True, x.engine.review(id).plan_hash)
    assert documents() == []


def test_revoked_in_the_middle_stops_the_next_change(lab, documents, monkeypatch):  # noqa: F811
    x = lab()
    p, _, _ = x.ask()
    write = x.ledger.write

    def then_revoked(*a):
        doc = write(*a)
        x.library.revoke(1)
        return doc

    monkeypatch.setattr(x.ledger, "write", then_revoked)
    state = p.says("decide_plan", approved=True)
    assert state["status"] == "PARTIAL" and "60 bags from the supplier was not attempted" in state["result_to_say"]
    assert documents() == A2_DOCUMENTS[:1] and x.version() == "REVOKED"


def test_changed_stock_changes_the_plan(lab, documents):  # noqa: F811
    x = lab()
    p, id, _ = x.ask()
    x.ledger.write("someone else", "reservation", "LAB-B", "SKU-CIM-02", 30)
    p.desk.turn += 1
    r = p.desk._call("decide_plan", {"approved": True})
    assert not r.ok and "Nothing was reserved or ordered" in r.text and len(documents()) == 1


# --- doubt suspends -----------------------------------------------------------------------------


def test_a_failure_suspends_the_procedure(lab, documents, monkeypatch):  # noqa: F811
    x = lab()
    p, _, _ = x.ask()
    write = x.ledger.write

    def down(key, kind, *a):
        if kind == "test_order":
            raise TimeoutError
        return write(key, kind, *a)

    monkeypatch.setattr(x.ledger, "write", down)
    assert p.says("decide_plan", approved=True)["status"] == "PARTIAL"
    assert x.version() == "SUSPENDED" and x.library.active() is None
    monkeypatch.undo()
    assert x.ask(quantity=20)[2]["status"] == "COLLECTING"
    x.library.rollback(1)  # an operator looked into it
    assert x.version() == "ACTIVE"


def test_a_lost_answer_writes_nothing_twice(lab, documents, monkeypatch):  # noqa: F811
    x = lab()
    p, _, _ = x.ask()
    write, lost = x.ledger.write, []

    def answer_lost(key, kind, *a):
        doc = write(key, kind, *a)
        if kind not in lost:
            lost.append(kind)
            raise TimeoutError
        return doc

    monkeypatch.setattr(x.ledger, "write", answer_lost)
    assert p.says("decide_plan", approved=True)["status"] == "COMPLETED"
    assert documents() == A2_DOCUMENTS and x.version() == "ACTIVE"


def test_a_contradiction_suspends_the_procedure(lab):
    x = lab()
    p, id, _ = x.ask()
    # The manager still has the right to step in while the plan waits.
    boss = x.manager(id)
    state = boss.says("report_fact", subject=WHITE_B, value=40, unit="bag")
    assert state["status"] == "COLLECTING" and x.version() == "SUSPENDED" and not p.may("decide_plan")
    x.library.revoke(1)
    with pytest.raises(MissionError, match="REVOKED"):
        x.library.rollback(1)


@pytest.mark.parametrize("right,version", [(100, "ACTIVE"), (40, "SUSPENDED")])
def test_a_system_figure_proved_wrong_elsewhere_suspends_it_too(lab, right, version):
    x = lab()
    _, id, _ = x.ask(quantity=201)  # above the limit: not served by the procedure
    boss = x.manager(id)
    boss.says("report_fact", subject=WHITE_B, value=40, unit="bag")
    assert x.version() == "ACTIVE"  # so far, the person may be the one who is wrong
    boss.says("settle_conflict", subject=WHITE_B, value=right, evidence="counted again")
    assert x.version() == version


# --- many at once -------------------------------------------------------------------------------


def test_simultaneous_reuse_respects_the_daily_limit(lab, documents):  # noqa: F811
    x = lab()
    if x.store.engine.dialect.name == "sqlite":
        pytest.skip("needs real row locks")
    asked = [x.ask(quantity=1) for _ in range(8)]
    hashes = [x.engine.review(id).plan_hash for _, id, _ in asked]

    def approve(i):
        try:
            return x.engine.decide(asked[i][1], REQUESTER, asked[i][0].sid, True, hashes[i]).status
        except PlanChanged:
            return "CHANGED"

    with ThreadPoolExecutor(8) as pool:
        got = sorted(pool.map(approve, range(8)))
    assert got == ["CHANGED"] * 3 + ["COMPLETED"] * 5 and len(documents()) == 5


# --- measures -----------------------------------------------------------------------------------


def test_the_comparison_counts_exchanges(capsys, monkeypatch):
    monkeypatch.setattr(m, "SECOND", {k: m.SECOND[k] for k in ("another item (A2)", "above the limit")})
    m.table(DEMO)
    out = capsys.readouterr().out
    assert out.startswith("SIMULATED") and "NO " not in out
    lines = [" ".join(x.split()) for x in out.splitlines()]
    assert "another item (A2) 2 -> 1 7 -> 3 6 -> 3 yes DELEGATED, COMPLETED" in lines
    assert "above the limit 2 -> 2 7 -> 7 6 -> 6 yes FALLBACK quantity_limit, PARTIAL" in lines


def test_counters_hold_no_words_and_stop_at_the_result(lab, query, db_url):
    x = lab()
    first = measure(x.store.engine, x.first)
    assert (first.calls, first.turns, first.tools) == (2, 7, 6)  # publishing came after
    p, id, _ = x.ask()
    assert not p.desk._call("decide_plan", {"approved": True}).ok
    p.says("decide_plan", approved=True)
    got = measure(x.store.engine, id)
    assert (got.turns, got.tools, got.refused) == (3, 4, 1)
    assert "simulated" not in str(query("SELECT data FROM events"))
    settings = Settings(_env_file=None, database_url=db_url)
    assert m.main(["--mission", id], settings) == 0 and m.main(["--mission", "ghost"], settings) == 1


def test_demo_stock_has_the_figures_of_both_missions():
    demo = json.loads(DEMO.read_text(encoding="utf-8"))
    for name in ("a1", "a2"):
        fx = json.loads((DEMO.parent / f"stock_{name}.json").read_text(encoding="utf-8"))
        item = demo["items"][fx["request"]["sku"]]
        assert (item["stock"], item["supplier"], item["unit"]) == (fx["stock"], fx["supplier"], fx["request"]["unit"])
