"""Server-sent event stream for a chat turn."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

from personal_agent.providers.base import Message
from personal_agent.providers.factory import get_provider
from personal_agent.storage.conversations import append_message
from personal_agent.storage.database import open_database

from .schemas import ChatRequest


def frame(payload: dict[str, object]) -> str:
    """Encode one SSE frame with compact JSON."""
    return "data: " + json.dumps(payload, separators=(",", ":")) + "\n\n"


async def chat_events(
    request: ChatRequest, conversation_id: str
) -> AsyncIterator[str]:
    """Yield start/delta/done frames, or a single error frame on failure."""
    yield frame({"type": "start", "conversationId": conversation_id})
    reply = ""
    try:
        provider = get_provider()
        messages = [Message(role="user", content=request.message)]
        async for delta in provider.stream(messages):
            reply += delta
            yield frame(
                {"type": "delta", "conversationId": conversation_id, "text": delta}
            )
        with open_database() as connection:
            append_message(connection, conversation_id, "assistant", reply)
        yield frame({"type": "done", "conversationId": conversation_id})
    except Exception as exc:  # surfaced to the UI as a typed error event
        yield frame(
            {"type": "error", "conversationId": conversation_id, "message": str(exc)}
        )
