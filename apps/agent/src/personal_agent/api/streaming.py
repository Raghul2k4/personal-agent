"""Server-sent event stream backed by the LangGraph agent orchestrator."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncIterator, Callable

from personal_agent.agent.graph import run_graph
from personal_agent.mcp.router import select_tools
from personal_agent.memory.extract import extract_memories
from personal_agent.memory.store import save_memory, search_memories
from personal_agent.providers.base import Message
from personal_agent.providers.factory import get_provider
from personal_agent.runtime import broker, cancellations, registry
from personal_agent.storage.conversations import append_message, get_messages
from personal_agent.storage.database import open_database
from personal_agent.storage.tasks import (
    TaskStep,
    add_step,
    create_task,
    set_step_status,
    set_task_status,
)

from .schemas import ChatRequest

EventSink = Callable[[dict[str, object]], None]

# Recent turns kept in the model's working context. Older turns remain in the
# database and are reachable through structured memory search.
CONTEXT_MESSAGES = 24
MAX_CONTEXT_CHARS = 4000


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


async def run_turn(state: dict[str, object], emit: EventSink) -> dict[str, object]:
    """One execute pass of the graph: model, tools, and persistence."""
    task_id = str(state["task_id"])
    conversation_id = str(state["conversation_id"])
    message = str(state["message"])
    reply = ""

    prepare_id, prepare_event = _begin_step(task_id, "Prepare request")
    emit(prepare_event)
    for extracted in extract_memories(message):
        memory = save_memory(extracted.category, extracted.content)
        emit(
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
    recalled = search_memories(message, limit=3)
    if recalled:
        system_parts.append(
            "Relevant memories:\n"
            + "\n".join(f"- {item[0].content}" for item in recalled)
        )
    # The model needs the actual conversation, not just the latest message.
    # /chat/stream persists the user turn before streaming, while mobile tasks
    # do not, so only append the current message when it is not already last.
    with open_database() as connection:
        history = get_messages(connection, conversation_id)[-CONTEXT_MESSAGES:]
    messages: list[Message] = []
    if system_parts:
        messages.append(Message(role="system", content="\n".join(system_parts)))
    messages.extend(
        Message(role=item.role, content=item.content[:MAX_CONTEXT_CHARS])
        for item in history
    )
    if not messages or messages[-1].role != "user" or messages[-1].content != message:
        messages.append(Message(role="user", content=message[:MAX_CONTEXT_CHARS]))
    emit(_end_step(task_id, prepare_id, "Prepare request", "succeeded"))

    model_id, model_event = _begin_step(task_id, "Call model")
    emit(model_event)
    tool_calls = []
    selected_tools = select_tools(message, registry.definitions())
    try:
        async for chunk in get_provider().stream(messages, selected_tools):
            if cancellations.is_cancelled(task_id):
                break
            if chunk.text:
                reply += chunk.text
                emit({"type": "delta", "conversationId": conversation_id, "text": chunk.text})
            tool_calls.extend(chunk.tool_calls)
    except Exception as exc:
        # Without this the step would stay "running" forever and the Activity
        # Center would show a spinner for a task that already failed.
        emit(_end_step(task_id, model_id, "Call model", "failed", str(exc)))
        raise

    if cancellations.is_cancelled(task_id):
        emit(_end_step(task_id, model_id, "Call model", "cancelled"))
        return {"reply": reply, "error": None, "cancelled": True}
    emit(_end_step(task_id, model_id, "Call model", "succeeded"))

    for call in tool_calls:
        tool_title = f"Call {call.name}"
        tool_step_id, tool_event = _begin_step(task_id, tool_title)
        emit(tool_event)
        prepared = registry.prepare(call.name, call.arguments)
        approval_result = None
        if prepared.approval is not None:
            approval = prepared.approval
            broker.register(approval.id)
            emit(
                {
                    "type": "approval-request",
                    "conversationId": conversation_id,
                    "approvalId": approval.id,
                    "tool": approval.tool,
                    "args": approval.args,
                }
            )
            approval_result = await broker.wait_until(
                approval.id, lambda: cancellations.is_cancelled(task_id)
            )
            emit(
                {
                    "type": "approval-resolved",
                    "conversationId": conversation_id,
                    "approvalId": approval.id,
                    "approved": bool(approval_result and approval_result[0]),
                }
            )
            if approval_result is None:
                emit(_end_step(task_id, tool_step_id, tool_title, "cancelled"))
                return {"reply": reply, "error": None, "cancelled": True}

        captured: list[str] = []
        result = await registry.finish(
            prepared,
            approval_result,
            on_output=captured.append,
            should_cancel=lambda: cancellations.is_cancelled(task_id),
        )
        for piece in captured or [result.message + "\n"]:
            reply += piece
            emit({"type": "delta", "conversationId": conversation_id, "text": piece})
        emit(
            _end_step(
                task_id,
                tool_step_id,
                tool_title,
                "succeeded" if result.ok else "failed",
                result.message,
            )
        )
        emit(
            {
                "type": "tool-result",
                "conversationId": conversation_id,
                "tool": call.name,
                "ok": result.ok,
                "message": result.message,
            }
        )

    persist_id, persist_event = _begin_step(task_id, "Persist reply")
    emit(persist_event)
    with open_database() as connection:
        append_message(connection, conversation_id, "assistant", reply)
    emit(_end_step(task_id, persist_id, "Persist reply", "succeeded"))
    return {"reply": reply, "error": None, "cancelled": False}


def _finish_task(task_id: str, status: str, result: str | None) -> dict[str, object]:
    with open_database() as connection:
        set_task_status(connection, task_id, status, result)
    return {"type": "task-finished", "taskId": task_id, "status": status}


async def chat_events(
    request: ChatRequest, conversation_id: str
) -> AsyncIterator[str]:
    """Yield typed events produced by the graph and its tool callbacks."""
    queue: asyncio.Queue[str | None] = asyncio.Queue()

    def emit(payload: dict[str, object]) -> None:
        queue.put_nowait(frame(payload))

    yield frame({"type": "start", "conversationId": conversation_id})
    task = create_task(request.message)
    yield frame(
        {"type": "task-started", "taskId": task.id, "description": task.description}
    )

    initial: dict[str, object] = {
        "message": request.message,
        "conversation_id": conversation_id,
        "task_id": task.id,
    }

    async def produce() -> None:
        try:
            result = await run_graph(emit, run_turn, initial)
            reply = str(result.get("reply", ""))
            if result.get("cancelled"):
                status = "cancelled"
            elif result.get("verified"):
                status = "succeeded"
            else:
                status = "failed"
            emit(_finish_task(task.id, status, reply))
            if status == "cancelled":
                emit({"type": "task-cancelled", "taskId": task.id})
            emit({"type": "done", "conversationId": conversation_id})
        except Exception as exc:
            emit(_finish_task(task.id, "failed", str(exc)))
            emit(
                {
                    "type": "error",
                    "conversationId": conversation_id,
                    "message": str(exc),
                }
            )
        finally:
            queue.put_nowait(None)

    producer = asyncio.create_task(produce())
    while True:
        item = await queue.get()
        if item is None:
            break
        yield item
    await producer
