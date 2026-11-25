"""Server-sent event stream: chat, tools, approvals, and task state."""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator

from personal_agent.mcp.router import select_tools
from personal_agent.memory.extract import extract_memories
from personal_agent.memory.store import save_memory, search_memories
from personal_agent.providers.base import Message
from personal_agent.providers.factory import get_provider
from personal_agent.runtime import broker, cancellations, registry
from personal_agent.storage.conversations import append_message
from personal_agent.storage.database import open_database
from personal_agent.storage.tasks import (
    TaskStep,
    add_step,
    create_task,
    set_step_status,
    set_task_status,
)

from .schemas import ChatRequest


def frame(payload: dict[str, object]) -> str:
    """Encode one SSE frame with compact JSON."""
    return "data: " + json.dumps(payload, separators=(",", ":")) + "\n\n"


def _step_frame(
    task_id: str, step: TaskStep, status: str, detail: str | None = None
) -> dict[str, object]:
    return {
        "type": "task-step",
        "taskId": task_id,
        "stepId": step.id,
        "title": step.title,
        "status": status,
        "detail": detail,
    }


def _begin_step(task_id: str, title: str) -> tuple[int, dict[str, object]]:
    with open_database() as connection:
        step = add_step(connection, task_id, title, "running")
    return step.id, _step_frame(task_id, step, "running")


def _end_step(
    task_id: str,
    step_id: int,
    title: str,
    status: str,
    detail: str | None = None,
) -> dict[str, object]:
    with open_database() as connection:
        set_step_status(connection, step_id, status, detail)
    return {
        "type": "task-step",
        "taskId": task_id,
        "stepId": step_id,
        "title": title,
        "status": status,
        "detail": detail,
    }


def _finish_task(task_id: str, status: str, result: str | None) -> dict[str, object]:
    with open_database() as connection:
        set_task_status(connection, task_id, status, result)
    return {"type": "task-finished", "taskId": task_id, "status": status}


async def chat_events(
    request: ChatRequest, conversation_id: str
) -> AsyncIterator[str]:
    """Yield typed events and maintain observable task state."""
    yield frame({"type": "start", "conversationId": conversation_id})
    task = create_task(request.message)
    yield frame(
        {"type": "task-started", "taskId": task.id, "description": task.description}
    )
    reply = ""
    try:
        prepare_id, prepare_event = _begin_step(task.id, "Prepare request")
        yield frame(prepare_event)
        yield frame(_end_step(task.id, prepare_id, "Prepare request", "succeeded"))

        for extracted in extract_memories(request.message):
            memory = save_memory(extracted.category, extracted.content)
            yield frame(
                {
                    "type": "memory-saved",
                    "memoryId": memory.id,
                    "category": memory.category,
                    "content": memory.content,
                }
            )

        system_parts: list[str] = []
        personality = os.environ.get("AGENT_PERSONALITY", "").strip()
        if personality:
            system_parts.append(f"Personality: {personality}")
        recalled = search_memories(request.message, limit=3)
        if recalled:
            system_parts.append(
                "Relevant memories:\n"
                + "\n".join(f"- {item[0].content}" for item in recalled)
            )
        messages: list[Message] = []
        if system_parts:
            messages.append(Message(role="system", content="\n".join(system_parts)))
        messages.append(Message(role="user", content=request.message))

        model_id, model_event = _begin_step(task.id, "Call model")
        yield frame(model_event)
        tool_calls = []
        selected_tools = select_tools(request.message, registry.definitions())
        async for chunk in get_provider().stream(messages, selected_tools):
            if cancellations.is_cancelled(task.id):
                break
            if chunk.text:
                reply += chunk.text
                yield frame(
                    {"type": "delta", "conversationId": conversation_id, "text": chunk.text}
                )
            tool_calls.extend(chunk.tool_calls)

        if cancellations.is_cancelled(task.id):
            yield frame(_end_step(task.id, model_id, "Call model", "cancelled"))
            yield frame(_finish_task(task.id, "cancelled", None))
            yield frame({"type": "task-cancelled", "taskId": task.id})
            yield frame(
                {"type": "error", "conversationId": conversation_id, "message": "task cancelled"}
            )
            return
        yield frame(_end_step(task.id, model_id, "Call model", "succeeded"))

        for call in tool_calls:
            tool_title = f"Call {call.name}"
            tool_step_id, tool_event = _begin_step(task.id, tool_title)
            yield frame(tool_event)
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
                approval_result = await broker.wait_until(
                    approval.id, lambda: cancellations.is_cancelled(task.id)
                )
                yield frame(
                    {
                        "type": "approval-resolved",
                        "conversationId": conversation_id,
                        "approvalId": approval.id,
                        "approved": bool(approval_result and approval_result[0]),
                    }
                )
                if approval_result is None:
                    yield frame(_end_step(task.id, tool_step_id, tool_title, "cancelled"))
                    yield frame(_finish_task(task.id, "cancelled", None))
                    yield frame({"type": "task-cancelled", "taskId": task.id})
                    return

            captured: list[str] = []
            result = await registry.finish(
                prepared,
                approval_result,
                on_output=captured.append,
                should_cancel=lambda: cancellations.is_cancelled(task.id),
            )
            streamed = "".join(captured) or (result.message + "\n")
            for piece in captured or [streamed]:
                reply += piece
                yield frame(
                    {"type": "delta", "conversationId": conversation_id, "text": piece}
                )
            yield frame(
                _end_step(
                    task.id,
                    tool_step_id,
                    tool_title,
                    "succeeded" if result.ok else "failed",
                    result.message,
                )
            )
            yield frame(
                {
                    "type": "tool-result",
                    "conversationId": conversation_id,
                    "tool": call.name,
                    "ok": result.ok,
                    "message": result.message,
                }
            )

        persist_id, persist_event = _begin_step(task.id, "Persist reply")
        yield frame(persist_event)
        with open_database() as connection:
            append_message(connection, conversation_id, "assistant", reply)
        yield frame(_end_step(task.id, persist_id, "Persist reply", "succeeded"))

        yield frame(_finish_task(task.id, "succeeded", reply))
        yield frame({"type": "done", "conversationId": conversation_id})
    except Exception as exc:  # surfaced to the UI as typed error events
        yield frame(_finish_task(task.id, "failed", str(exc)))
        yield frame(
            {"type": "error", "conversationId": conversation_id, "message": str(exc)}
        )
    finally:
        cancellations.clear(task.id)
