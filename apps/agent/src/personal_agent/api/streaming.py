"""Server-sent event stream for a chat turn, including tool approvals."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

from personal_agent.providers.base import Message
from personal_agent.providers.factory import get_provider
from personal_agent.runtime import broker, registry
from personal_agent.storage.conversations import append_message
from personal_agent.storage.database import open_database

from .schemas import ChatRequest


def frame(payload: dict[str, object]) -> str:
    """Encode one SSE frame with compact JSON."""
    return "data: " + json.dumps(payload, separators=(",", ":")) + "\n\n"


async def chat_events(
    request: ChatRequest, conversation_id: str
) -> AsyncIterator[str]:
    """Yield typed events; pause at an approval gate when a tool is requested."""
    yield frame({"type": "start", "conversationId": conversation_id})
    reply = ""
    try:
        provider = get_provider()
        tool_calls = []
        async for chunk in provider.stream(
            [Message(role="user", content=request.message)],
            registry.definitions(),
        ):
            if chunk.text:
                reply += chunk.text
                yield frame(
                    {"type": "delta", "conversationId": conversation_id, "text": chunk.text}
                )
            tool_calls.extend(chunk.tool_calls)

        for call in tool_calls:
            prepared = registry.prepare(call.name, call.arguments)
            approval_result = None
            if prepared.approval is not None:
                approval = prepared.approval
                broker.register(approval.id)
                yield frame(
                    {
                        "type": "approval-request",
                        "conversationId": conversation_id,
                        "approvalId": approval.id,
                        "tool": approval.tool,
                        "args": approval.args,
                    }
                )
                approval_result = await broker.wait(approval.id)
                yield frame(
                    {
                        "type": "approval-resolved",
                        "conversationId": conversation_id,
                        "approvalId": approval.id,
                        "approved": approval_result[0],
                    }
                )

            result = await registry.finish(prepared, approval_result)
            reply += result.message + "\n"
            yield frame(
                {
                    "type": "tool-result",
                    "conversationId": conversation_id,
                    "tool": call.name,
                    "ok": result.ok,
                    "message": result.message,
                }
            )

        with open_database() as connection:
            append_message(connection, conversation_id, "assistant", reply)
        yield frame({"type": "done", "conversationId": conversation_id})
    except Exception as exc:  # surfaced to the UI as a typed error event
        yield frame(
            {"type": "error", "conversationId": conversation_id, "message": str(exc)}
        )
