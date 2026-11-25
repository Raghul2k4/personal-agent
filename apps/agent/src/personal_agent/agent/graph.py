"""LangGraph orchestration: plan -> execute -> verify -> retry/report.

The graph owns control flow and retry limits. Tool execution stays in the shared
registry; nodes only call callbacks supplied by the streaming layer.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph

EventSink = Callable[[dict[str, object]], None]
TurnRunner = Callable[[dict[str, object]], Awaitable[dict[str, object]]]

MAX_ATTEMPTS = 2


class AgentState(TypedDict, total=False):
    """Serializable graph state (checkpoint-safe)."""

    message: str
    conversation_id: str
    task_id: str
    plan: list[str]
    reply: str
    attempts: int
    max_attempts: int
    error: str | None
    cancelled: bool
    verified: bool
    final_reply: str


def _step(
    sink: EventSink,
    task_id: str,
    title: str,
    status: str,
    detail: str | None = None,
) -> None:
    # Negative ids distinguish graph-level steps from persisted DB step ids.
    sink(
        {
            "type": "task-step",
            "taskId": task_id,
            "stepId": -abs(hash(title)),
            "title": title,
            "status": status,
            "detail": detail,
        }
    )


def build_graph(emit: EventSink, run_turn: TurnRunner):
    """Compile a graph with callbacks bound to this request."""

    def plan_node(state: AgentState) -> dict[str, object]:
        _step(emit, state["task_id"], "Plan", "succeeded")
        return {
            "plan": ["execute", "verify"],
            "attempts": 0,
            "max_attempts": MAX_ATTEMPTS,
            "reply": "",
            "error": None,
            "verified": False,
            "cancelled": False,
        }

    async def execute_node(state: AgentState) -> dict[str, object]:
        result = await run_turn(dict(state), emit)
        return {
            "reply": str(result.get("reply", "")),
            "error": result.get("error"),
            "cancelled": bool(result.get("cancelled", False)),
        }

    def verify_node(state: AgentState) -> dict[str, object]:
        verified = (
            bool(state.get("reply", "").strip())
            and not state.get("error")
            and not state.get("cancelled")
        )
        _step(
            emit,
            state["task_id"],
            "Verify result",
            "succeeded" if verified else "failed",
        )
        return {"verified": verified}

    def retry_node(state: AgentState) -> dict[str, object]:
        attempts = int(state.get("attempts", 0)) + 1
        if attempts >= int(state.get("max_attempts", MAX_ATTEMPTS)):
            return {
                "attempts": attempts,
                "final_reply": "I could not verify a result after the allowed retries.",
            }
        _step(emit, state["task_id"], "Retry", "running", f"attempt {attempts + 1}")
        return {"attempts": attempts, "reply": "", "error": None}

    def report_node(state: AgentState) -> dict[str, object]:
        message = state.get("final_reply") or "The task ended without a verified result."
        _step(emit, state["task_id"], "Report failure", "succeeded", message)
        return {"reply": message, "verified": False}

    def route(state: AgentState) -> str:
        if state.get("verified") or state.get("cancelled"):
            return END
        return "retry"

    def retry_route(state: AgentState) -> str:
        if int(state.get("attempts", 0)) >= int(state.get("max_attempts", MAX_ATTEMPTS)):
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
    return builder.compile(checkpointer=MemorySaver())


async def run_graph(
    emit: EventSink,
    run_turn: TurnRunner,
    initial: dict[str, object],
) -> dict[str, Any]:
    """Run one orchestrated turn with a checkpoint keyed by task id."""
    graph = build_graph(emit, run_turn)
    config = {"configurable": {"thread_id": initial["task_id"]}}
    return await graph.ainvoke(initial, config=config)  # type: ignore[no-any-return]
