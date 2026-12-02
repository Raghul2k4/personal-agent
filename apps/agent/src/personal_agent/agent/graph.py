"""LangGraph orchestration: plan -> execute -> verify -> retry/report.

The graph owns control flow and retry limits. Tool execution stays in the shared
registry; nodes only call callbacks supplied by the streaming layer. In seamless
mode the graph carries an execution context, persists real steps, verifies
results from tool outcomes (not reply text), checkpoints state for resume and
protects side effects with idempotency keys.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from personal_agent.seamless import ExecutionContext, GraphCheckpoint, StepStore

EventSink = Callable[[dict[str, object]], None]
TurnRunner = Callable[[dict[str, object]], Awaitable[dict[str, object]]]

MAX_ATTEMPTS = 2

NO_TOOL_REPLY = (
    "I did not run any tool, so nothing changed on your PC. The model in use "
    "may not support tool calling — switch to Cloud in Settings, or pick a "
    "tool-capable model, and ask again."
)


class AgentState(TypedDict, total=False):
    """Serializable graph state (checkpoint-safe)."""

    message: str
    conversation_id: str
    task_id: str
    plan: list[str]
    plan_steps: list[str]
    reply: str
    attempts: int
    max_attempts: int
    error: str | None
    cancelled: bool
    verified: bool
    final_reply: str
    seamless: bool
    fast: bool = False
    tool_failed: bool
    tools_ok: int
    action_requested: bool
    observations: list[str]
    expected_states: dict[str, str]
    context: dict[str, object]
    idempotency_keys: list[str]
    step_ids: list[int]


def _step(
    sink: EventSink,
    task_id: str,
    title: str,
    status: str,
    detail: str | None = None,
    store: StepStore | None = None,
) -> int:
    if store is not None:
        return store.emit(task_id, title, status, detail)
    step_id = -abs(hash(title))
    sink(
        {
            "type": "task-step",
            "taskId": task_id,
            "stepId": step_id,
            "title": title,
            "status": status,
            "detail": detail,
        }
    )
    return step_id


def _update_steps(
    sink: EventSink,
    step_store: StepStore | None,
    task_id: str,
    state: AgentState,
    status: str,
    detail: str | None = None,
) -> None:
    """Advance plan steps in place so the UI never shows stuck 'pending' rows."""
    ids = list(state.get("step_ids", []))
    titles = list(state.get("plan", []))
    for index, step_id in enumerate(ids):
        title = titles[index] if index < len(titles) else "Step"
        if step_store is not None:
            step_store.update(task_id, step_id, title, status, detail)
        else:
            sink(
                {
                    "type": "task-step",
                    "taskId": task_id,
                    "stepId": step_id,
                    "title": title,
                    "status": status,
                    "detail": detail,
                }
            )


def _validated_plan(state: AgentState) -> list[str]:
    requested = state.get("plan_steps") or []
    if isinstance(requested, list) and requested:
        return [str(item) for item in requested if str(item).strip()][:8]
    return ["execute", "verify"]


def build_graph(
    emit: EventSink,
    run_turn: TurnRunner,
    step_store: StepStore | None = None,
):
    """Compile a graph with callbacks bound to this request."""

    def plan_node(state: AgentState) -> dict[str, object]:
        plan = _validated_plan(state)
        resuming = bool(state.get("plan") and state.get("step_ids"))
        _step(emit, state["task_id"], "Plan", "succeeded", store=step_store)
        step_ids: list[int] = []
        context_payload = state.get("context")
        if state.get("seamless"):
            if resuming:
                step_ids = list(state.get("step_ids", []))
            else:
                for title in plan:
                    step_ids.append(
                        _step(emit, state["task_id"], title, "pending", store=step_store)
                    )
            try:
                context = ExecutionContext.from_dict(context_payload)  # type: ignore[arg-type]
            except (ValueError, TypeError):
                context = ExecutionContext(
                    task_id=str(state["task_id"]),
                    goal=str(state.get("message", "")),
                    expected_states={"execute": "tool outcome recorded"},
                )
            return {
                "plan": plan,
                "step_ids": step_ids,
                "attempts": int(state.get("attempts", 0)) if resuming else 0,
                "max_attempts": MAX_ATTEMPTS,
                "reply": "",
                "error": None,
                "verified": False,
                "cancelled": False,
                "tool_failed": False,
                "tools_ok": 0,
                "action_requested": False,
                "observations": [],
                "context": context.to_dict(),
            }
        return {
            "plan": plan,
            "attempts": 0,
            "max_attempts": MAX_ATTEMPTS,
            "reply": "",
            "error": None,
            "verified": False,
            "cancelled": False,
            "tool_failed": False,
            "tools_ok": 0,
            "action_requested": False,
            "observations": [],
        }

    async def execute_node(state: AgentState) -> dict[str, object]:
        if state.get("seamless") and state.get("step_ids"):
            _update_steps(emit, step_store, state["task_id"], state, "running", "Executing…")
        result = await run_turn(dict(state), emit)
        observations = list(result.get("observations", []))
        if state.get("seamless") and observations:
            _step(
                emit,
                state["task_id"],
                "Observe",
                "succeeded",
                "; ".join(observations[-2:])[:200],
                store=step_store,
            )
        return {
            "reply": str(result.get("reply", "")),
            "error": result.get("error"),
            "cancelled": bool(result.get("cancelled", False)),
            "tool_failed": bool(result.get("tool_failed", False)),
            "tools_ok": int(result.get("tools_ok", 0) or 0),
            "action_requested": bool(result.get("action_requested", False)),
            "observations": observations,
        }

    def verify_node(state: AgentState) -> dict[str, object]:
        # Honest success: a failed tool or recorded error can never verify,
        # even if the assistant produced a non-empty reply. An action request
        # also needs at least one tool to have actually run — a chatty reply is
        # not evidence that anything happened on the PC.
        needs_action = bool(state.get("action_requested", False))
        used_tools = int(state.get("tools_ok", 0) or 0)
        verified = (
            not state.get("tool_failed", False)
            and not state.get("error")
            and not state.get("cancelled")
            and (not needs_action or used_tools > 0)
            and (bool(str(state.get("reply", "")).strip()) or bool(state.get("observations")))
        )
        if state.get("seamless") and state.get("step_ids"):
            _update_steps(
                emit,
                step_store,
                state["task_id"],
                state,
                "succeeded" if verified else "failed",
                "Verified" if verified else "Result could not be verified",
            )
        _step(
            emit,
            state["task_id"],
            "Verify result",
            "succeeded" if verified else "failed",
            store=step_store,
        )
        return {"verified": verified}

    def retry_node(state: AgentState) -> dict[str, object]:
        attempts = int(state.get("attempts", 0)) + 1
        exhausted = attempts >= int(state.get("max_attempts", MAX_ATTEMPTS))
        if state.get("tool_failed"):
            return {
                "attempts": attempts,
                "final_reply": "A tool failed; the task was not completed.",
            }
        if (
            state.get("action_requested", False)
            and not int(state.get("tools_ok", 0) or 0)
            and exhausted
        ):
            from personal_agent.security.control import PAUSED_MESSAGE, is_paused

            if is_paused():
                return {
                    "attempts": attempts,
                    "final_reply": (
                        f"{PAUSED_MESSAGE} Nothing on your PC was changed."
                    ),
                }
            said = str(state.get("reply", "")).strip()
            message = NO_TOOL_REPLY
            if said:
                message = f"{NO_TOOL_REPLY}\n\nWhat the model said instead: {said[:400]}"
            return {"attempts": attempts, "final_reply": message}
        if exhausted:
            return {
                "attempts": attempts,
                "final_reply": "I could not verify a result after the allowed retries.",
            }
        _step(
            emit,
            state["task_id"],
            "Retry",
            "running",
            f"attempt {attempts + 1}",
            store=step_store,
        )
        return {"attempts": attempts, "reply": "", "error": None}

    def report_node(state: AgentState) -> dict[str, object]:
        message = state.get("final_reply") or "The task ended without a verified result."
        _step(emit, state["task_id"], "Report failure", "succeeded", message, store=step_store)
        return {"reply": message, "verified": False}

    def route(state: AgentState) -> str:
        if state.get("verified") or state.get("cancelled"):
            return END
        return "retry"

    def retry_route(state: AgentState) -> str:
        exhausted = int(state.get("attempts", 0)) >= int(
            state.get("max_attempts", MAX_ATTEMPTS)
        )
        if exhausted or state.get("tool_failed"):
            return "report"
        return "execute"

    builder = StateGraph(AgentState)
    builder.add_node("plan", plan_node)
    builder.add_node("execute", execute_node)
    builder.add_node("verify", verify_node)
    builder.add_node("retry", retry_node)
    builder.add_node("report", report_node)
    builder.set_entry_point("plan")
    builder.add_edge("plan", "execute")
    builder.add_edge("execute", "verify")
    builder.add_conditional_edges("verify", route, {"retry": "retry", END: END})
    builder.add_conditional_edges(
        "retry", retry_route, {"execute": "execute", "report": "report"}
    )
    builder.add_edge("report", END)
    return builder.compile()


async def run_graph(
    emit: EventSink,
    run_turn: TurnRunner,
    initial: dict[str, object],
    *,
    step_store: StepStore | None = None,
    resume_state: dict[str, Any] | None = None,
    checkpoint: GraphCheckpoint | None = None,
) -> dict[str, Any]:
    """Run one orchestrated turn, optionally resuming a checkpointed state."""
    graph = build_graph(emit, run_turn, step_store)
    config = {"configurable": {"thread_id": initial["task_id"]}}
    payload = resume_state or initial
    result: dict[str, Any] = payload  # type: ignore[assignment]
    async for state in graph.astream(payload, config=config, stream_mode="values"):
        result = dict(state)
        if checkpoint is not None:
            checkpoint.save(str(initial["task_id"]), result)
    if checkpoint is not None:
        checkpoint.save(str(initial["task_id"]), result)
    return result
