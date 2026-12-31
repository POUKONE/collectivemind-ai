"""Registered phones and the code typed by the approver. Fictional numbers, simulated calls."""

import logging

import anthropic
import httpx2
import pytest
from sqlalchemy.orm import Session
from test_actions import MANAGER, PIN, WRITE, documents  # noqa: F401  fixture
from test_desk import FULL, STOCK_B, ScriptedClaude, exchange, tool_names, type_code
from test_reuse import DEMO
from test_voice import Line, hear

from collectivemind.adapters.ledger import LabLedger
from collectivemind.api.app import create_app
from collectivemind.config import Settings
from collectivemind.llm.claude import ClaudeLLM
from collectivemind.missions import identity
from collectivemind.missions.identity import fingerprint
from collectivemind.storage.models import KnownCaller
from collectivemind.storage.store import Store
from collectivemind.workflows.measure import A2

KEY = "k" * 32
BOSS, WORKER, STRANGER = "+15550100001", "+15550100002", "+15550100003"
BOTH = WRITE | {"caller_check": "number_and_pin", "caller_hash_key": KEY}


@pytest.fixture
def phone(db_url):
    """Dial from a number. The boss and the worker are registered."""
    store = Store(db_url, 1, 1, 1)
    with Session(store.engine) as s, s.begin():
        s.add(KnownCaller(fingerprint=fingerprint(KEY, BOSS), role=MANAGER))
        s.add(KnownCaller(fingerprint=fingerprint(KEY, WORKER), role="requester"))
    claude = ScriptedClaude()
    http = anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(claude))
    line = Line(db_url, ClaudeLLM("test-key", "claude-haiku-5-5", http), stock_fixture=DEMO, **BOTH)
    n = 0

    def dial(number, **form):
        nonlocal n
        n += 1
        line.sid = f"CA{n}"
        assert "ConversationRelay" in line.post("/voice", From=number, **form).text
        return line.connect()

    dial.reset = lambda: LabLedger(store.engine, DEMO).reset()
    with line.http:
        yield dial, claude
    store.engine.dispose()


def ask(dial, claude, number=WORKER, request=FULL, **form):
    """A confirmed request. Returns the state the agent was given."""
    with dial(number, **form) as ws:
        exchange(ws, claude, "I need bags", ("update_request", request), "Right?")
        exchange(ws, claude, "Yes", ("confirm_request", {}), "Noted.")
        return claude.last_result()


def join(ws, claude, state):
    exchange(ws, claude, "My code", ("join_mission", {"code": state["codes"][MANAGER]}), "Please go on.")
    return claude.last_result()


def publish(dial, claude):
    state = ask(dial, claude)
    with dial(BOSS) as ws:
        join(ws, claude, state)
        type_code(ws, claude, PIN, "May I record this?")
        exchange(ws, claude, "Yes", ("record_consent", {"agreed": True}), "How many?")
        exchange(ws, claude, "120", ("report_fact", {"subject": STOCK_B, "value": 120, "unit": "bags"}), "Approve?")
        exchange(ws, claude, "Yes", ("decide_plan", {"approved": True}), "Reuse?")
        exchange(ws, claude, "Yes", ("reuse_experience", {"agreed": True}), "Publish?")
        exchange(ws, claude, "Yes", ("publish_procedure", {"approved": True}), "Published.")
    dial.reset()


# --- the approver -------------------------------------------------------------------------------


def test_nothing_is_told_or_possible_before_the_code(phone):
    dial, claude = phone
    state = ask(dial, claude)
    with dial(BOSS) as ws:
        first = join(ws, claude, state)
        assert first == {"caller_role": MANAGER, "identified": False, "open_questions": [identity.TYPE_IT]}
        exchange(ws, claude, "I am the boss", ("record_consent", {"agreed": True}), "Type it.")
        assert not tool_names(claude) & {"record_consent", "report_fact", "decide_plan"}
        # Typing is not a yes: the model cannot use it to record a consent nobody gave.
        type_code(ws, claude, PIN, ("record_consent", {"agreed": True}), "May I record this?")
        assert "has not answered yet" in str(claude.requests[-1]["messages"][-1])
        exchange(ws, claude, "Yes", ("record_consent", {"agreed": True}), "How many?")
        assert claude.last_result()["consent"] is True


def test_three_wrong_codes_close_the_door(phone, query, db_url):
    dial, claude = phone
    state = ask(dial, claude)
    with dial(BOSS) as ws:
        join(ws, claude, state)
        type_code(ws, claude, "111222", "Wrong.")
        assert "The code was wrong" in str(claude.requests[-1]["system"])
        type_code(ws, claude, "99#", "Wrong.")  # a short code ends with the pound key
        type_code(ws, claude, "333444", "Hang up.")
        assert "must hang up" in str(claude.requests[-1]["system"])
        for digit in PIN:  # the right one comes too late, and is not even listened to
            ws.send_json({"type": "dtmf", "digit": digit})
        exchange(ws, claude, "Hello?", "Hang up.")
        assert tool_names(claude) == set()
    store = Store(db_url, 1, 1, 1)  # nor accepted by the layer below
    identity.Identity(store.engine, MANAGER, PIN, KEY).type_code("CA2", PIN, 9)
    store.engine.dispose()
    assert query("SELECT count(*) FROM events WHERE type = 'code_refused'") == [(3,)]
    assert query("SELECT count(*) FROM participants WHERE verified") == [(0,)]


def test_a_mistyped_code_can_be_cleared(phone, query):
    dial, claude = phone
    state = ask(dial, claude)
    with dial(BOSS) as ws:
        join(ws, claude, state)
        type_code(ws, claude, "99*" + PIN, "May I record this?")
    assert query("SELECT count(*) FROM participants WHERE verified") == [(1,)]


def test_the_code_alone_is_not_enough(phone):
    """Someone knows the invitation code and the secret code, but calls from another phone."""
    dial, claude = phone
    state = ask(dial, claude)
    with dial(STRANGER) as ws:
        assert "not registered" in join(ws, claude, state)["open_questions"][0]
        for digit in PIN:
            ws.send_json({"type": "dtmf", "digit": digit})
        exchange(ws, claude, "I typed it", ("record_consent", {"agreed": True}), "Sorry.")
        assert "cannot do that" in str(claude.requests[-1]["messages"][-1])


@pytest.mark.parametrize("attestation,ok", [
    ("TN-Validation-Passed-A", True), ("", True), ("TN-Validation-Failed-C", False), ("No-TN-Validation", False),
])
def test_a_disputed_number_is_an_unknown_number(phone, query, attestation, ok):
    dial, _ = phone
    with dial(BOSS, StirVerstat=attestation):
        pass
    assert (MANAGER in str(query("SELECT known_as FROM calls"))) is ok


def test_the_secret_and_the_numbers_leave_no_trace(phone, query, caplog):
    caplog.set_level(logging.DEBUG)
    dial, claude = phone
    state = ask(dial, claude)
    with dial(BOSS) as ws:
        join(ws, claude, state)
        exchange(ws, claude, f"It is {PIN}", "Please type it instead.")  # said out loud
        type_code(ws, claude, PIN, "May I record this?")
        everything = str([query(f"SELECT * FROM {t}") for t in ("events", "turns", "calls", "participants", "known_callers")])
    for secret in (PIN, BOSS, WORKER, BOSS[1:], KEY):
        assert secret not in everything and secret not in str(claude.requests) and secret not in caplog.text


def test_a_dropped_line_keeps_the_proof_or_the_question(phone, db_url):
    dial, claude = phone
    state = ask(dial, claude)
    with dial(BOSS) as ws:
        join(ws, claude, state)
    line = next(c.cell_contents for c in dial.__closure__ if isinstance(c.cell_contents, Line))
    with line.connect(connectionType="reconnect") as ws:
        hear(ws)
        type_code(ws, claude, PIN, "May I record this?")  # still expected
    with line.connect(connectionType="reconnect") as ws:
        hear(ws)
        exchange(ws, claude, "Yes", ("record_consent", {"agreed": True}), "How many?")  # not asked again


# --- the requester ------------------------------------------------------------------------------


def test_a_registered_requester_is_served_in_one_call(phone, documents):  # noqa: F811
    dial, claude = phone
    publish(dial, claude)
    with dial(WORKER) as ws:
        exchange(ws, claude, "160 white", ("update_request", A2), "Right?")
        exchange(ws, claude, "Yes", ("confirm_request", {}), "Approve?")
        exchange(ws, claude, "Yes", ("decide_plan", {"approved": True}), "Done.")
        assert claude.last_result()["status"] == "COMPLETED"


def test_an_unknown_requester_needs_the_manager(phone, query, documents):  # noqa: F811
    dial, claude = phone
    publish(dial, claude)
    state = ask(dial, claude, STRANGER, A2)
    assert state["status"] == "COLLECTING" and MANAGER in state["codes"] and documents() == []
    assert ask(dial, claude, WORKER, A2, StirVerstat="TN-Validation-Failed")["status"] == "COLLECTING"
    assert query("SELECT mode, reason, started_at FROM workflow_runs") == [("FALLBACK", "unknown_caller", None)] * 2


def test_a_plan_cannot_be_approved_from_another_phone(phone, query, documents):  # noqa: F811
    dial, claude = phone
    publish(dial, claude)
    assert ask(dial, claude, WORKER, A2)["status"] == "WAIT_APPROVAL"
    ((code,),) = query(
        "SELECT code FROM invites JOIN missions ON missions.id = mission_id WHERE role = 'requester' AND status = 'WAIT_APPROVAL'")
    with dial(STRANGER) as ws:
        exchange(ws, claude, "I am back", ("join_mission", {"code": code}), "Here is the plan.")
        state = claude.last_result()
        assert state["approval_by"] == MANAGER and MANAGER in state["codes"]
        exchange(ws, claude, "Yes", ("decide_plan", {"approved": True}), "Sorry.")
        assert "cannot do that" in str(claude.requests[-1]["messages"][-1])
    assert documents() == []


def test_the_engine_refuses_an_unidentified_decision_by_itself(phone, db_url, query):
    """Even if the conversation layer let one through."""
    from collectivemind.api.app import build_missions
    from collectivemind.missions.model import MissionError

    dial, claude = phone
    publish(dial, claude)
    assert ask(dial, claude, WORKER, A2)["status"] == "WAIT_APPROVAL"
    ((id,),) = query("SELECT id FROM missions WHERE status = 'WAIT_APPROVAL'")
    with dial(STRANGER):
        pass
    ((sid,),) = query("SELECT call_sid FROM calls WHERE call_sid NOT IN (SELECT call_sid FROM participants)")
    store = Store(db_url, 1, 1, 1)
    engine = build_missions(Settings(_env_file=None, database_url=db_url, stock_fixture=DEMO, **BOTH), store)
    for role in ("requester", MANAGER):
        with pytest.raises(MissionError, match="not identified"):
            engine.decide(id, role, sid, True, engine.review(id).plan_hash)
    store.engine.dispose()


# --- settings and command line ------------------------------------------------------------------


@pytest.mark.parametrize("wrong", [
    {"manager_pin": ""}, {"manager_pin": "12345"}, {"manager_pin": "111111"}, {"manager_pin": "12a456"},
    {"caller_hash_key": "short"},
])
def test_it_does_not_start_with_weak_secrets(db_url, wrong):
    with pytest.raises(ValueError, match="MANAGER_PIN|CALLER_HASH_KEY") as e:
        create_app(Settings(_env_file=None, database_url=db_url, **BOTH | wrong))
    assert not any(v and v in str(e.value) for v in wrong.values())


def test_keys_pressed_while_the_agent_speaks_are_received(phone):
    dial, _ = phone
    line = next(c.cell_contents for c in dial.__closure__ if isinstance(c.cell_contents, Line))
    twiml = line.post("/voice", From=BOSS).text
    assert 'dtmfDetection="true"' in twiml and 'reportInputDuringAgentSpeech="dtmf"' in twiml


def test_phones_are_registered_without_showing_the_number(db_url, monkeypatch, capsys, query):
    settings = Settings(_env_file=None, database_url=db_url, caller_hash_key=KEY)
    typed = {"number": "+1 555-010-0009", "agrees": "no"}
    monkeypatch.setattr(identity.getpass, "getpass", lambda _: typed["number"])
    monkeypatch.setattr("builtins.input", lambda _: typed["agrees"])
    assert identity.main(["--add", MANAGER], settings) == 1 and query("SELECT * FROM known_callers") == []
    typed["agrees"] = "yes"
    assert identity.main(["--add", MANAGER], settings) == 0
    assert query("SELECT fingerprint, role FROM known_callers") == [(fingerprint(KEY, "+15550100009"), MANAGER)]
    typed["number"] = "0550100009"
    assert identity.main(["--add", MANAGER], settings) == 1
    capsys.readouterr()
    assert identity.main(["--list"], settings) == 0
    shown = capsys.readouterr().out
    assert MANAGER in shown and "0100009" not in shown
    assert identity.main(["--remove", "1"], settings) == 1
    assert identity.main(["--remove", shown.split()[0]], settings) == 0 and query("SELECT * FROM known_callers") == []
