from collections.abc import AsyncIterator, Sequence

from collectivemind.llm.base import Desk, Turn


class StubLLM:
    """Deterministic stand-in: proves the audio loop, understands nothing."""

    async def stream_reply(self, history: Sequence[Turn], desk: Desk) -> AsyncIterator[str]:
        reply = (
            f"I heard: {history[-1].text}. This is a scripted line check, so I cannot act on it yet. "
            "You can interrupt me at any time and say something else."
        )
        for word in reply.split():
            yield word + " "
