"""Tool contract and the types used by the registry."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from personal_agent.security.audit import ApprovalRecord
from personal_agent.security.permissions import ApprovalMemory, PermissionDecision

ApprovalDecider = Callable[[ApprovalRecord], Awaitable[tuple[bool, bool]]]
OutputSink = Callable[[str], None]
CancelCheck = Callable[[], bool]


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    parameters: dict[str, object]
    action_class: str


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    message: str


class Tool:
    """Base class for a registered tool."""

    definition: ToolDefinition

    def scope_allowed(self, args: dict[str, object]) -> bool:
        return True

    def risk_for(self, args: dict[str, object]) -> str:
        """Return low/sensitive/destructive/admin for this specific call."""
        return "low"

    def resource_for(self, args: dict[str, object]) -> str:
        """Return the resource an approval should cover.

        Tools that act inside one app (UI automation, mouse/keyboard, windows)
        override this with the app/window name, so a task-scoped approval covers
        the whole workflow instead of prompting for every individual control.
        """
        return " ".join(
            str(args.get(key, ""))
            for key in ("path", "app", "target", "name", "command", "url")
        )

    def is_mutating(self, args: dict[str, object]) -> bool:
        """Whether this specific call changes state.

        Idempotency replay is only safe for mutations. Read-only calls must run
        every time, otherwise a repeated verification read would return the
        cached result from before an action and hide the real outcome.
        """
        return True

    async def execute(
        self,
        args: dict[str, object],
        on_output: OutputSink | None = None,
        should_cancel: CancelCheck | None = None,
    ) -> ToolResult:
        raise NotImplementedError


@dataclass(frozen=True)
class PreparedCall:
    """A validated call ready for approval and execution."""

    name: str
    args: dict[str, object]
    tool: Tool
    decision: PermissionDecision
    approval: ApprovalRecord | None
    risk: str = "low"

    @property
    def definition(self) -> ToolDefinition:
        return self.tool.definition


__all__ = [
    "ApprovalDecider",
    "ApprovalMemory",
    "CancelCheck",
    "PreparedCall",
    "Tool",
    "ToolDefinition",
    "ToolResult",
    "OutputSink",
]
