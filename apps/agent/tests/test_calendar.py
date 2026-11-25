"""Slice 13 tests: scheduling proposals, conflicts, and approval gating."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import personal_agent.runtime as runtime
from personal_agent.api.app import create_app
from personal_agent.calendar.providers import LocalCalendarProvider
from personal_agent.calendar.scheduling import detect_conflicts, parse_schedule
from personal_agent.storage.database import initialize
from personal_agent.tools.calendar import CalendarCreateTool


@pytest.fixture()
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "agent.db"
    monkeypatch.setenv("AGENT_DB_PATH", str(path))
    monkeypatch.setenv("PERSONAL_AGENT_SESSION_TOKEN", "calendar-token")
    monkeypatch.setenv("AGENT_PROVIDER", "mock")
    monkeypatch.setenv("AGENT_CALENDAR_PROVIDER", "local")
    monkeypatch.setattr(runtime, "calendar_mode", "suggest")
    initialize(path)
    return path


def _auth() -> dict[str, str]:
    return {"Authorization": "Bearer calendar-token"}


def test_parse_schedule_extracts_title_and_time() -> None:
    now = datetime(2026, 11, 25, 9, 0)
    proposal = parse_schedule("Schedule team sync tomorrow at 3pm", now)
    assert proposal is not None
    assert proposal.title == "team sync"
    assert proposal.start_at.startswith("2026-11-26T15:00")
    assert proposal.end_at.startswith("2026-11-26T16:00")


def test_unrelated_message_is_not_a_proposal() -> None:
    assert parse_schedule("What time is it?") is None


def test_conflicts_are_detected(db: Path) -> None:
    provider = LocalCalendarProvider()
    event = provider.create_event("Existing", "2026-11-26T15:00:00", "2026-11-26T16:00:00")
    conflicts = detect_conflicts([event], "2026-11-26T15:30:00", "2026-11-26T16:30:00")
    assert conflicts == ("Existing",)


def test_create_tool_always_requires_approval_and_read_only_denies(db: Path) -> None:
    tool = CalendarCreateTool()
    args = {
        "title": "Team sync",
        "start_at": "2026-11-26T15:00:00",
        "end_at": "2026-11-26T16:00:00",
    }
    assert tool.definition.action_class == "send"
    assert tool.scope_allowed(args)

    runtime.calendar_mode = "read-only"
    assert not tool.scope_allowed(args)
    runtime.calendar_mode = "suggest"


def test_calendar_endpoints(db: Path) -> None:
    client = TestClient(create_app())
    headers = _auth()

    assert client.get("/calendar/mode", headers=headers).json() == {"mode": "suggest"}
    changed = client.patch(
        "/calendar/mode", headers=headers, json={"mode": "read-only"}
    )
    assert changed.json() == {"mode": "read-only"}
    assert client.patch(
        "/calendar/mode", headers=headers, json={"mode": "autopilot"}
    ).status_code == 400

    runtime.calendar_mode = "suggest"
    events = client.get("/calendar/events", headers=headers).json()
    assert events == []
