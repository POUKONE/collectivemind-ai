"""Claude adapter against a fake HTTP transport. No network, no account, no cost."""

import asyncio
import json

import anthropic
import httpx2
import pytest

from collectivemind.config import Settings
from collectivemind.llm.base import Tool, ToolResult, Turn
from collectivemind.llm.claude import FALLBACK, HOLDS, ClaudeLLM
from collectivemind.llm.factory import build_llm


class FakeDesk:
    def __init__(self, ok=True):
        self.ok, self.calls = ok, []

    async def look(self):
        return '{"status": "CLARIFY"}', [Tool("save", "Save it.", {"type": "object", "properties": {}})]

    async def call(self, name, args):
        self.calls.append((name, args))
        return ToolResult("saved" if self.ok else "refused", self.ok)


def sse(texts, stop="end_turn", tools=()):
    blocks = [("text", t) for t in ["".join(texts)] if t] and [({"type": "text", "text": ""},
              [{"type": "text_delta", "text": t} for t in texts])]
    blocks += [({"type": "tool_use", "id": f"tu_{i}", "name": n, "input": {}},
                [{"type": "input_json_delta", "partial_json": json.dumps(a)}]) for i, (n, a) in enumerate(tools)]
    if tools and stop == "end_turn":
        stop = "tool_use"
    events = [
        {"type": "message_start", "message": {"id": "m", "type": "message", "role": "assistant", "model": "x",
         "content": [], "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}},
        *(e for i, (block, deltas) in enumerate(blocks) for e in (
            {"type": "content_block_start", "index": i, "content_block": block},
            *({"type": "content_block_delta", "index": i, "delta": d} for d in deltas),
            {"type": "content_block_stop", "index": i},
        )),
        {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": 2}},
        {"type": "message_stop"},
    ]
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)


def ask(handler, history, desk=None, **kw):
    async def go():
        http = anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(handler))
        llm = ClaudeLLM("test-key", "claude-haiku-5-5", http, **kw)
        return [t async for t in llm.stream_reply(history, desk or FakeDesk())]

    return asyncio.run(go())


def reply_with(*args, seen=None):
    def handler(request):
        if seen is not None:
            seen.update(json.loads(request.content))
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=sse(*args))

    return handler


def test_streams_tokens_and_sends_history_without_empty_turns():
    seen = {}
    out = ask(
        reply_with(["Two hundred ", "bags. ", "For ", "Lab A?"], seen=seen),
        [Turn("user", "200 bags"), Turn("assistant", ""), Turn("user", "for LAB-A")],
    )
    assert out == ["Two hundred bags. For ", "Lab A?"]  # the first sentence is held until the next one starts
    assert [m["content"] for m in seen["messages"]] == ["200 bags", "for LAB-A"]
    assert seen["model"] == "claude-haiku-5-5" and seen["stream"] is True
    assert seen["output_config"] == {"effort": "low"}
    assert "temperature" not in seen
    assert seen["thinking"] == {"type": "disabled"}  # twice as fast, see docs/llm-trial.md


@pytest.mark.parametrize("texts,stop", [([], "refusal"), ([], "max_tokens")])
def test_never_leaves_the_caller_in_silence(texts, stop):
    assert ask(reply_with(texts, stop), [Turn("user", "x")]) == [FALLBACK]


def test_provider_error_reaches_the_voice_loop():
    with pytest.raises(anthropic.AuthenticationError):
        ask(lambda r: httpx2.Response(401, json={"type": "error", "error": {"type": "authentication_error", "message": "no"}}), [Turn("user", "x")])


def test_real_provider_requires_a_key():
    with pytest.raises(ValueError, match="LLM_API_KEY"):
        build_llm(Settings(_env_file=None, llm_provider="anthropic", llm_api_key=""))


def in_order(*replies, seen):
    """One scripted model answer per request."""
    left = list(replies)

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=left.pop(0))

    return handler


@pytest.mark.parametrize("ok", [True, False])
def test_tool_result_goes_back_to_the_model(ok):
    seen, desk = [], FakeDesk(ok)
    script = in_order(sse(["Noted. ", "One moment."], tools=[("save", {"n": 200}), ("save", {"n": 1})]), sse(["Done."]), seen=seen)
    assert "".join(ask(script, [Turn("user", "200")], desk)) == "Noted. One moment. Done."
    assert desk.calls == [("save", {"n": 200}), ("save", {"n": 1})]
    assert "CLARIFY" in seen[0]["system"][1]["text"] and seen[0]["tools"][0]["name"] == "save"
    results = seen[1]["messages"][-1]["content"]
    assert [(r["tool_use_id"], r["is_error"]) for r in results] == [("tu_0", not ok), ("tu_1", not ok)]


@pytest.mark.parametrize("stop", ["max_tokens", "refusal"])
def test_half_a_tool_call_is_never_run(stop):
    desk = FakeDesk()
    assert ask(reply_with([], stop, [("save", {})]), [Turn("user", "x")], desk) == [HOLDS[1], " " + FALLBACK]
    assert desk.calls == []


def test_a_model_that_loops_on_tools_is_made_to_speak():
    seen, desk = [], FakeDesk()
    ask(in_order(*[sse([], tools=[("save", {})])] * 4, sse(["Here is where we are."]), seen=seen), [Turn("user", "x")], desk)
    assert len(desk.calls) == 4
    assert [r["tool_choice"]["type"] for r in seen] == ["auto"] * 4 + ["none"]


def test_a_silent_tool_call_is_covered_once_by_a_holding_phrase():
    script = in_order(*[sse([], tools=[("save", {})])] * 2, sse(["Saved."]), seen=[])
    assert ask(script, [Turn("user", "x")]) == [HOLDS[1], " Saved."]


def test_a_thought_before_a_tool_is_neither_said_nor_remembered_as_said():
    seen = []
    script = in_order(sse(["The caller gave ", "a code."], tools=[("save", {})]), sse(["Welcome."]), seen=seen)
    assert ask(script, [Turn("user", "x")]) == [HOLDS[1], " Welcome."]
    assert [b["type"] for b in seen[1]["messages"][1]["content"]] == ["tool_use"]


@pytest.mark.parametrize("on,kind", [(True, "adaptive"), (False, "disabled")])
def test_reasoning_can_be_turned_off(on, kind):
    seen = {}
    ask(reply_with(["Hi."], seen=seen), [Turn("user", "x")], thinking=on)
    assert seen["thinking"] == {"type": kind}
