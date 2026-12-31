"""Mission engine on synthetic data. No phone, no model, no ERP."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from collectivemind.missions.engine import MissionEngine
from collectivemind.missions.model import TRANSITIONS, MissionError, Status
from collectivemind.packs.stock import FixtureStock, StockPack
from collectivemind.storage.store import Store

FIXTURES = Path(__file__).parent.parent / "lab/fixtures"
P = StockPack


class Lab:
    def __init__(self, db_url, name="stock_a1"):
        self.fx = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
        self.sku = self.fx["request"]["sku"]
        self.store = Store(db_url, 50, 600, 180)
        self.store.admit("CA1")
        self.source = FixtureStock(FIXTURES / f"{name}.json")
        self.m = MissionEngine(self.store.engine, StockPack(), self.source)
        self.id = self.m.open("CA1")

    def confirmed(self, **override):
        self.m.amend(self.id, **{**self.fx["request"], **override})
        return self.m.confirm(self.id)

    def manager(self, value, site="LAB-B", unit="bag", consent=True):
        return self.m.contribute(self.id, "stock manager", P.stock(site, self.sku), value, unit, consent)

    def ready(self):
        self.confirmed()
        self.m.read_systems(self.id)
        return self.manager(self.fx["stock"]["LAB-B"])


@pytest.fixture
def lab(db_url):
    made = []

    def make(name="stock_a1"):
        made.append(Lab(db_url, name))
        return made[-1]

    yield make
    for x in made:
        x.store.engine.dispose()


def quantities(plan):
    by_tool = {}
    for s in plan["steps"]:
        by_tool[s["tool_key"]] = by_tool.get(s["tool_key"], 0) + s["input"].get("quantity", 0)
    return by_tool.get("stock.reserve", 0), by_tool.get("purchase.create_test_order", 0), plan["shortfall"]


# --- request ------------------------------------------------------------------------------------


def test_asks_only_for_what_is_missing(lab):
    x = lab()
    r = x.m.amend(x.id, sku="sku-cim-01", quantity=200)  # sold by the bag only
    assert r.status == "CLARIFY"
    assert r.questions == ["Which site should receive it?", "In how many hours do you need it?"]
    with pytest.raises(MissionError, match="site, deadline_hours"):
        x.m.confirm(x.id)


@pytest.mark.parametrize(
    "bad", [{"quantity": 0}, {"quantity": -5}, {"quantity": "200"}, {"quantity": True}, {"unit": "pallet"}, {"site": "PARIS"}, {"color": "red"}]
)
def test_invalid_request_changes_nothing(lab, query, bad):
    x = lab()
    x.m.amend(x.id, sku=x.sku, quantity=200)
    with pytest.raises(MissionError):
        x.m.amend(x.id, **bad)
    contract = query("SELECT contract FROM missions")[0][0]
    assert (json.loads(contract) if isinstance(contract, str) else contract) == {"sku": x.sku, "quantity": 200, "unit": "bag"}


@pytest.mark.parametrize("spoken", ["Lab A", "lab-a", " LAB  A "])
def test_a_site_is_understood_as_spoken(lab, spoken):
    x = lab()
    assert x.m.amend(x.id, site=spoken).request["site"] == "LAB-A"


@pytest.mark.parametrize("facts,said", [
    ((30, 90, 80, 12), "The proposal is to reserve 30 bags at Lab A and reserve 90 bags at Lab B and order 80 bags from the supplier. "),
    ((200, 0, 0, 12), "The proposal is to reserve 200 bags at Lab A. "),
    ((0, 199, 80, 48), "The proposal is to reserve 199 bags at Lab B. 1 bag would still be missing, and the supplier cannot deliver in time. "),
    ((0, 0, 0, 12), "No stock can be proposed. 200 bags would still be missing. "),
])
def test_the_spoken_plan_leaves_nothing_out(facts, said):
    pack = StockPack()
    contract = {"sku": "SKU-CIM-01", "quantity": 200, "unit": "bag", "site": "LAB-A", "deadline_hours": 24}
    subjects = ("stock/LAB-A/SKU-CIM-01", "stock/LAB-B/SKU-CIM-01", "supplier/LAB-F01/SKU-CIM-01", "lead_time/LAB-F01/SKU-CIM-01")
    plan = pack.plan(contract, dict(zip(subjects, facts)))
    assert pack.say_plan(contract, plan) == said + "Nothing is approved, reserved or ordered yet."


# --- collective intelligence --------------------------------------------------------------------


@pytest.mark.parametrize("name", ["stock_a1", "stock_a2", "stock_a2_surplus", "stock_a2_shortfall"])
def test_plan_matches_the_ground_truth(lab, name):
    x = lab(name)
    r = x.ready()
    e = x.fx["expected_state"]
    assert r.status == "WAIT_APPROVAL"
    assert quantities(r.plan) == (e["reserved"], e["ordered"], e["shortfall"])
    assert all(s["input"].get("quantity", 1) > 0 for s in r.plan["steps"])


def test_systems_alone_are_not_enough(lab):
    x = lab()
    x.confirmed()
    r = x.m.read_systems(x.id)
    assert r.status == "COLLECTING" and r.plan is None
    assert r.questions == ["Can the stock manager confirm the stock of SKU-CIM-01 at LAB-B?"]


def test_contradiction_stops_the_plan_and_invents_nothing(lab):  # L03
    x = lab()
    x.confirmed()
    x.m.read_systems(x.id)
    r = x.manager(80)
    assert r.status == "COLLECTING" and r.plan is None
    assert "stock system says 120" in r.questions[0] and "stock manager says 80" in r.questions[0]
    subject = P.stock("LAB-B", x.sku)
    with pytest.raises(MissionError, match="not given by any source"):
        x.m.resolve(x.id, subject, 100, "stock manager", "average")
    with pytest.raises(MissionError, match="evidence"):
        x.m.resolve(x.id, subject, 80, "stock manager", " ")
    r = x.m.resolve(x.id, subject, 80, "stock manager", "counted on the shelf")
    assert r.status == "WAIT_APPROVAL"
    assert quantities(r.plan) == (80, 80, 40)


def test_a_source_correcting_itself_ends_the_contradiction(lab):
    x = lab()
    x.confirmed()
    x.m.read_systems(x.id)
    x.manager(80)
    r = x.manager(120)
    assert quantities(r.plan) == (120, 80, 0)


def test_new_information_reopens_a_settled_contradiction(lab):
    x = lab()
    x.confirmed()
    x.m.read_systems(x.id)
    x.manager(80)
    x.m.resolve(x.id, P.stock("LAB-B", x.sku), 80, "stock manager", "counted")
    assert x.m.read_systems(x.id).status == "WAIT_APPROVAL"  # same readings: nothing changes
    r = x.manager(70)
    assert r.status == "COLLECTING" and "says 70" in r.questions[0]


def test_consent_is_required(lab, query):
    x = lab()
    x.confirmed()
    with pytest.raises(MissionError, match="consent"):
        x.manager(120, consent=False)
    assert query("SELECT count(*) FROM claims") == [(0,)]


@pytest.mark.parametrize("value,unit", [(-1, "bag"), (1.5, "bag"), (True, "bag"), (3, "pallet")])
def test_unusable_contributions_are_refused(lab, value, unit):
    x = lab()
    x.confirmed()
    with pytest.raises(MissionError):
        x.manager(value, unit=unit)


# --- the unexpected -----------------------------------------------------------------------------


def test_stock_change_invalidates_the_plan(lab):  # L04
    x = lab()
    before = x.ready()
    x.source.read = lambda c: [
        type(k)(k.subject, 90 if k.subject == P.stock("LAB-B", x.sku) else k.value, k.unit, k.source)
        for k in FixtureStock(FIXTURES / "stock_a1.json").read(c)
    ]
    r = x.m.read_systems(x.id)
    assert before.plan and r.status == "COLLECTING" and r.plan is None
    assert quantities(x.manager(90).plan) == (90, 80, 30)


def test_late_supplier_is_not_ordered_from(lab):
    x = lab()
    x.confirmed(deadline_hours=12)
    x.m.read_systems(x.id)
    r = x.manager(120)
    assert quantities(r.plan) == (120, 0, 80) and r.plan["supplier_on_time"] is False


def test_source_failure_is_explained_not_guessed(lab):  # L04
    x = lab()
    x.confirmed()

    def down(_):
        raise TimeoutError

    x.source.read = down
    r = x.m.read_systems(x.id)
    assert r.status == "COLLECTING" and len(r.questions) == 4
    assert x.m.block(x.id, "The stock system is down.").status == "BLOCKED"
    del x.source.read
    x.m.read_systems(x.id)
    assert x.manager(120).status == "WAIT_APPROVAL"


def test_nothing_available_blocks_the_mission(lab):
    x = lab()
    x.source.read = lambda c: [
        type(k)(k.subject, 24 if k.unit == "hour" else 0, k.unit, k.source)
        for k in FixtureStock(FIXTURES / "stock_a1.json").read(c)
    ]
    x.confirmed()
    x.m.read_systems(x.id)
    assert x.manager(0).status == "BLOCKED"
    assert x.m.review(x.id).questions == ["No source can supply this request in time."]


def test_changing_the_request_requires_a_new_confirmation(lab):  # L02, business side
    x = lab()
    x.ready()
    r = x.m.amend(x.id, quantity=100)
    assert r.status == "CLARIFY" and r.plan is None
    assert quantities(x.m.confirm(x.id).plan) == (100, 0, 0)


def test_changing_the_item_forgets_facts_about_the_old_one(lab):
    x = lab()
    x.ready()
    x.m.amend(x.id, sku="SKU-CIM-02")
    r = x.m.confirm(x.id)
    assert r.status == "COLLECTING" and len(r.questions) == 4


# --- durability ---------------------------------------------------------------------------------


def test_mission_survives_a_restart_with_its_trace(lab, db_url, query):
    x = lab()
    x.ready()
    again = Store(db_url, 50, 600, 180)
    r = MissionEngine(again.engine, StockPack(), x.source).review(x.id)
    again.engine.dispose()
    assert quantities(r.plan) == (120, 80, 0)
    types = [t for (t,) in query("SELECT type FROM events WHERE mission_id IS NOT NULL ORDER BY id")]
    assert types.count("claim") == 5 and types[-2:] == ["plan_proposed", "mission_status"]


def test_final_states_are_final_and_every_state_is_known():
    assert set(TRANSITIONS) == set(Status)
    assert not TRANSITIONS[Status.COMPLETED] | TRANSITIONS[Status.PARTIAL] | TRANSITIONS[Status.FAILED]
    assert Status.CLARIFY not in TRANSITIONS[Status.EXECUTING]


def test_mission_cannot_be_changed_once_executing(lab):
    from sqlalchemy import text

    x = lab()
    x.ready()
    with x.store.engine.begin() as c:
        c.execute(text("UPDATE missions SET status = 'EXECUTING'"))
    for attempt in (lambda: x.m.amend(x.id, quantity=1), lambda: x.manager(1), lambda: x.m.block(x.id, "x")):
        with pytest.raises(MissionError, match="EXECUTING"):
            attempt()


def test_simultaneous_contributions_leave_one_consistent_state(lab, db_url):
    if not db_url.startswith("postgresql"):
        pytest.skip("needs PostgreSQL locking")
    x = lab()
    x.confirmed()
    x.m.read_systems(x.id)

    def tell(n):
        return x.m.contribute(x.id, f"witness {n}", P.stock("LAB-B", x.sku), 120 if n else 80, "bag", True)

    with ThreadPoolExecutor(6) as pool:
        list(pool.map(tell, range(6)))
    r = x.m.review(x.id)
    assert r.status == "COLLECTING" and "witness 0 says 80" in r.questions[0]
