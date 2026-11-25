"""The single enforcement point for every tool invocation.

Models receive tool definitions but never call handlers directly. `prepare`
validates permissions and creates an approval record; `finish` records the
decision and only then executes the tool.
"""

from __future__ import annotations

import json

from personal_agent.security.audit import (
    create_approval,
    record_decision,
    resolve_approval,
)
from personal_agent.security.permissions import ApprovalMemory, decide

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

    def prepare(self, name: str, arguments_json: str) -> PreparedCall:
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
        decision = decide(
            action_class,
            scope_allowed=tool.scope_allowed(parsed),
            remembered=self.memory.is_remembered(name, action_class),
            always_approve=risk in {"destructive", "admin"},
            risk=risk,
        )
        if self.memory.is_denied(name, action_class):
            decision = type(decision)(False, False, "tool was denied for this session")

        approval = None
        if decision.allowed and decision.requires_approval:
            approval = create_approval(name, action_class, parsed)
        if not decision.allowed:
            record_decision(name, action_class, "deny", detail=decision.reason)
        return PreparedCall(name, parsed, tool, decision, approval, risk)

    async def finish(
        self,
        prepared: PreparedCall,
        approval_result: tuple[bool, bool] | None,
        on_output: OutputSink | None = None,
        should_cancel: CancelCheck | None = None,
    ) -> ToolResult:
        """Apply the approval decision, audit it, and execute the tool."""
        name = prepared.name
        action_class = prepared.definition.action_class

        if not prepared.decision.allowed:
            return ToolResult(False, prepared.decision.reason)

        if prepared.approval is not None:
            if approval_result is None:
                resolve_approval(prepared.approval.id, "cancelled")
                record_decision(name, action_class, "cancel", detail="no decision")
                return ToolResult(False, "approval was not resolved")
            approved, remember = approval_result
            resolve_approval(prepared.approval.id, "approved" if approved else "denied")
            record_decision(
                name,
                action_class,
                "approve" if approved else "cancel",
                detail="remembered" if remember else "one-time",
            )
            if remember:
                self.memory.remember(name, action_class, approved)
            if not approved:
                return ToolResult(False, "user denied the tool call")

        try:
            result = await prepared.tool.execute(
                prepared.args, on_output=on_output, should_cancel=should_cancel
            )
        except Exception as exc:  # tool failures are reported, never swallowed
            record_decision(name, action_class, "error", detail=str(exc))
            return ToolResult(False, f"tool failed: {exc}")

        record_decision(
            name,
            action_class,
            "allow" if result.ok else "error",
            resource=str(prepared.args.get("app", "")),
            detail=result.message,
        )
        return result
