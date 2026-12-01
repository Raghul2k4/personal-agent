"""Slice 4 tests: permissions, registry enforcement, approvals, and audit."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from personal_agent.api import app as api_app
from personal_agent.preferences import AutonomyRule, get_autonomy_rules, save_autonomy_rules
from personal_agent.security.audit import list_audit
from personal_agent.security.permissions import ApprovalMemory, apply_rules, decide
from personal_agent.storage.database import initialize, open_database
from personal_agent.tools.base import Tool, ToolDefinition, ToolResult
from personal_agent.tools.launch_app import resolve_app
from personal_agent.tools.registry import ToolRegistry, UnknownToolError


class FakeTool(Tool):
    definition = ToolDefinition(
        name="fake",
        description="A harmless test tool.",
        parameters={"type": "object", "properties": {}, "additionalProperties": False},
        action_class="write",
    )

    def __init__(self) -> None:
        self.calls = 0

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        self.calls += 1
        return ToolResult(True, "done")


@pytest.fixture()
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "agent.db"
    monkeypatch.setenv("AGENT_DB_PATH", str(path))
    initialize(path)
    return path


def test_permission_policy() -> None:
    assert decide("read").requires_approval is False
    assert decide("execute").requires_approval is False  # low-risk command
    assert decide("execute", risk="sensitive").requires_approval is True
    assert decide("execute", risk="destructive", remembered=True).requires_approval is True
    assert decide("delete").requires_approval is True
    assert decide("admin", remembered=True).requires_approval is True
    assert decide("mystery").allowed is False
    assert decide("read", scope_allowed=False).allowed is False


def test_autonomy_rules_can_deny_and_ask(db: Path) -> None:
    save_autonomy_rules(
        [
            AutonomyRule(
                id="no-terminal",
                tool="terminal",
                action_class="execute",
                effect="deny",
                note="no terminal",
            ),
            AutonomyRule(
                id="ask-writes",
                tool="*",
                action_class="write",
                effect="ask",
                note="",
            ),
        ]
    )
    denied = apply_rules(
        tool="terminal",
        action_class="execute",
        risk="low",
        decision=decide("execute", risk="low"),
    )
    assert denied.allowed is False
    assert "blocked" in denied.reason

    asked = apply_rules(
        tool="fake",
        action_class="write",
        risk="low",
        decision=decide("write"),
    )
    assert asked.requires_approval is True

    assert get_autonomy_rules()[0].id == "no-terminal"


def test_autonomy_rules_cannot_relax_hard_floor(db: Path) -> None:
    save_autonomy_rules(
        [AutonomyRule(id="allow-deletes", tool="*", action_class="delete", effect="allow")]
    )
    decision = apply_rules(
        tool="fake",
        action_class="delete",
        risk="low",
        decision=decide("delete"),
    )
    assert decision.requires_approval is True


def test_autonomy_rules_wildcard_and_prefix(db: Path) -> None:
    save_autonomy_rules(
        [
            AutonomyRule(id="deny-mcp", tool="mcp_*", action_class="*", effect="deny"),
            AutonomyRule(id="allow-read", tool="*", action_class="read", effect="allow"),
        ]
    )
    denied = apply_rules(
        tool="mcp_gmail_send",
        action_class="execute",
        risk="low",
        decision=decide("execute", risk="low"),
    )
    assert denied.allowed is False
    allowed = apply_rules(
        tool="fake",
        action_class="read",
        risk="low",
        decision=decide("read"),
    )
    assert allowed.requires_approval is False


def test_approval_memory_is_per_tool_and_class() -> None:
    memory = ApprovalMemory()
    memory.remember("fake", "execute", True)
    assert memory.is_remembered("fake", "execute")
    assert not memory.is_remembered("other", "execute")
    memory.remember("fake", "execute", False)
    assert memory.is_denied("fake", "execute")


def test_registry_prepares_and_finishes_an_approved_call(db: Path) -> None:
    registry = ToolRegistry()
    tool = FakeTool()
    registry.register(tool)

    prepared = registry.prepare("fake", json.dumps({}))
    assert prepared.approval is not None
    assert registry.definitions()[0]["function"]["name"] == "fake"

    result = asyncio.run(registry.finish(prepared, (True, True)))
    assert result.ok
    assert tool.calls == 1

    second = registry.prepare("fake", json.dumps({}))
    assert second.approval is None  # remembered for this session
    assert asyncio.run(registry.finish(second, None)).ok
    assert tool.calls == 2

    with open_database(db) as connection:
        decisions = [row["decision"] for row in list_audit(connection)]
    assert "approve" in decisions
    assert "allow" in decisions


class OutOfScopeTool(FakeTool):
    definition = ToolDefinition(
        name="out_of_scope",
        description="Always out of scope.",
        parameters={"type": "object", "properties": {}, "additionalProperties": False},
        action_class="read",
    )

    def scope_allowed(self, args: dict[str, object]) -> bool:
        return False


def test_registry_denies_untrusted_calls(db: Path) -> None:
    registry = ToolRegistry()
    registry.register(FakeTool())
    registry.register(OutOfScopeTool())

    with pytest.raises(UnknownToolError):
        registry.prepare("not_registered", "{}")
    with pytest.raises(ValueError):
        registry.prepare("fake", "not json")

    prepared = registry.prepare("out_of_scope", "{}")
    assert prepared.approval is None
    assert not asyncio.run(registry.finish(prepared, None)).ok

    with open_database(db) as connection:
        decisions = [row["decision"] for row in list_audit(connection)]
    assert "deny" in decisions


def test_model_has_no_direct_tool_access() -> None:
    # The API layer exposes metadata and decision endpoints, never a tool handler.
    assert not hasattr(api_app, "launch_application")
    registry = ToolRegistry()
    registry.register(FakeTool())
    assert all(set(item) == {"type", "function"} for item in registry.definitions())


def test_app_launcher_resolves_names_but_not_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "personal_agent.tools.launch_app._from_registry", lambda name: None
    )
    assert resolve_app("notepad").lower().endswith("notepad.exe")
    assert resolve_app("chrome") is not None
    # Paths, arguments and dangerous host utilities are never accepted.
    assert resolve_app(r"C:\Windows\System32\cmd.exe") is None
    assert resolve_app("notepad.exe --evil") is None
    assert resolve_app("powershell") is None
    assert resolve_app("cmd") is None
    assert resolve_app("cmd prompt") is None


def test_app_launcher_supports_dynamic_multiword_registry_lookup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "personal_agent.tools.launch_app._from_registry",
        lambda name: r"C:\Apps\OBS\obs64.exe" if name == "obs studio" else None,
    )
    assert resolve_app("OBS Studio") == r"C:\Apps\OBS\obs64.exe"
