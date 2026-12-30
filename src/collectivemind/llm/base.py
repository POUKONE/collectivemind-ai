from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass(frozen=True)
class Turn:
    role: Literal["user", "assistant"]
    text: str


class LLMProvider(Protocol):
    """The only thing the voice loop knows about a model. Swap providers here."""

    def stream_reply(self, history: Sequence[Turn]) -> AsyncIterator[str]: ...
