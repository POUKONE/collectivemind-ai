"""Drafting, publishing and revoking learned procedures. Fictional ledger, scripted model, no phone."""

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta

import pytest
from sqlalchemy import text
from test_actions import MANAGER, PIN, WRITE, shop  # noqa: F401  fixture
from test_desk import FULL, STOCK_B, acting_phone, exchange, tool_names, type_code  # noqa: F401  fixture
from test_learning import PACK, lived  # noqa: F401  fixture

from collectivemind.config import Settings
from collectivemind.missions.desk import REUSE_QUESTION, MissionDesk
from collectivemind.missions.model import MissionError
from collectivemind.storage.models import now
from collectivemind.workflows.library import Library, main

HEARD = (
    "The procedure, for any item, for Lab A and when Lab A is empty: reserve at Lab B, then order the rest from the "
    "supplier. Requesters could then approve it themselves, without you, up to 200 units, 5 times a day, for 30 days."
)


@pytest.fixture
def published(lived):  # noqa: F811
    """Live a mission, then publish what it taught."""

    def go(**situation):
        x, id = lived(**situation)
        lib = Library(x.store.engine, PACK, x.engine.tools)
        e = lib.draft(id, MANAGER, "CA1", True)
        return lib, lib.decide(id, MANAGER, "CA1", True, e.hash)

    return go


@pytest.fixture
def drafted(lived):  # noqa: F811
    x, id = lived()
    lib = Library(x.store.engine, PACK, x.engine.tools)
    return lib, id, lib.draft(id, MANAGER, "CA1", True)


# --- by voice -----------------------------------------------------------------------------------


@contextmanager
def finished_mission(line, claude):
    """Two calls up to the approval question. The manager is still on the line."""
    with line.dial() as ws:
        exchange(ws, claude, "200 bags to Lab A by tomorrow", ("update_request", FULL), "Right?")
        exchange(ws, claude, "Yes", ("confirm_request", {}), "I need the stock manager.")
        code = claude.last_result()["codes"]["stock manager"]
    line.sid = "CA2"
    with line.dial() as ws:
        exchange(ws, claude, "My code", ("join_mission", {"code": code}), "Type your code.")
        type_code(ws, claude, PIN, "May I record this?")
        exchange(ws, claude, "Yes", ("record_consent", {"agreed": True}), "How many?")
        exchange(ws, claude, "80", ("report_fact", {"subject": STOCK_B, "value": 80, "unit": "bags"}), "The system says 120.")
        settle = ("settle_conflict", {"subject": STOCK_B, "value": 120, "evidence": "found the second pallet"})
        exchange(ws, claude, "I recounted, 120", settle, "Do you approve?")
        assert not tool_names(claude) & {"reuse_experience", "publish_procedure"}
        yield ws


@pytest.mark.parametrize("yes", [True, False])
def test_the_manager_publishes_a_procedure_in_the_same_call(acting_phone, query, yes):  # noqa: F811
    line, claude = acting_phone
    with finished_mission(line, claude) as ws:
        # The model tries to go all the way in one breath: only the approval was given.
        exchange(ws, claude, "Yes", ("decide_plan", {"approved": True}), ("reuse_experience", {"agreed": True}), "Done. Reuse it?")
        first = json.loads(claude.requests[-2]["messages"][-1]["content"][0]["content"])
        assert "80 bags from the supplier is recorded" in first["result_to_say"] and first["open_questions"] == [REUSE_QUESTION]
        assert query("SELECT count(*) FROM workflow_versions") == [(0,)]

        exchange(ws, claude, "Sure", ("reuse_experience", {"agreed": True}), ("publish_procedure", {"approved": True}), HEARD)
        drafted = json.loads(claude.requests[-2]["messages"][-1]["content"][0]["content"])
        assert drafted["procedure_to_say"] == HEARD and "result_to_say" not in drafted
        assert query("SELECT status, version FROM workflow_versions") == [("CANDIDATE", None)]

        exchange(ws, claude, "Yes" if yes else "No", ("publish_procedure", {"approved": yes}), "Noted.")
        assert claude.last_result()["procedure_to_say"] == (
            "The procedure is published as version 1." if yes else "The procedure was not published."
        )
        exchange(ws, claude, "Thanks", "Goodbye.")
        assert not tool_names(claude) & {"reuse_experience", "publish_procedure"}
    assert query("SELECT status, version, decided_by, call_sid FROM workflow_versions") == [
        ("ACTIVE", 1, MANAGER, "CA2") if yes else ("REJECTED", None, MANAGER, "CA2")
    ]


def test_declining_keeps_nothing_and_is_not_asked_again(acting_phone, query):  # noqa: F811
    line, claude = acting_phone
    with finished_mission(line, claude) as ws:
        exchange(ws, claude, "Yes", ("decide_plan", {"approved": True}), "Reuse it?")
        exchange(ws, claude, "No thanks", ("reuse_experience", {"agreed": False}), "Fine.")
        exchange(ws, claude, "Bye", "Goodbye.")
        assert "open_questions" not in claude.state() or claude.state()["open_questions"] == []
    assert query("SELECT status, definition FROM workflow_versions") == [("DECLINED", None)]


@pytest.mark.parametrize("situation,sentence", [
    ({"need": 100}, "for Lab A and when Lab A is empty: reserve at Lab B. Requesters"),
    ({"a": 300}, "for Lab A and when Lab A has enough: reserve at Lab A. Requesters"),
    ({"a": 50, "need": 250}, "for Lab A: reserve at Lab A, then reserve at Lab B, then order the rest from the supplier."),
    ({"b": 0, "need": 80}, "when Lab A is empty and when Lab B is empty: order from the supplier."),
    ({"says": 90, "settles": 90, "need": 160}, "You would still confirm the stock at Lab B and approve each time, up to 160"),
])
def test_the_approver_hears_what_they_commit_to(lived, situation, sentence):  # noqa: F811
    x, id = lived(**situation)
    said = PACK.say_workflow(Library(x.store.engine, PACK, x.engine.tools).draft(id, MANAGER, "CA1", True).workflow)
    assert sentence in said and len(said.split()) <= 50


def test_others_and_unfinished_missions_are_not_offered_anything(lived):  # noqa: F811
    x, id = lived(need=240)  # partial
    x.engine.library = Library(x.store.engine, PACK, x.engine.tools)
    desk = MissionDesk(x.engine, "CA1")
    desk.turn = 5
    state, tools = desk._look()
    assert "procedure" not in state and not {"reuse_experience", "publish_procedure"} & set(tools)
    assert "cannot do that" in desk._call("reuse_experience", {"agreed": True}).text  # the requester


# --- guards of the library ----------------------------------------------------------------------


def test_only_the_approver_drafts_and_publishes(drafted, query):
    lib, id, e = drafted
    for role in ("requester", "supplier"):
        with pytest.raises(MissionError, match="only the stock manager"):
            lib.decide(id, role, "CA1", True, e.hash)
        with pytest.raises(MissionError, match="only the stock manager"):
            lib.draft(id, role, "CA1", True)
    assert lib.active() is None


def test_a_candidate_is_not_usable_and_a_decision_is_final(drafted):
    lib, id, e = drafted
    assert e.status == "CANDIDATE" and lib.active() is None
    with pytest.raises(MissionError, match="described"):
        lib.decide(id, MANAGER, "CA1", True, "another hash")
    lib.decide(id, MANAGER, "CA1", False, e.hash)
    with pytest.raises(MissionError, match="waiting"):
        lib.decide(id, MANAGER, "CA1", True, e.hash)
    assert lib.draft(id, MANAGER, "CA1", True).status == "REJECTED" and lib.active() is None


def tamper(lib, sql, **values):
    with lib.db.begin() as c:
        c.execute(text(sql), values)


def test_what_changed_after_being_described_cannot_be_published(drafted):
    lib, id, e = drafted
    d = e.workflow.model_dump()
    d["limits"]["max_quantity"] = 100_000
    tamper(lib, "UPDATE workflow_versions SET definition = :d", d=json.dumps(d))
    with pytest.raises(MissionError, match="described"):
        lib.decide(id, MANAGER, "CA1", True, e.hash)


def test_failed_tests_cannot_be_published(drafted):
    lib, id, e = drafted
    tamper(lib, "UPDATE workflow_versions SET tests = :t", t=json.dumps([{"name": "x", "ok": False}]))
    with pytest.raises(MissionError, match="tests"):
        lib.decide(id, MANAGER, "CA1", True, e.hash)


def test_a_failed_simulation_or_a_partial_mission_leaves_no_candidate(lived, monkeypatch):  # noqa: F811
    from collectivemind.workflows import library
    from collectivemind.workflows.simulate import Case, Report

    x, id = lived(need=240)
    lib = Library(x.store.engine, PACK, x.engine.tools)
    e = lib.draft(id, MANAGER, "CA1", True)
    assert (e.status, e.workflow) == ("FAILED", None)
    monkeypatch.setattr(library, "simulate", lambda *_: Report([Case("x", "a", "b", False)]))
    x, id = lived()
    assert lib.draft(id, MANAGER, "CA2", True).status == "FAILED"
    with pytest.raises(MissionError):
        lib.draft("ghost", MANAGER, "CA2", False)


# --- versions -----------------------------------------------------------------------------------


def test_versions_replace_each_other_and_can_come_back(published, query):
    lib, one = published()
    lib, two = published(need=100)
    assert (one.version, two.version) == (1, 2) and one.hash != two.hash
    assert lib.active().version == 2
    assert query("SELECT version, status FROM workflow_versions ORDER BY version") == [(1, "REPLACED"), (2, "ACTIVE")]
    lib.rollback(1)
    assert lib.active().hash == one.hash
    lib.revoke(1)
    assert lib.active() is None
    lib.rollback(2)
    lib.revoke(2)
    for version, why in ((1, "REVOKED"), (2, "REVOKED"), (9, "no version 9")):
        with pytest.raises(MissionError, match=why):
            lib.rollback(version)
    journal = [d if isinstance(d, dict) else json.loads(d) for (d,) in query("SELECT data FROM events WHERE type = 'workflow' ORDER BY id")]
    assert [(d["version"], d["status"]) for d in journal] == [
        (None, "CANDIDATE"), (1, "ACTIVE"), (None, "CANDIDATE"), (2, "ACTIVE"), (1, "ACTIVE"), (1, "REVOKED"), (2, "ACTIVE"), (2, "REVOKED")]


def test_the_same_experience_twice_is_not_published_twice(published, lived):  # noqa: F811
    lib, one = published()
    x, id = lived()
    assert lib.draft(id, MANAGER, "CA2", True).status == "KNOWN"
    lib.revoke(1)
    x, id = lived()
    e = lib.draft(id, MANAGER, "CA3", True)
    assert lib.decide(id, MANAGER, "CA3", True, e.hash).version == 2  # a new yes, a new version


def test_a_published_version_expires(published):
    lib, _ = published()
    lib.clock = lambda: now() + timedelta(days=29)
    assert lib.active()
    lib.clock = lambda: now() + timedelta(days=31)
    assert lib.active() is None
    tamper(lib, "UPDATE workflow_versions SET status = 'REPLACED'")
    with pytest.raises(MissionError, match="expired"):
        lib.rollback(1)


def test_a_modified_or_outdated_definition_is_never_used(published):
    lib, e = published()
    tools = lib.tools
    lib.tools = {k: v for k, v in tools.items() if k != "purchase.create_test_order"}  # the tool no longer exists
    assert lib.active() is None
    lib.tools = tools
    d = e.workflow.model_dump()
    d["limits"]["max_runs_per_day"] = 100
    tamper(lib, "UPDATE workflow_versions SET definition = :d", d=json.dumps(d))
    assert lib.active() is None


def test_simultaneous_decisions_leave_one_active_version(lived, query):  # noqa: F811
    x, a = lived()
    if x.store.engine.dialect.name == "sqlite":
        pytest.skip("needs real row locks")
    ids = [a, lived(need=100)[1], lived(a=300)[1]]
    lib = Library(x.store.engine, PACK, x.engine.tools)
    with ThreadPoolExecutor(6) as pool:
        drafts = list(pool.map(lambda i: lib.draft(i, MANAGER, "CA1", True), ids * 2))  # each one twice
        assert query("SELECT count(*) FROM workflow_versions") == [(3,)]
        list(pool.map(lambda p: lib.decide(p[0], MANAGER, "CA1", True, p[1].hash), zip(ids, drafts, strict=False)))
    assert query("SELECT count(*) FROM workflow_versions WHERE status = 'ACTIVE'") == [(1,)]
    assert sorted(v for v, *_ in lib.published()) == [1, 2, 3]


# --- command line -------------------------------------------------------------------------------


def test_the_operator_can_always_stop_a_procedure(published, db_url, capsys):
    published()
    lib, _ = published(need=100)
    dry, act = Settings(_env_file=None, database_url=db_url), Settings(_env_file=None, database_url=db_url, **WRITE)
    assert main(["--list"], dry) == 0 and "version 2: ACTIVE" in capsys.readouterr().out
    assert main(["--rollback", "1"], dry) == 1 and lib.active().version == 2  # restarting one needs write permission
    assert main(["--rollback", "1"], act) == 0 and lib.active().version == 1
    assert main(["--revoke", "1"], dry) == 0 and lib.active() is None
    assert main(["--revoke", "7"], act) == 1


def test_imagined_failures_stay_out_of_the_logs(lived, caplog):  # noqa: F811
    x, id = lived()
    caplog.set_level(logging.DEBUG)
    caplog.clear()
    Library(x.store.engine, PACK, x.engine.tools).draft(id, MANAGER, "CA1", True)
    assert "action_uncertain" not in caplog.text
