"""Slice 7 tests: risk classification and confined PowerShell execution."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

from personal_agent.security.command_risk import classify
from personal_agent.security.permissions import ApprovalMemory
from personal_agent.storage.database import initialize
from personal_agent.tools.registry import ToolRegistry
from personal_agent.tools.terminal import TerminalTool

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="PowerShell is Windows-only")


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("Get-Date", "low"),
        ("Get-ChildItem | Select-Object Name", "low"),
        ("Write-Output hello", "low"),
        ("Set-Content -Path a.txt -Value x", "sensitive"),
        ("Start-Process notepad.exe", "sensitive"),
        ("python script.py", "sensitive"),
        ("Remove-Item -Path a.txt", "destructive"),
        ("del C:\\temp\\a.txt", "destructive"),
        ("Get-Date; Remove-Item a.txt", "destructive"),
        ("Stop-Process -Name foo", "destructive"),
        ("Invoke-Expression 'whatever'", "sensitive"),
        ("powershell -EncodedCommand abc", "destructive"),
        ("SomethingUnknown", "sensitive"),
        ("", "sensitive"),
    ],
)
def test_classifier(command: str, expected: str) -> None:
    assert classify(command) == expected


@pytest.fixture()
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("AGENT_ALLOWED_ROOTS", str(tmp_path))
    monkeypatch.setenv("AGENT_TERMINAL_CWD", str(tmp_path))
    monkeypatch.setenv("AGENT_DB_PATH", str(tmp_path / "agent.db"))
    initialize(Path(tmp_path / "agent.db"))
    return tmp_path


def test_low_risk_command_runs_and_streams_output(workspace: Path) -> None:
    tool = TerminalTool()
    seen: list[str] = []
    result = asyncio.run(
        tool.execute(
            {"command": "Write-Output hello"},
            on_output=seen.append,
        )
    )
    assert result.ok
    assert "hello" in result.message
    assert any("hello" in line for line in seen)


def test_timeout_kills_the_process(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_TERMINAL_TIMEOUT", "1")
    result = asyncio.run(TerminalTool().execute({"command": "Start-Sleep -Seconds 5"}))
    assert not result.ok
    assert "timed out" in result.message


def test_cancellation_stops_the_process(workspace: Path) -> None:
    result = asyncio.run(
        TerminalTool().execute(
            {"command": "Start-Sleep -Seconds 5"},
            should_cancel=lambda: True,
        )
    )
    assert not result.ok
    assert "cancelled" in result.message


def test_working_directory_must_be_in_scope(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool = TerminalTool()
    assert tool.scope_allowed({"command": "Get-Date"})
    assert not tool.scope_allowed(
        {"command": "Get-Date", "working_directory": str(workspace.parent)}
    )


def test_destructive_command_always_requires_approval(workspace: Path) -> None:
    registry = ToolRegistry(memory=ApprovalMemory())
    registry.register(TerminalTool())
    registry.memory.remember("run_terminal", "execute", True)

    low = registry.prepare("run_terminal", json.dumps({"command": "Get-Date"}))
    assert low.risk == "low"
    assert low.approval is None  # remembered for this session

    destructive = registry.prepare(
        "run_terminal", json.dumps({"command": "Remove-Item a.txt"})
    )
    assert destructive.risk == "destructive"
    assert destructive.approval is not None  # remembering does not bypass it
