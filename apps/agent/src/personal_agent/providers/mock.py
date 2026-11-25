"""Deterministic streaming provider used in tests and offline development."""

from __future__ import annotations

from collections.abc import AsyncIterator

from .base import Message, StreamChunk, ToolCall


class MockProvider:
    """Returns predictable output derived from the last user message."""

    async def stream(
        self,
        messages: list[Message],
        tools: list[dict[str, object]] | None = None,
    ) -> AsyncIterator[StreamChunk]:
        last = messages[-1].content if messages else ""
        if tools and "open notepad" in last.lower():
            yield StreamChunk(
                tool_calls=(
                    ToolCall("call_mock", "launch_application", '{"app": "notepad"}'),
                )
            )
            return
        if tools and "system status" in last.lower():
            yield StreamChunk(
                tool_calls=(
                    ToolCall(
                        "call_sys",
                        "system_status",
                        '{"metrics": ["cpu", "memory"]}',
                    ),
                )
            )
            return
        if tools and "get date" in last.lower():
            yield StreamChunk(
                tool_calls=(
                    ToolCall("call_term", "run_terminal", '{"command": "Get-Date"}'),
                )
            )
            return
        for part in ("echo: ", last):
            yield StreamChunk(text=part)
