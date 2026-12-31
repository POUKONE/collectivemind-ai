"""Approval and execution against the fictional ledger. No ERP, no phone, no model."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from test_missions import FIXTURES

from collectivemind.adapters.ledger import LabLedger
from collectivemind.api.app import create_app
from collectivemind.config import Settings, WriteForbidden
from collectivemind.missions.execution import ActingEngine, PlanChanged
from collectivemind.missions.model import MissionError, Status
from collectivemind.packs.stock import StockPack
from collectivemind.storage.models import now
from collectivemind.storage.store import Store
from collectivemind.tools.registry import build_registry

MANAGER = "stock manager"
PIN = "246813"
WRITE = {"lab_mode": "lab_write", "write_host_allowlist": "lab-ledger", "caller_check": "pin", "manager_pin": PIN}


class Shop:
    def __init__(self, db_url, ledger=LabLedger, name="stock_a1", **settings):
        self.fx = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
        self.store = Store(db_url, 500, 6000, 60)
        self.ledger = ledger(self.store.engine, FIXTURES / f"{name}.json")
        self.time = now()
        check = Settings(_env_file=None, **(settings or WRITE)).check_write
        self.engine = ActingEngine(
            self.store.engine, StockPack(), self.ledger, build_registry(self.ledger, check),
            clock=lambda: self.time, pause=0,
        )

    def planned(self, sid="CA1", **override):
        """A mission waiting for approval. Returns its id and the hash of the plan."""
        self.store.admit(sid)
        id = self.engine.open(sid)
        self.engine.amend(id, **{**self.fx["request"], **override})
        self.engine.confirm(id)
        self.engine.read_systems(id)
        subject = StockPack.stock("LAB-B", self.fx["request"]["sku"])
        said = self.ledger.available("reservation", "LAB-B", self.fx["request"]["sku"])
        r = self.engine.contribute(id, MANAGER, subject, said, "bag", True)
        assert r.status == Status.WAIT_APPROVAL
        return id, r.plan_hash

    def approve(self, id, hash, approved=True, role=MANAGER):
        return self.engine.decide(id, role, "CA1", approved, hash)


@pytest.fixture
def shop(db_url):
    made = []

    def make(*a, **k):
        made.append(Shop(db_url, *a, **k))
        return made[-1]

    yield make
    for x in made:
        x.store.engine.dispose()


@pytest.fixture
def documents(query):
    return lambda: sorted(query("SELECT kind, place, quantity FROM lab_documents"))


A1 = [("reservation", "LAB-B", 120), ("test_order", "LAB-F01", 80)]


@pytest.mark.parametrize("name", ["stock_a1", "stock_a2", "stock_a2_surplus", "stock_a2_shortfall"])
def test_an_approved_plan_is_done_and_read_back(shop, documents, query, name):  # L01
    x = shop(name=name)
    r = x.approve(*x.planned())
    want = x.fx["expected_state"]
    assert r.status == want["mission_status"] and set(r.actions.values()) == {"VERIFIED"}
    by_kind = {k: sum(q for kind, _, q in documents() if kind == k) for k in ("reservation", "test_order")}
    assert by_kind == {"reservation": want["reserved"], "test_order": want["ordered"]}
    assert query("SELECT count(*) FROM actions WHERE verified_at IS NULL OR external_ref IS NULL") == [(0,)]


def test_the_next_request_sees_what_is_left(shop):
    x = shop()
    x.approve(*x.planned())
    assert (x.ledger.available("reservation", "LAB-B", "SKU-CIM-01"), x.ledger.available("test_order", "LAB-F01", "SKU-CIM-01")) == (0, 0)


# --- no approval, no effect ---------------------------------------------------------------------


def test_a_refused_plan_changes_nothing(shop, documents):  # L05
    x = shop()
    id, hash = x.planned()
    r = x.approve(id, hash, approved=False)
    assert r.status == Status.BLOCKED and "refused" in r.questions[0] and documents() == []
    with pytest.raises(MissionError):
        x.approve(id, hash)
    assert documents() == []


@pytest.mark.parametrize("role", ["requester", "supplier"])
def test_only_the_approver_decides(shop, documents, role):
    x = shop()
    with pytest.raises(MissionError, match="only the stock manager"):
        x.approve(*x.planned(), role=role)
    assert documents() == []


def test_an_approval_only_covers_the_plan_that_was_heard(shop, documents):
    x = shop()
    id, hash = x.planned()
    x.engine.amend(id, quantity=100)
    x.engine.confirm(id)
    x.engine.read_systems(id)
    with pytest.raises(PlanChanged):
        x.approve(id, hash)
    assert documents() == []


def test_stock_taken_by_someone_else_requires_a_new_approval(shop, documents):
    x = shop()
    first, second = x.planned("CA1"), x.planned("CA2", quantity=30)
    x.approve(*second)
    with pytest.raises(PlanChanged):
        x.approve(*first)
    assert documents() == [("reservation", "LAB-B", 30)]


def test_an_expired_approval_starts_nothing(shop, documents, monkeypatch):  # L05, after a crash
    x = shop()
    id, hash = x.planned()
    monkeypatch.setattr(x.engine, "run", lambda _: None)  # killed right after the approval was saved
    x.approve(id, hash)
    monkeypatch.undo()
    x.time += timedelta(minutes=16)
    x.engine.resume_all()
    assert x.engine.review(id).status == Status.FAILED and documents() == []


def test_no_approval_when_the_systems_cannot_be_read(shop, documents, monkeypatch):
    x = shop()
    plan = x.planned()
    monkeypatch.setattr(x.ledger, "read", lambda _: 1 / 0)
    with pytest.raises(MissionError, match="cannot be read"):
        x.approve(*plan)
    assert documents() == []


@pytest.mark.parametrize("change", [{"tool_key": "shell.run"}, {"input": {"site": "LAB-B", "sku": "SKU-CIM-01", "quantity": -5}},
                                    {"input": {"site": "LAB-B", "sku": "SKU-CIM-01", "quantity": 5, "url": "http://evil"}}])
def test_unregistered_tools_and_bad_inputs_are_rejected(shop, documents, monkeypatch, change):  # L07
    x = shop()
    plan = x.engine.pack.plan
    monkeypatch.setattr(x.engine.pack, "plan", lambda *a: (p := plan(*a)) | {"steps": [p["steps"][0] | change, *p["steps"][1:]]})
    with pytest.raises(MissionError, match="unregistered|invalid"):
        x.approve(*x.planned())
    assert documents() == []


# --- outages: never twice, never claimed without proof ------------------------------------------


class Flaky(LabLedger):
    """Fails the first `times` writes, before or after the document is really recorded."""

    times, after = 1, True

    def write(self, *a):
        self.times -= 1
        if self.times < 0:
            return super().write(*a)
        if self.after:
            super().write(*a)
        raise TimeoutError


@pytest.mark.parametrize("after", [True, False])
@pytest.mark.parametrize("times", [1, 2])
def test_a_timeout_never_makes_a_duplicate(shop, documents, after, times):  # L06
    x = shop(type("F", (Flaky,), {"times": times, "after": after}))
    assert x.approve(*x.planned()).status == Status.COMPLETED
    assert documents() == A1


def test_when_nothing_answers_the_doubt_is_kept_and_the_rest_not_attempted(shop, documents):
    x = shop(type("F", (Flaky,), {"times": 99, "after": False}))
    r = x.approve(*x.planned())
    assert (r.status, r.actions) == (Status.PARTIAL, {"reserve_LAB-B": "UNKNOWN"}) and documents() == []
    said = x.engine.pack.say_result(r.request, r.plan, r.actions)
    assert "could not be confirmed" in said and "not attempted" in said and "200 bags still missing" in said
    assert "recorded" not in said


def test_a_system_that_lies_is_caught(shop):
    class Liar(LabLedger):
        def write(self, key, kind, place, sku, quantity):
            from collectivemind.tools.registry import Document

            return Document("RES-fake", kind, place, sku, quantity)

    x = shop(Liar)
    r = x.approve(*x.planned())
    assert r.status == Status.FAILED and set(r.actions.values()) == {"FAILED"}


def test_a_step_refused_by_the_system_stops_the_rest(shop, documents):
    class Emptied(LabLedger):
        def write(self, key, *a):
            super().write("someone-else", "reservation", "LAB-B", "SKU-CIM-01", 120)  # just before us
            return super().write(key, *a)

    x = shop(Emptied)
    r = x.approve(*x.planned())
    assert (r.status, r.actions) == (Status.FAILED, {"reserve_LAB-B": "FAILED"})
    assert documents() == [("reservation", "LAB-B", 120)]


class Killed(BaseException):
    pass


@pytest.mark.parametrize("nth", [1, 2])
@pytest.mark.parametrize("after", [True, False])
@pytest.mark.parametrize("late", [True, False])
def test_a_crash_is_resumed_without_repeating(shop, documents, nth, after, late):  # L12
    class Crash(LabLedger):
        calls = 0

        def write(self, *a):
            self.calls += 1
            if self.calls != nth:
                return super().write(*a)
            if after:
                super().write(*a)
            raise Killed

    x = shop(Crash)
    id, hash = x.planned()
    with pytest.raises(Killed):
        x.approve(id, hash)
    assert x.engine.review(id).status == Status.EXECUTING
    if late:
        x.time += timedelta(hours=1)
    done = documents()
    x.engine.resume_all()
    r = x.engine.review(id)
    if late:  # the approval expired: acknowledge what exists, start nothing new
        assert documents() == done and r.status != Status.EXECUTING
        assert (r.status == Status.COMPLETED) == (done == A1)
    else:
        assert documents() == A1 and r.status == Status.COMPLETED


def test_unreadable_proof_is_not_success_and_is_tried_again(shop, monkeypatch):
    x = shop()
    id, hash = x.planned()
    with monkeypatch.context() as m:
        m.setattr(x.ledger, "find", lambda _: 1 / 0)
        assert x.approve(id, hash).status == Status.VERIFYING
    assert x.engine.run(id).status == Status.COMPLETED


def test_simultaneous_runs_do_it_once(shop, documents, monkeypatch):
    x = shop()
    if x.store.engine.dialect.name == "sqlite":
        pytest.skip("needs real row locks")
    id, hash = x.planned()
    with monkeypatch.context() as m:
        m.setattr(x.engine, "run", lambda _: None)
        x.approve(id, hash)
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(lambda _: x.engine.run(id), range(6)))
    assert documents() == A1 and x.engine.review(id).status == Status.COMPLETED


def test_stock_is_never_promised_twice(shop, query):
    x = shop()
    if x.store.engine.dialect.name == "sqlite":
        pytest.skip("needs real row locks")

    def take(i):
        try:
            return bool(x.ledger.write(f"k{i}", "reservation", "LAB-B", "SKU-CIM-01", 50))
        except Exception:
            return False

    with ThreadPoolExecutor(6) as pool:
        assert sum(pool.map(take, range(6))) == 2
    assert query("SELECT sum(quantity) FROM lab_documents") == [(100,)]


# --- dry_run ------------------------------------------------------------------------------------


@pytest.mark.parametrize("settings", [{"lab_mode": "dry_run", "write_host_allowlist": "lab-ledger"}, {"lab_mode": "lab_write"}])
def test_the_write_guard_holds_even_with_an_approval(shop, documents, settings):
    x = shop(**settings)
    r = x.approve(*x.planned())
    assert r.status == Status.FAILED and documents() == []


def test_the_application_starts_in_dry_run_without_any_way_to_act(db_url):
    base = {"_env_file": None, "database_url": db_url, "stock_fixture": FIXTURES / "stock_a1.json"}
    create_app(Settings(**base))
    with pytest.raises(WriteForbidden):  # writing was asked for, but nothing is allowed
        create_app(Settings(**base, lab_mode="lab_write"))


def test_a_dry_run_reads_and_writes_nothing(shop, documents):
    x = shop()
    reserve = x.engine.tools["stock.reserve"]
    assert [reserve.dry_run({"site": "LAB-B", "sku": "SKU-CIM-01", "quantity": q}) for q in (120, 121)] == [True, False]
    assert documents() == []


def test_one_key_means_one_document(shop, documents):
    from collectivemind.tools.registry import ActionRefused

    x = shop()
    a = x.ledger.write("k", "reservation", "LAB-B", "SKU-CIM-01", 5)
    assert x.ledger.write("k", "reservation", "LAB-B", "SKU-CIM-01", 5) == a
    with pytest.raises(ActionRefused):
        x.ledger.write("k", "reservation", "LAB-B", "SKU-CIM-01", 6)
    assert documents() == [("reservation", "LAB-B", 5)]


# --- the fictional stock can be filled again ----------------------------------------------------


def test_reset_needs_permission_and_no_running_mission(shop, documents, db_url, capsys, monkeypatch):
    from collectivemind.adapters.ledger import main

    x = shop()
    def reset(**kw):
        return main(["--reset"], Settings(_env_file=None, database_url=db_url, stock_fixture=x.ledger.path, **kw))

    id, hash = x.planned()
    with monkeypatch.context() as m:
        m.setattr(x.engine, "_verify", lambda _: None)  # written, not read back yet
        x.approve(id, hash)
    assert reset() == 1 and reset(**WRITE) == 1 and documents() == A1
    x.engine.run(id)
    assert reset(**WRITE) == 0 and documents() == []
    assert x.ledger.available("reservation", "LAB-B", "SKU-CIM-01") == 120
    assert "2 fictional documents deleted" in capsys.readouterr().out


def test_the_stock_can_come_back_by_itself(shop, documents):
    from sqlalchemy import update

    from collectivemind.storage.models import LabDocument

    x = shop()
    x.ledger.refill = timedelta(minutes=30)
    x.approve(*x.planned())
    left = lambda: x.ledger.available("reservation", "LAB-B", "SKU-CIM-01")  # noqa: E731
    assert left() == 0
    with x.store.engine.begin() as c:
        c.execute(update(LabDocument).values(created_at=now() - timedelta(minutes=31)))
    assert left() == 120 and documents() == A1
