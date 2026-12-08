"""Provider interface: deliberately small and provider-agnostic."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Protocol


class ProviderError(RuntimeError):
    """A provider or configuration failure that should be shown to the user."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class Message:
    """One chat message in the provider's input."""

    role: str
    content: str
    tool_call_id: str | None = None
    name: str | None = None
    tool_calls: tuple[ToolCall, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class ToolCall:
    """A tool call requested by the model."""

    id: str
    name: str
    arguments: str


@dataclass
class StreamChunk:
    """One provider output chunk: reasoning, text and/or a completed tool call."""

    text: str = ""
    tool_calls: tuple[ToolCall, ...] = field(default_factory=tuple)
    reasoning: str = ""


class ModelProvider(Protocol):
    """Streams text deltas and tool calls for a conversation."""

    async def stream(
        self,
        messages: list[Message],
        tools: list[dict[str, object]] | None = None,
    ) -> AsyncIterator[StreamChunk]:
        """Yield fragments in order. Implementations must not swallow errors."""
        ...
