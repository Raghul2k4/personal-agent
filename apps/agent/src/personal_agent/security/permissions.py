"""Action-class permission policy.

Every tool declares an action class. The registry is the only place that calls
this policy, so a model can never bypass it.
"""

from __future__ import annotations

from dataclasses import dataclass

ACTION_CLASSES = frozenset(
    {"read", "write", "execute", "delete", "send", "share", "admin"}
)
ALWAYS_APPROVE = frozenset({"delete", "send", "share", "admin"})


@dataclass(frozen=True)
class PermissionDecision:
    allowed: bool
    requires_approval: bool
    reason: str


def decide(
    action_class: str,
    *,
    scope_allowed: bool = True,
    remembered: bool = False,
    always_approve: bool = False,
    risk: str = "low",
) -> PermissionDecision:
    """Evaluate a tool action. Unknown classes are denied, not guessed.

    For `execute`, the command risk decides: low-risk commands run without a
    prompt, sensitive/destructive ones always require approval.
    """
    if action_class not in ACTION_CLASSES:
        return PermissionDecision(False, False, f"unknown action class: {action_class}")
    if not scope_allowed:
        return PermissionDecision(False, False, "resource is outside the allowed scope")
    if action_class in ALWAYS_APPROVE or always_approve or risk in {"destructive", "admin"}:
        return PermissionDecision(True, True, f"{action_class} requires approval")
    if action_class == "write" or (action_class == "execute" and risk == "sensitive"):
        return PermissionDecision(
            True, not remembered, "approval required until remembered"
        )
    return PermissionDecision(True, False, f"{action_class} is allowed in scope")


class ApprovalMemory:
    """Remembers approval decisions for the lifetime of one runtime session."""

    def __init__(self) -> None:
        self._granted: set[tuple[str, str]] = set()
        self._denied: set[tuple[str, str]] = set()

    def key(self, tool: str, action_class: str) -> tuple[str, str]:
        return (tool, action_class)

    def is_remembered(self, tool: str, action_class: str) -> bool:
        return self.key(tool, action_class) in self._granted

    def is_denied(self, tool: str, action_class: str) -> bool:
        return self.key(tool, action_class) in self._denied

    def remember(self, tool: str, action_class: str, approved: bool) -> None:
        key = self.key(tool, action_class)
        self._denied.discard(key)
        self._granted.discard(key)
        (self._granted if approved else self._denied).add(key)
