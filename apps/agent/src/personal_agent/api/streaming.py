"""Server-sent event stream backed by the LangGraph agent orchestrator."""

from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from collections.abc import AsyncIterator, Callable

from personal_agent.agent.graph import run_graph
from personal_agent.capabilities import action_classes, capability_manifest
from personal_agent.mcp.router import select_tools
from personal_agent.memory.extract import extract_memories
from personal_agent.memory.store import save_memory, search_memories
from personal_agent.preferences import active_toolset, get_models, system_prompt
from personal_agent.providers.base import Message
from personal_agent.providers.factory import (
    FallbackProvider,
    get_fallback_provider,
    get_provider,
    get_runtime,
)
from personal_agent.runtime import broker, cancellations, registry
from personal_agent.seamless import (
    ExecutionContext,
    GraphCheckpoint,
    StepStore,
    new_grant,
    task_grants,
)
from personal_agent.security.scopes import allowed_roots
from personal_agent.storage.conversations import append_message, get_messages
from personal_agent.storage.database import open_database
from personal_agent.storage.summaries import get_summary, save_summary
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
SUMMARY_AFTER = 16
KEEP_RECENT = 8
MAX_TOOL_ROUNDS = 8
SEAMLESS_TOOL_ROUNDS = 16
# A model that loops re-issues the exact same call it already completed. Skip
# repeats instead of executing them again, and stop the turn if it keeps going.
MAX_DUPLICATE_CALLS = 2
# Reasoning is live-only (never stored). Cap it so a runaway model cannot flood
# the UI or the SSE connection.
MAX_REASONING_CHARS = 12000
_PLAN_SPLIT = re.compile(
    r"\s+then\s+|\s+and\s+then\s+|\s+and\s+|;\s*|,\s*|\n+", re.IGNORECASE
)
_PLAN_PREFIX = re.compile(r"^(then|and)\s+", re.IGNORECASE)
_DESKTOP_INTENT = re.compile(
    r"\b(open|launch|start|click|double|right-click|type|press|app|application|"
    r"desktop|window|screen|ui|button|whatsapp|notepad|browser|spotify|telegram|"
    r"discord|slack|notion|excel|word|explorer|settings)\b",
    re.IGNORECASE,
)
_ACTION_WORDS = {
    "read": "read",
    "write": "change",
    "execute": "run",
    "delete": "delete",
    "send": "send",
    "share": "share",
    "admin": "change system settings",
}

# A direct request to do something. Anchored at the start (after an optional
# politeness prefix) so how-to questions are not forced into tool calls.
_ACTION_REQUEST = re.compile(
    r"^\s*(?:please\s+|hey\s+[\w ]{1,20}?,\s*|companion,\s*)?"
    r"(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?"
    r"|i\s+(?:want|need)\s+you\s+to\s+)?"
    r"(open|launch|start|close|quit|kill|restart|click|double-?click|right-?click|"
    r"type|write|paste|create|make|save|rename|move|copy|delete|remove|download|"
    r"install|uninstall|search|find|look\s+up|go\s+to|navigate\s+to|send|schedule|"
    r"book|set|turn|play|pause|stop|take|screenshot|capture|read|summari[sz]e|"
    r"check|list|show|switch|focus|minimi[sz]e|maximi[sz]e|organi[sz]e|sort|clean|"
    r"export|import|convert|upload|attach|merge|split|extract|compress|backup|"
    r"print|scan|record|monitor|watch|translate)\b",
    re.IGNORECASE,
)
_HOW_TO = re.compile(
    r"\bhow\s+(?:do|can|should|would|to)\b|\bhow\s+to\b"
    r"|^(?:show|tell)\s+me\s+(?:how|what|why|whether)\b",
    re.IGNORECASE,
)

NUDGE_MESSAGE = (
    "You replied with advice, but the user asked you to do it. Do not describe "
    "steps and do not tell them to do it themselves. Call the correct tool now "
    "and carry the task out."
)


def _toolset_definitions() -> list[dict[str, object]]:
    """Registered tool definitions, filtered by the active persona bundle."""
    definitions = registry.definitions()
    allowlist = active_toolset()
    if allowlist is None:
        return definitions
    names = {
        str(item.get("function", {}).get("name"))  # type: ignore[union-attr]
        for item in definitions
    }
    chosen = [n for n in allowlist if n in names]
    if not chosen:
        # An explicit allowlist that matches nothing offers NO tools; it must
        # never widen back to everything.
        return []
    return [
        item
        for item in definitions
        if item.get("function", {}).get("name") in allowlist  # type: ignore[union-attr]
    ]


def _wants_action(message: str) -> bool:
    """True when the user asked for an action rather than an explanation."""
    text = message.strip()
    if not text or _HOW_TO.search(text):
        return False
    return bool(_ACTION_REQUEST.match(text))



def derive_plan(message: str) -> list[str]:
    """Break a natural-language request into visible, ordered steps."""
    parts = []
    for raw in _PLAN_SPLIT.split(message):
        part = _PLAN_PREFIX.sub("", raw.strip(" .,;:!?"))
        if part and len(part) > 2:
            parts.append(part[0].upper() + part[1:])
    return (parts or [message.strip()[:120]])[:8]


def installed_apps_block(limit_chars: int = 4000) -> str:
    """Compact list of installed apps so the model never invents app names."""
    try:
        from personal_agent.tools.app_catalog import installed_apps

        apps = installed_apps()
    except Exception:
        return ""
    names = [app.name for app in apps]
    if not names:
        return ""
    joined = ", ".join(names)
    if len(joined) > limit_chars:
        joined = joined[:limit_chars].rsplit(", ", 1)[0] + ", …"
    return (
        "Applications installed on this PC (exact Start Menu names):\n"
        f"{joined}\n"
        "Use these names with launch_application. Never say an app is not "
        "installed before calling list_installed_apps."
    )


def _safe_json(value: str) -> object:
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return value


def _approval_reason(tool: str, action_class: str, args: dict[str, object], risk: str) -> str:
    target = ""
    for key in ("app", "window", "target", "contact", "path", "url", "command", "name"):
        value = args.get(key)
        if value:
            target = str(value)[:80]
            break
    detail = f" on {target!r}" if target else ""
    verb = _ACTION_WORDS.get(action_class, action_class)
    return (
        f"Allow {tool.replace('_', ' ')}{detail}? This is a {risk}-risk {verb} action. "
        "Choose how long the permission should last."
    )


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


async def _make_summary(history: object, provider: object) -> str:
    """Compact older turns so the context window stays bounded."""
    items = list(history)  # type: ignore[arg-type]
    transcript = "\n".join(
        f"{getattr(item, 'role', '?')}: {getattr(item, 'content', '')[:1000]}"
        for item in items
    )
    fallback = "\n".join(
        f"{getattr(item, 'role', '?')}: {getattr(item, 'content', '')[:200]}"
        for item in items[-10:]
    )
    try:
        text = ""
        async for chunk in provider.stream(  # type: ignore[attr-defined]
            [
                Message(
                    role="system",
                    content=(
                        "Summarize this conversation in at most 10 short lines. "
                        "Preserve names, facts, decisions, preferences and open tasks. "
                        "Do not answer the conversation; only summarize it."
                    ),
                ),
                Message(role="user", content=transcript[:12000]),
            ],
            None,
        ):
            text += chunk.text
        return text.strip() or fallback
    except Exception:
        return fallback


async def run_turn(state: dict[str, object], emit: EventSink) -> dict[str, object]:
    """One execute pass of the graph: model, tools, and persistence."""
    task_id = str(state["task_id"])
    conversation_id = str(state["conversation_id"])
    message = str(state["message"])
    seamless = bool(state.get("seamless", False))
    fast = bool(state.get("fast", False))
    action_requested = _wants_action(message)
    raw_context = state.get("context")
    try:
        context = (
            ExecutionContext.from_dict(raw_context)  # type: ignore[arg-type]
            if isinstance(raw_context, dict)
            else ExecutionContext(task_id=task_id, goal=message)
        )
    except ValueError:
        context = ExecutionContext(task_id=task_id, goal=message)
    observations: list[str] = list(context.observations)
    # A failed optional verification tool must not invalidate a task that a
    # later tool verified. Track the final result plus any unresolved action
    # failure; a subsequent successful action clears the latter.
    last_tool_ok: bool | None = None
    action_failed = False
    tools_ok = 0
    fast_captures = 0
    reply = ""

    def outcome(*, cancelled: bool) -> dict[str, object]:
        return {
            "reply": reply,
            "error": None,
            "cancelled": cancelled,
            "tool_failed": last_tool_ok is False or action_failed,
            "tools_ok": tools_ok,
            "action_requested": action_requested,
            "observations": observations,
            "context": context.to_dict(),
        }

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
    routing = get_models()
    enabled_tools = _toolset_definitions()
    selected_tools = select_tools(message, enabled_tools)
    offered = {
        str(item.get("function", {}).get("name", ""))
        for item in selected_tools
        if isinstance(item.get("function"), dict)
    }
    classes = action_classes(
        enabled_tools,
        {name: registry.get(name).definition.action_class for name in registry.names()},
    )
    system_parts: list[str] = [
        system_prompt(),
        "",
        capability_manifest(enabled_tools, offered, classes),
    ]
    recalled = search_memories(message, limit=3)
    if recalled:
        system_parts.append(
            "Relevant memories:\n"
            + "\n".join(f"- {item[0].content}" for item in recalled)
        )
    if seamless:
        plan = [str(item).strip() for item in state.get("plan", []) if str(item).strip()]
        if plan:
            system_parts.append(
                "Task plan (work through every step in order, not just the first):\n"
                + "\n".join(f"{index}. {title}" for index, title in enumerate(plan, 1))
                + "\nAfter each step, check its observable result before continuing."
            )
        if observations:
            system_parts.append(
                "Observations from this task:\n"
                + "\n".join(f"- {item}" for item in observations[-6:])
            )
    if seamless or _DESKTOP_INTENT.search(message):
        system_parts.append(
            "Desktop control loop (use it for every app task):\n"
            "1. window_control list — see which apps are open (titles + process).\n"
            "2. ui_automation list with window=<title> — see the controls.\n"
            "3. Act with ui_automation: click, set_text, set_value, keys, scroll, "
            "toggle. Always pass window=<title>.\n"
            "4. Verify with ui_automation read or screen_capture(window=<title>) "
            "before saying a step worked.\n"
            "If the app exposes no accessibility elements (Electron/WebView2 "
            "canvas apps), use screen_capture(window=<title>) to see it, then "
            "desktop_input with window=<title> and coordinates. Never claim an "
            "app is not installed without calling list_installed_apps."
        )
        if fast:
            system_parts.append(
                "FAST MODE: take ONE screen_capture at the start (or "
                "ui_automation list if the app exposes controls), read all "
                "coordinates and control names from it, then chain the actions "
                "without re-capturing between individual clicks or keystrokes. "
                "Take ONE final screen_capture to verify the outcome. Do not "
                "call screen_capture after every step."
            )
        block = await asyncio.to_thread(installed_apps_block)
        if block:
            system_parts.append(block)
    if action_requested:
        system_parts.append(
            "ACTION REQUIRED: the user asked you to perform this, not to explain "
            "it. Call the right tool now and carry it out. Do not reply with "
            "steps for the user to follow."
        )
    # The model otherwise invents a home folder (C:\Users\Companion\...) and the
    # scope check rejects it. Give it the real roots instead of guessing.
    roots = allowed_roots()
    if roots:
        system_parts.append(
            "Allowed file roots (use these absolute paths; never guess another "
            "user folder):\n" + "\n".join(f"- {root}" for root in roots)
        )
    runtime = get_runtime("conversation")
    emit(
        {
            "type": "runtime-selected",
            "conversationId": conversation_id,
            "runtime": runtime,
            "workload": "conversation",
        }
    )
    provider = get_provider(
        model=routing.conversation,
        allow_paid=routing.allow_paid,
        workload="conversation",
        reasoning_effort=routing.reasoning_for("conversation"),
    )
    fallback = get_fallback_provider(
        workload="conversation",
        model=routing.conversation,
        allow_paid=routing.allow_paid,
        reasoning_effort=routing.reasoning_for("conversation"),
    )
    if fallback is not None:
        other = "cloud" if runtime == "local" else "local"

        def announce(primary: str, secondary: str, reason: str) -> None:
            emit(
                {
                    "type": "runtime-fallback",
                    "conversationId": conversation_id,
                    "from": primary,
                    "to": secondary,
                    "reason": reason[:300],
                }
            )

        provider = FallbackProvider(
            provider, fallback, runtime, other, on_fallback=announce
        )
    # Compact older turns once enough new messages have accumulated. The
    # summary is stored in SQLite so it survives restarts and is inspectable.
    with open_database() as connection:
        summary_record = get_summary(connection, conversation_id)
        all_messages = get_messages(connection, conversation_id)
    up_to = summary_record.up_to_message_id if summary_record else 0
    if sum(1 for item in all_messages if item.id > up_to) >= SUMMARY_AFTER:
        cut = max(0, len(all_messages) - KEEP_RECENT)
        older = all_messages[:cut]
        if older:
            planning_provider = get_provider(
                model=routing.planning,
                allow_paid=routing.allow_paid,
                workload="planning",
            )
            summary_text = await _make_summary(older, planning_provider)
            with open_database() as connection:
                save_summary(connection, conversation_id, summary_text, older[-1].id)
            up_to = older[-1].id
            if summary_text:
                system_parts.append(f"Earlier conversation summary:\n{summary_text}")
    elif summary_record and summary_record.summary:
        system_parts.append(f"Earlier conversation summary:\n{summary_record.summary}")

    # /chat/stream persists the user turn before streaming, while mobile tasks
    # do not, so only append the current message when it is not already last.
    history = [item for item in all_messages if item.id > up_to][-CONTEXT_MESSAGES:]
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

    last_tool_output = ""
    wants_action = action_requested
    nudged = False
    done_calls: dict[str, int] = {}
    duplicate_skips = 0
    stalled = False
    reasoning_chars = 0
    reasoning_capped = False
    max_rounds = SEAMLESS_TOOL_ROUNDS if seamless else MAX_TOOL_ROUNDS
    for _round in range(max_rounds):
        model_id, model_event = _begin_step(task_id, "Call model")
        emit(model_event)
        tool_calls = []
        round_text = ""
        # For a direct action request, hold prose back until a tool has actually
        # run. If the model only gives advice, it is dropped: the graph will
        # retry and, if no tool ever runs, report that honestly. The user never
        # gets "do it yourself", but a real summary after the action still shows.
        hold_text = wants_action and tools_ok == 0
        try:
            async for chunk in provider.stream(messages, selected_tools):
                if cancellations.is_cancelled(task_id):
                    break
                if chunk.reasoning and not reasoning_capped:
                    if reasoning_chars + len(chunk.reasoning) > MAX_REASONING_CHARS:
                        reasoning_capped = True
                        emit(
                            {
                                "type": "reasoning",
                                "conversationId": conversation_id,
                                "text": "\n… reasoning truncated …",
                            }
                        )
                    else:
                        reasoning_chars += len(chunk.reasoning)
                        emit(
                            {
                                "type": "reasoning",
                                "conversationId": conversation_id,
                                "text": chunk.reasoning,
                            }
                        )
                if chunk.text:
                    round_text += chunk.text
                    if not hold_text:
                        reply += chunk.text
                        emit(
                            {
                                "type": "delta",
                                "conversationId": conversation_id,
                                "text": chunk.text,
                            }
                        )
                tool_calls.extend(chunk.tool_calls)
        except Exception as exc:
            # Without this the step would stay "running" forever and the Activity
            # Center would show a spinner for a task that already failed.
            emit(_end_step(task_id, model_id, "Call model", "failed", str(exc)))
            raise

        if cancellations.is_cancelled(task_id):
            emit(_end_step(task_id, model_id, "Call model", "cancelled"))
            return outcome(cancelled=True)
        emit(_end_step(task_id, model_id, "Call model", "succeeded"))

        if not tool_calls:
            if hold_text and not nudged:
                # The model answered an action request with instructions. Drop
                # that text, tell it to act, and give it one more round.
                nudged = True
                nudge_id, nudge_event = _begin_step(task_id, "Act instead of advising")
                emit(nudge_event)
                messages.append(Message(role="system", content=NUDGE_MESSAGE))
                emit(
                    _end_step(
                        task_id, nudge_id, "Act instead of advising", "succeeded", NUDGE_MESSAGE
                    )
                )
                continue
            break

        if hold_text and round_text:
            reply += round_text
            emit(
                {
                    "type": "delta",
                    "conversationId": conversation_id,
                    "text": round_text,
                }
            )

        # Plan-and-apply (borrowed from windows-mcp-server's Plan/Apply toolset):
        # in seamless mode, adjudicate a multi-step proposal once up front
        # instead of asking for approval on every individual action. Each tool
        # is granted task scope on approval, so the execution loop below runs
        # without re-prompting. A denial skips every step in the plan.
        plan_approval_id: str | None = None
        plan_approved = True
        if seamless and len(tool_calls) > 1:
            plan_approval_id = f"plan-{uuid.uuid4().hex[:12]}"
            broker.register(plan_approval_id)
            plan_steps = [
                {"tool": call.name, "args": _safe_json(call.arguments)}
                for call in tool_calls
            ]
            emit(
                {
                    "type": "approval-request",
                    "conversationId": conversation_id,
                    "approvalId": plan_approval_id,
                    "tool": "plan",
                    "args": {"steps": plan_steps},
                    "reason": _approval_reason(
                        "plan", "execute", {"steps": plan_steps}, "sensitive"
                    ),
                }
            )
            approval_result = await broker.wait_until(
                plan_approval_id, lambda: cancellations.is_cancelled(task_id)
            )
            plan_approved = bool(approval_result and approval_result[0])
            emit(
                {
                    "type": "approval-resolved",
                    "conversationId": conversation_id,
                    "approvalId": plan_approval_id,
                    "approved": plan_approved,
                }
            )
            if approval_result is None:
                emit(_end_step(task_id, model_id, "Call model", "cancelled"))
                return outcome(cancelled=True)
            if plan_approved:
                for call in tool_calls:
                    try:
                        tool = registry.get(call.name)
                        # Approving a plan grants each step's tool for this task
                        # (scope roots and the hard floor still apply), not just
                        # the exact arguments shown.
                        task_grants.grant(
                            new_grant(task_id, call.name, tool.definition.action_class, "*")
                        )
                    except Exception:
                        continue

        messages.append(
            Message(
                role="assistant",
                content=round_text,
                tool_calls=tuple(tool_calls),
            )
        )

        for call in tool_calls:
            tool_title = f"Call {call.name}"
            tool_step_id, tool_event = _begin_step(task_id, tool_title)
            emit(tool_event)
            signature = f"{call.name}\x00{call.arguments.strip()}"
            if done_calls.get(signature):
                # Identical call already succeeded this turn. Re-running it can
                # only fail (a duplicate write) or waste a slow model round.
                duplicate_skips += 1
                guidance = (
                    f"{call.name} already ran with these exact arguments and "
                    "succeeded. Do not call it again; if the task is complete, "
                    "reply with a short summary and no tool calls."
                )
                emit(_end_step(task_id, tool_step_id, tool_title, "succeeded", guidance))
                messages.append(
                    Message(
                        role="tool",
                        content=guidance,
                        tool_call_id=call.id or call.name,
                        name=call.name,
                    )
                )
                if duplicate_skips >= MAX_DUPLICATE_CALLS:
                    stalled = True
                    break
                continue
            if plan_approved is False:
                emit(_end_step(task_id, tool_step_id, tool_title, "failed", "plan denied"))
                messages.append(
                    Message(
                        role="tool",
                        content="plan was denied by the user",
                        tool_call_id=call.id or call.name,
                        name=call.name,
                    )
                )
                continue
            prepared = registry.prepare(call.name, call.arguments, task_id=task_id)
            if fast and call.name == "screen_capture":
                if fast_captures >= 2:
                    guidance = (
                        "Fast mode allows at most two screen captures per turn. "
                        "Do not capture again; use coordinates from the earlier "
                        "captures and finish the task now."
                    )
                    emit(_end_step(task_id, tool_step_id, tool_title, "succeeded", guidance))
                    messages.append(
                        Message(
                            role="tool",
                            content=guidance,
                            tool_call_id=call.id or call.name,
                            name=call.name,
                        )
                    )
                    continue
                fast_captures += 1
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
                        "reason": _approval_reason(
                            approval.tool,
                            approval.action_class,
                            approval.args,
                            prepared.risk,
                        ),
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
                    return outcome(cancelled=True)

            captured: list[str] = []
            started_at = time.monotonic()
            result = await registry.finish(
                prepared,
                approval_result,
                on_output=captured.append,
                should_cancel=lambda: cancellations.is_cancelled(task_id),
                task_id=task_id,
            )
            tool_output = "".join(captured) if captured else result.message
            last_tool_output = tool_output
            observation = f"{call.name}: {result.message[:160]}"
            observations.append(observation)
            context.observations = observations[-20:]
            action_kind = prepared.definition.action_class
            if not result.ok:
                last_tool_ok = False
                if action_kind in {"execute", "delete", "admin"}:
                    action_failed = True
            else:
                last_tool_ok = True
                tools_ok += 1
                done_calls[signature] = done_calls.get(signature, 0) + 1
                if action_kind in {"execute", "delete", "admin"}:
                    action_failed = False
            messages.append(
                Message(
                    role="tool",
                    content=tool_output[:MAX_CONTEXT_CHARS],
                    tool_call_id=call.id or call.name,
                    name=call.name,
                )
            )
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
                    "args": prepared.args,
                    "risk": prepared.risk,
                    "durationMs": round((time.monotonic() - started_at) * 1000),
                }
            )

        if stalled:
            break

    if stalled:
        note = (
            "I stopped because the model kept repeating a step that had already "
            "finished."
        )
        details = "; ".join(observations[-3:])
        addition = f"{note} Completed: {details}" if details else note
        reply = f"{reply.rstrip()}\n\n{addition}" if reply.strip() else addition
        emit({"type": "delta", "conversationId": conversation_id, "text": addition})

    if not reply.strip() and last_tool_output:
        # Never dump a raw tool payload into chat. The full output is in the
        # tool card, audit log and the model's tool message.
        reply = last_tool_output[:200] + (
            "…" if len(last_tool_output) > 200 else ""
        )
        emit({"type": "delta", "conversationId": conversation_id, "text": reply})

    persist_id, persist_event = _begin_step(task_id, "Persist reply")
    emit(persist_event)
    if reply.strip():
        with open_database() as connection:
            append_message(connection, conversation_id, "assistant", reply)
    emit(_end_step(task_id, persist_id, "Persist reply", "succeeded"))
    return outcome(cancelled=False)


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
    resume_state = None
    if request.resume_task_id:
        task_id = request.resume_task_id
        resume_state = GraphCheckpoint().load(task_id)
        with open_database() as connection:
            set_task_status(connection, task_id, "running", "resumed")
    else:
        task_id = create_task(request.message).id
    cancellations.start(task_id)
    yield frame(
        {
            "type": "task-started",
            "taskId": task_id,
            "description": request.message,
        }
    )

    initial: dict[str, object] = {
        "message": request.message,
        "conversation_id": conversation_id,
        "task_id": task_id,
        "seamless": request.seamless,
        "fast": request.fast,
        "plan_steps": request.plan_steps or derive_plan(request.message),
    }

    async def produce() -> None:
        try:
            result = await run_graph(
                emit,
                run_turn,
                initial,
                step_store=StepStore(emit) if request.seamless else None,
                resume_state=resume_state,
                checkpoint=GraphCheckpoint() if request.seamless else None,
            )
            reply = str(result.get("reply", ""))
            if (
                reply.strip()
                and not result.get("verified")
                and not result.get("cancelled")
            ):
                # The graph replaced the model's advice with an honest failure
                # report. Persist it and push it into the live bubble, because
                # run_turn deliberately did not save the unusable reply.
                with open_database() as connection:
                    append_message(connection, conversation_id, "assistant", reply)
                emit({"type": "delta", "conversationId": conversation_id, "text": reply})
            if result.get("cancelled"):
                status = "cancelled"
            elif result.get("verified"):
                status = "succeeded"
            else:
                status = "failed"
            emit(_finish_task(task_id, status, reply))
            if status == "cancelled":
                emit({"type": "task-cancelled", "taskId": task_id})
            emit({"type": "done", "conversationId": conversation_id})
        except Exception as exc:
            emit(_finish_task(task_id, "failed", str(exc)))
            emit(
                {
                    "type": "error",
                    "conversationId": conversation_id,
                    "message": str(exc),
                }
            )
        finally:
            cancellations.clear(task_id)
            task_grants.revoke(task_id)
            queue.put_nowait(None)

    producer = asyncio.create_task(produce())
    while True:
        item = await queue.get()
        if item is None:
            break
        yield item
    await producer
