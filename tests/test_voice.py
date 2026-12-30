"""Simulated Conversation Relay messages. These do not prove a real phone call works."""

import asyncio
import time
import xml.etree.ElementTree as ET

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from twilio.request_validator import RequestValidator

import collectivemind.voice.session as session
from collectivemind.api.app import create_app
from collectivemind.config import Settings

BASE, TOKEN = "https://voice.test", "test-token"
WS = "wss://voice.test/voice/ws"


class FakeLLM:
    """Replies by calling `fn(history)`, an async generator; remembers each history it was given."""

    def __init__(self, fn):
        self.fn, self.seen = fn, []

    def stream_reply(self, history, desk):
        self.seen.append([(t.role, t.text) for t in history])
        return self.fn(history)


async def echo(history):
    yield "you said "
    yield history[-1].text


def sign(url, params=None):
    return {"x-twilio-signature": RequestValidator(TOKEN).compute_signature(url, params or {})}


class Line:
    sid = "CA1"

    def __init__(self, db_url, llm=None, **kw):
        cfg = {"public_base_url": BASE, "twilio_auth_token": TOKEN, "database_url": db_url, **kw}
        self.llm = llm if hasattr(llm, "stream_reply") else FakeLLM(llm or echo)
        self.http = TestClient(create_app(Settings(_env_file=None, **cfg), self.llm))

    def post(self, path, **form):
        form = {"CallSid": self.sid, **form}
        return self.http.post(path, data=form, headers=sign(BASE + path, form))

    def dial(self, **setup):
        assert "ConversationRelay" in self.post("/voice").text
        return self.connect(**setup)

    def connect(self, **setup):
        ws = self.http.websocket_connect("/voice/ws", headers=sign(WS))
        original = ws.__enter__

        class Opened:
            def __enter__(_):
                s = original()
                s.send_json({"type": "setup", "callSid": self.sid, **setup})
                return s

            def __exit__(_, *a):
                return ws.__exit__(*a)

        return Opened()


@pytest.fixture
def line(db_url):
    opened = []

    def make(llm=None, **kw):
        opened.append(Line(db_url, llm, **kw))
        opened[-1].http.__enter__()
        return opened[-1]

    yield make
    for x in opened:
        x.http.__exit__(None, None, None)


def say(ws, text):
    ws.send_json({"type": "prompt", "voicePrompt": text, "last": True})


def hear(ws):
    out = ""
    while True:
        msg = ws.receive_json()
        assert msg["type"] == "text", msg
        out += msg["token"]
        if msg["last"]:
            return out


def eventually(fn, expected):
    deadline = time.monotonic() + 3
    while (got := fn()) != expected and time.monotonic() < deadline:
        time.sleep(0.02)
    assert got == expected


# --- HTTP -------------------------------------------------------------------------------------


def test_health_leaks_no_secret(line):
    r = line().http.get("/health")
    assert r.json() | {"status": "ok", "database": True, "lab_mode": "dry_run"} == r.json()
    assert TOKEN not in r.text


def test_health_reports_a_dead_database():
    app = create_app(Settings(_env_file=None, database_url="sqlite:///Z:/missing/x.db"), FakeLLM(echo))
    assert TestClient(app).get("/health").json()["status"] == "degraded"


def test_voice_returns_relay_twiml_when_signed(line):
    root = ET.fromstring(line().post("/voice", From="+15550000000").text)
    relay = root.find("Connect/ConversationRelay")
    assert root.find("Connect").get("action") == f"{BASE}/voice/ended"
    assert relay.get("url") == WS and relay.get("applicationReconnect") == "true"
    assert "A.I." in relay.get("welcomeGreeting")


@pytest.mark.parametrize("path", ["/voice", "/voice/status", "/voice/ended"])
def test_webhooks_reject_bad_signatures(line, path):
    http, form = line().http, {"CallSid": "CA1", "CallStatus": "completed"}
    assert http.post(path, data=form).status_code == 403
    assert http.post(path, data=form | {"CallSid": "CA2"}, headers=sign(BASE + path, form)).status_code == 403


def test_voice_fails_closed_when_unconfigured(line):
    assert line(twilio_auth_token="").http.post("/voice").status_code == 503


def test_daily_limit_is_spoken_politely(line):
    r = line(max_calls_per_day=0).post("/voice")
    assert "daily limit" in r.text and "ConversationRelay" not in r.text


def test_status_callback_twice_is_one_event(line, query):
    x = line()
    x.post("/voice")
    for _ in range(2):
        assert x.post("/voice/status", CallStatus="completed", CallDuration="12").status_code == 204
    assert query("SELECT count(*) FROM events WHERE type='status'") == [(1,)]
    assert query("SELECT status, duration_seconds FROM calls") == [("completed", 12)]


def test_failed_session_apologises_and_normal_end_hangs_up(line):
    x = line()
    assert "technical problem" in x.post("/voice/ended", SessionId="VX1", SessionStatus="failed").text
    ok = x.post("/voice/ended", SessionId="VX2", SessionStatus="completed").text
    assert "<Hangup" in ok and "<Say" not in ok


# --- WebSocket --------------------------------------------------------------------------------


def test_ws_rejects_unsigned(line):
    with pytest.raises(WebSocketDisconnect), line().http.websocket_connect("/voice/ws"):
        pass


def test_ws_refuses_a_call_that_was_never_admitted(line):
    x = line()
    with x.connect() as ws:
        assert ws.receive_json() == {"type": "end"}


def test_conversation_keeps_context(line):
    x = line()
    with x.dial() as ws:
        say(ws, "200 bags")
        assert hear(ws) == "you said 200 bags"
        say(ws, "for LAB-A")
        hear(ws)
    assert x.llm.seen[-1] == [("user", "200 bags"), ("assistant", "you said 200 bags"), ("user", "for LAB-A")]


@pytest.mark.parametrize("via_interrupt", [True, False], ids=["interrupt", "new_prompt"])
def test_caller_can_change_their_mind_mid_reply(line, via_interrupt):
    cancelled = []

    async def slow_first(history):
        if history[-1].text == "200":
            try:
                yield "old "
                await asyncio.sleep(60)
                yield "stale "
            except asyncio.CancelledError:
                cancelled.append(True)
                raise
        else:
            yield "new"

    x = line(slow_first)
    with x.dial() as ws:
        say(ws, "200")
        assert ws.receive_json()["token"] == "old "
        if via_interrupt:
            ws.send_json({"type": "interrupt", "utteranceUntilInterrupt": "old", "durationUntilInterruptMs": 100})
        say(ws, "no, 160")
        assert hear(ws) == "new"
    assert cancelled == [True]
    assert ("assistant", "old") in x.llm.seen[-1] or not via_interrupt


def test_interrupted_sentence_is_remembered_as_heard(line):
    x = line()
    with x.dial() as ws:
        say(ws, "hello")
        hear(ws)
        ws.send_json({"type": "interrupt", "utteranceUntilInterrupt": "you", "durationUntilInterruptMs": 90})
        say(ws, "stop")
        hear(ws)
    assert x.llm.seen[-1] == [("user", "hello"), ("assistant", "you"), ("user", "stop")]


def test_interrupting_the_greeting_is_fine(line):
    with line().dial() as ws:
        ws.send_json({"type": "interrupt", "utteranceUntilInterrupt": "Hello", "durationUntilInterruptMs": 90})
        say(ws, "hi")
        assert hear(ws) == "you said hi"


def test_reply_failure_is_spoken_and_call_survives(line):
    async def flaky(history):
        if history[-1].text == "boom":
            raise ValueError("secret words")
        yield "fine"

    with line(flaky).dial() as ws:
        say(ws, "boom")
        assert "Sorry" in hear(ws)
        say(ws, "again")
        assert hear(ws) == "fine"


def test_resume_after_restart_answers_the_pending_question(line, query):
    async def hangs(history):
        await asyncio.sleep(60)
        yield "never"

    with line(hangs).dial() as ws:
        say(ws, "200 bags")
        eventually(lambda: query("SELECT text FROM turns"), [("200 bags",)])
    second_process = line()
    with second_process.connect(connectionType="reconnect", reconnectAttempt=1) as ws:
        assert hear(ws) == "you said 200 bags"


def test_resume_with_nothing_pending_hands_the_floor_back(line, query):
    x = line()
    with x.dial() as ws:
        say(ws, "hi")
        hear(ws)
        eventually(lambda: query("SELECT count(*) FROM turns"), [(2,)])
    with x.connect(connectionType="reconnect") as ws:
        assert "line dropped" in hear(ws)
        say(ws, "ok")
        hear(ws)
    assert len(x.llm.seen[-1]) == 3


def test_reconnecting_does_not_reset_the_time_limit(line, monkeypatch):
    monkeypatch.setattr(session, "speech_seconds", lambda t: 0)
    x = line(max_call_seconds=1)
    with x.dial():
        time.sleep(1.1)
    with x.connect(connectionType="reconnect") as ws:
        start = time.monotonic()
        while (msg := ws.receive_json())["type"] != "end":
            assert "time limit" in msg["token"] or "dropped" in msg["token"]
        assert time.monotonic() - start < 0.8


def test_silence_is_checked_then_ends_the_call(line, monkeypatch, query):
    monkeypatch.setattr(session, "speech_seconds", lambda t: 0)
    with line(silence_seconds=0.2).dial() as ws:
        assert "still there" in hear(ws)
        assert "Goodbye" in hear(ws)
        assert ws.receive_json() == {"type": "end"}
    assert query("SELECT count(*) FROM events WHERE type='silence_hangup'") == [(1,)]


def test_a_long_sentence_is_not_silence(line, monkeypatch):
    monkeypatch.setattr(session, "speech_seconds", lambda t: 0)
    with line(silence_seconds=0.6).dial() as ws:
        for _ in range(6):
            time.sleep(0.2)
            ws.send_json({"type": "prompt", "voicePrompt": "I need", "last": False})
        say(ws, "200 bags")
        assert hear(ws) == "you said 200 bags"


def test_storage_failure_does_not_cut_the_conversation(line, monkeypatch):
    from sqlalchemy.exc import OperationalError

    from collectivemind.storage.store import Store

    def down(*a, **k):
        raise OperationalError("x", {}, Exception())

    with line().dial() as ws:
        say(ws, "one")
        hear(ws)
        monkeypatch.setattr(Store, "save_turn", down)
        say(ws, "two")
        assert hear(ws) == "you said two"


def test_words_are_not_logged_and_are_erased_after_the_call(line, caplog, query):
    async def leaky(history):
        raise ValueError(history[-1].text)
        yield

    caplog.set_level("DEBUG", logger="collectivemind")
    x = line(leaky)
    with x.dial() as ws:
        say(ws, "my private words")
        hear(ws)
    x.post("/voice/status", CallStatus="completed", CallDuration="5")
    assert "reply_failed" in caplog.text and "private" not in caplog.text
    assert query("SELECT * FROM turns") == []
    assert "private" not in str(query("SELECT * FROM events"))
