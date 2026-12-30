"""Claude adapter against a fake HTTP transport. No network, no account, no cost."""

import asyncio
import json

import anthropic
import httpx2
import pytest

from collectivemind.config import Settings
from collectivemind.llm.base import Turn
from collectivemind.llm.claude import FALLBACK, ClaudeLLM
from collectivemind.llm.factory import build_llm


def sse(texts, stop="end_turn"):
    events = [
        {"type": "message_start", "message": {"id": "m", "type": "message", "role": "assistant", "model": "x",
         "content": [], "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        *({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": t}} for t in texts),
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": 2}},
        {"type": "message_stop"},
    ]
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)


def ask(handler, history):
    async def go():
        http = anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(handler))
        llm = ClaudeLLM("test-key", "claude-haiku-5-5", http)
        return [t async for t in llm.stream_reply(history)]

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
        reply_with(["Two hundred ", "bags?"], seen=seen),
        [Turn("user", "200 bags"), Turn("assistant", ""), Turn("user", "for LAB-A")],
    )
    assert out == ["Two hundred ", "bags?"]
    assert [m["content"] for m in seen["messages"]] == ["200 bags", "for LAB-A"]
    assert seen["model"] == "claude-haiku-5-5" and seen["stream"] is True
    assert seen["output_config"] == {"effort": "low"}
    assert "temperature" not in seen


@pytest.mark.parametrize("texts,stop", [([], "refusal"), ([], "max_tokens")])
def test_never_leaves_the_caller_in_silence(texts, stop):
    assert ask(reply_with(texts, stop), [Turn("user", "x")]) == [FALLBACK]


def test_provider_error_reaches_the_voice_loop():
    with pytest.raises(anthropic.AuthenticationError):
        ask(lambda r: httpx2.Response(401, json={"type": "error", "error": {"type": "authentication_error", "message": "no"}}), [Turn("user", "x")])


def test_real_provider_requires_a_key():
    with pytest.raises(ValueError, match="LLM_API_KEY"):
        build_llm(Settings(_env_file=None, llm_provider="anthropic", llm_api_key=""))
