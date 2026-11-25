"""Provider interface: deliberately small and provider-agnostic."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol


class ProviderError(RuntimeError):
    """A provider or configuration failure that should be shown to the user."""


@dataclass(frozen=True)
class Message:
    """One chat message in the provider's input."""

    role: str
    content: str


class ModelProvider(Protocol):
    """Streams text deltas for a conversation."""

    async def stream(self, messages: list[Message]) -> AsyncIterator[str]:
        """Yield text fragments in order. Implementations must not swallow errors."""
        ...
