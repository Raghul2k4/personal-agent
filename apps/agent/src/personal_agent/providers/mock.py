"""Deterministic streaming provider used in tests and offline development."""

from __future__ import annotations

from collections.abc import AsyncIterator

from .base import Message


class MockProvider:
    """Returns a predictable two-part stream derived from the last user message."""

    async def stream(self, messages: list[Message]) -> AsyncIterator[str]:
        last = messages[-1].content if messages else ""
        for part in ("echo: ", last):
            yield part
