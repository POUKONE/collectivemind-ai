from collections.abc import AsyncIterator, Sequence

import anthropic

from collectivemind.llm.base import Turn

SYSTEM = """You are CollectiveMind, an automated phone assistant for people working away from a computer.
Your words are read aloud by a speech synthesizer.
- Answer in one or two short spoken sentences. No lists, markdown, emoji or symbols.
- Ask one question at a time. Repeat back quantities, units, sites and deadlines to confirm them.
- If the caller changes their mind, follow the latest version and say what changed.
- You currently have no tools: you cannot check stock, contact anyone, reserve or order. Never say or imply \
that you did. You can only collect and restate the request.
- If something is unclear or unknown, say so. Never invent figures or availability."""

FALLBACK = "Sorry, I can't help with that. Is there something else you need?"


class ClaudeLLM:
    def __init__(self, api_key: str, model: str, http_client=None):
        # A caller is waiting: fail fast instead of the SDK's 10-minute default.
        self.client = anthropic.AsyncAnthropic(
            api_key=api_key, timeout=8.0, max_retries=1, http_client=http_client
        )
        self.model = model

    async def stream_reply(self, history: Sequence[Turn]) -> AsyncIterator[str]:
        spoke = False
        async with self.client.messages.stream(
            model=self.model,
            max_tokens=1024,  # includes thinking, so well above one or two sentences
            system=SYSTEM,
            output_config={"effort": "low"},
            messages=[{"role": t.role, "content": t.text} for t in history if t.text.strip()],
        ) as stream:
            async for token in stream.text_stream:
                spoke = True
                yield token
            message = await stream.get_final_message()
        if message.stop_reason == "refusal" or not spoke:
            yield (" " if spoke else "") + FALLBACK
