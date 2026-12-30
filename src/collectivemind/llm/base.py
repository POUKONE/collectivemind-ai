from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass(frozen=True)
class Turn:
    role: Literal["user", "assistant"]
    text: str


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    schema: dict


@dataclass(frozen=True)
class ToolResult:
    text: str
    ok: bool = True


class Desk(Protocol):
    """What the model can see and ask for during one reply. Asking is not deciding."""

    async def look(self) -> tuple[str, list[Tool]]:
        """Current facts, and the tools this caller is entitled to."""

    async def call(self, name: str, args: object) -> ToolResult: ...


class LLMProvider(Protocol):
    """The only thing the voice loop knows about a model. Swap providers here."""

    def stream_reply(self, history: Sequence[Turn], desk: Desk) -> AsyncIterator[str]: ...
