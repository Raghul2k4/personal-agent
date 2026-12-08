"""The generated capability manifest must match the live registry, not prose."""

from __future__ import annotations

from pathlib import Path

import pytest

from personal_agent.capabilities import (
    action_classes,
    capability_manifest,
    model_manifest,
    tool_manifest,
)
from personal_agent.preferences import (
    VISION_MODEL,
    LocalModelSettings,
    save_local_model,
)
from personal_agent.storage import database
from personal_agent.tools.base import ToolDefinition


@pytest.fixture(autouse=True)
def fresh_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_DB_PATH", str(tmp_path / "agent.db"))
    database.initialize()


def _definition(name: str, description: str = "Does a thing.") -> dict[str, object]:
    return {
        "type": "function",
        "function": {"name": name, "description": description, "parameters": {}},
    }


def test_tool_manifest_lists_every_tool_with_class() -> None:
    enabled = [_definition("read_file"), _definition("send_mail")]
    manifest = tool_manifest(
        enabled,
        {"read_file", "send_mail"},
        {"read_file": "read", "send_mail": "send"},
    )
    assert "`read_file` [read]" in manifest
    assert "`send_mail` [send]" in manifest
    assert not any(
        "not offered this turn" in line
        for line in manifest.splitlines()
        if line.startswith("- ")
    )


def test_tool_manifest_without_offered_marks_nothing_trimmed() -> None:
    manifest = tool_manifest([_definition("read_file")], None, {"read_file": "read"})
    assert "not offered this turn" not in "\n".join(
        line for line in manifest.splitlines() if line.startswith("- ")
    )


def test_tool_manifest_marks_tools_absent_from_this_request() -> None:
    enabled = [_definition("read_file"), _definition("calendar_create_event")]
    manifest = tool_manifest(enabled, {"read_file"}, {"read_file": "read"})
    calendar_line = next(
        line for line in manifest.splitlines() if "calendar_create_event" in line
    )
    assert "not offered this turn" in calendar_line
    read_line = next(line for line in manifest.splitlines() if "`read_file`" in line)
    assert "not offered this turn" not in read_line


def test_tool_manifest_never_invents_tools_when_none_enabled() -> None:
    manifest = tool_manifest([], set(), {})
    assert "No tools are enabled" in manifest
    assert "do not claim to have run anything" in manifest
    assert "`" not in manifest.split("## Tools enabled for you")[1].split("No tools")[0]


def test_action_classes_skips_unknown_names_and_tools() -> None:
    enabled = [_definition("read_file"), _definition("mystery_tool")]
    assert action_classes(enabled, {"read_file": "read"}) == {"read_file": "read"}


def test_model_manifest_reports_vision_stt_and_tts() -> None:
    manifest = model_manifest()
    assert "runtime:" in manifest
    assert VISION_MODEL in manifest
    assert "screen_capture" in manifest
    assert "faster-whisper" in manifest
    assert "speech output (TTS):" in manifest
    assert "Paid cloud models:" in manifest
    assert "Reasoning:" in manifest


def test_model_manifest_is_honest_about_unwired_local_vision() -> None:
    save_local_model(
        LocalModelSettings(
            enabled=True,
            mode="hybrid",
            workloads={
                "conversation": "local",
                "planning": "cloud",
                "coding": "local",
                "vision": "local",
            },
            vision="moondream:1.8b",
        )
    )
    manifest = model_manifest()
    assert "moondream:1.8b" in manifest
    assert "not wired to" in manifest


def test_capability_manifest_combines_tools_and_models() -> None:
    manifest = capability_manifest(
        [_definition("run_terminal")], {"run_terminal"}, {"run_terminal": "execute"}
    )
    assert "`run_terminal` [execute]" in manifest
    assert "## Models and speech configured now" in manifest


def test_tool_definition_action_class_is_declared() -> None:
    """The manifest reads classes from the registry, so they must exist."""
    definition = ToolDefinition(
        name="example", description="x", parameters={}, action_class="read"
    )
    assert definition.action_class == "read"
