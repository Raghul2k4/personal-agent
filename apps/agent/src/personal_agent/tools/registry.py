"""The single enforcement point for every tool invocation.

Models receive tool definitions but never call handlers directly. `prepare`
validates permissions and creates an approval record; `finish` records the
decision and only then executes the tool.
"""

from __future__ import annotations

import json

from personal_agent.seamless import (
    idempotency,
    idempotency_key,
    new_grant,
    task_grants,
)
from personal_agent.security.audit import (
    create_approval,
    record_decision,
    resolve_approval,
)
from personal_agent.security.control import PAUSED_MESSAGE, is_paused
from personal_agent.security.permissions import (
    ApprovalMemory,
    PermissionDecision,
    apply_rules,
    decide,
)

from .base import CancelCheck, OutputSink, PreparedCall, Tool, ToolResult


class UnknownToolError(ValueError):
    """Raised for tool names that are not registered."""


class ToolRegistry:
    def __init__(self, memory: ApprovalMemory | None = None) -> None:
        self._tools: dict[str, Tool] = {}
        self.memory = memory or ApprovalMemory()

    def register(self, tool: Tool) -> None:
        self._tools[tool.definition.name] = tool

    def names(self) -> list[str]:
        return list(self._tools)

    def unregister(self, name: str) -> None:
        self._tools.pop(name, None)

    def get(self, name: str) -> Tool:
        if name not in self._tools:
            raise UnknownToolError(f"unknown tool: {name}")
        return self._tools[name]

    def definitions(self) -> list[dict[str, object]]:
        """OpenAI-compatible tool definitions for the model request."""
        return [
            {
                "type": "function",
                "function": {
                    "name": tool.definition.name,
                    "description": tool.definition.description,
                    "parameters": tool.definition.parameters,
                },
            }
            for tool in self._tools.values()
        ]

    def prepare(
        self, name: str, arguments_json: str, task_id: str | None = None
    ) -> PreparedCall:
        """Validate a model-produced call and decide whether it needs approval."""
        tool = self.get(name)
        try:
            parsed = json.loads(arguments_json)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"invalid tool arguments: {exc}") from exc
        if not isinstance(parsed, dict):
            raise ValueError("tool arguments must be a JSON object")

        action_class = tool.definition.action_class
        risk = tool.risk_for(parsed)
        resource = tool.resource_for(parsed)
        if is_paused():
            record_decision(name, action_class, "paused", detail=PAUSED_MESSAGE)
            return PreparedCall(
                name,
                parsed,
                tool,
                PermissionDecision(False, False, PAUSED_MESSAGE),
                None,
                risk,
            )
        granted = bool(
            task_id
            and task_grants.has(task_id, name, action_class, resource)
        )
        decision = decide(
            action_class,
            scope_allowed=tool.scope_allowed(parsed),
            remembered=self.memory.is_remembered(name, action_class) or granted,
            always_approve=risk in {"destructive", "admin"} and not granted,
            risk=risk,
        )
        if self.memory.is_denied(name, action_class):
            decision = type(decision)(False, False, "tool was denied for this session")

        decision = apply_rules(
            tool=name, action_class=action_class, risk=risk, decision=decision
        )

        approval = None
        if decision.allowed and decision.requires_approval:
            approval = create_approval(name, action_class, parsed)
        if not decision.allowed:
            record_decision(name, action_class, "deny", detail=decision.reason)
        return PreparedCall(name, parsed, tool, decision, approval, risk)

    async def finish(
        self,
        prepared: PreparedCall,
        approval_result: tuple[bool, object] | None,
        on_output: OutputSink | None = None,
        should_cancel: CancelCheck | None = None,
        task_id: str | None = None,
    ) -> ToolResult:
        """Apply the approval decision, audit it, and execute the tool."""
        name = prepared.name
        action_class = prepared.definition.action_class

        if not prepared.decision.allowed:
            return ToolResult(False, prepared.decision.reason)

        # The user may pause while an approval is on screen; nothing may run
        # after the switch is flipped, even if it was already approved.
        if is_paused():
            if prepared.approval is not None:
                resolve_approval(prepared.approval.id, "cancelled")
            record_decision(
                name,
                action_class,
                "paused",
                detail="agent was paused before execution",
            )
            return ToolResult(False, PAUSED_MESSAGE)

        if prepared.approval is not None:
            if approval_result is None:
                resolve_approval(prepared.approval.id, "cancelled")
                record_decision(name, action_class, "cancel", detail="no decision")
                return ToolResult(False, "approval was not resolved")
            approved, raw_scope = approval_result
            scope = raw_scope if isinstance(raw_scope, str) else (
                "always" if raw_scope else "once"
            )
            resolve_approval(prepared.approval.id, "approved" if approved else "denied")
            record_decision(
                name,
                action_class,
                "approve" if approved else "cancel",
                detail=scope,
            )
            if approved and scope == "always":
                self.memory.remember(name, action_class, True)
            if approved and scope == "task" and task_id:
                # Task scope means "stop asking for THIS TOOL in THIS TASK",
                # not just this exact argument set. Scope roots and the hard
                # floor (delete/send/share/admin, destructive/admin risk) still
                # apply on every later call, and nothing is remembered beyond
                # this task.
                task_grants.grant(new_grant(task_id, name, action_class, "*"))
            if not approved:
                return ToolResult(False, "user denied the tool call")

        key = ""
        if (
            task_id
            and action_class in {"write", "execute", "delete", "send", "share", "admin"}
            and prepared.tool.is_mutating(prepared.args)
        ):
            key = idempotency_key(task_id, name, prepared.args)
            previous = idempotency.result(key)
            if previous is not None:
                return ToolResult(
                    previous[0], f"{previous[1]} (already completed; replayed, not run again)"
                )
            if not idempotency.claim(key):
                return ToolResult(False, "duplicate tool call skipped (idempotency)")

        try:
            result = await prepared.tool.execute(
                prepared.args, on_output=on_output, should_cancel=should_cancel
            )
        except Exception as exc:  # tool failures are reported, never swallowed
            if key:
                idempotency.release(key)
            record_decision(name, action_class, "error", detail=str(exc))
            return ToolResult(False, f"tool failed: {exc}")

        if key:
            if result.ok:
                idempotency.remember(key, True, result.message)
            else:
                idempotency.release(key)
        record_decision(
            name,
            action_class,
            "allow" if result.ok else "error",
            resource=str(prepared.args.get("app", "")),
            detail=result.message,
        )
        return result
