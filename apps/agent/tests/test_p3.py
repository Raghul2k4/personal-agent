"""P3 scheduling rules, file roots and tool risk tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from personal_agent.calendar.scheduling import build_plan
from personal_agent.preferences import (
    SchedulingSettings,
    get_allowed_roots,
    get_scheduling,
    save_allowed_roots,
    save_scheduling,
)
from personal_agent.security import scopes
from personal_agent.storage import database
from personal_agent.tools.planner import ApplyScheduleTool, PlanScheduleTool


@pytest.fixture(autouse=True)
def fresh_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_DB_PATH", str(tmp_path / "agent.db"))
    database.initialize()


def test_scheduling_settings_roundtrip() -> None:
    assert get_scheduling().mode == "suggest"
    save_scheduling(
        SchedulingSettings(
            mode="controlled",
            work_start="10:00",
            work_end="16:00",
            max_daily_hours=4.0,
            protected_blocks="13:00-14:00",
            allow_moving_meetings=True,
        )
    )
    loaded = get_scheduling()
    assert loaded.mode == "controlled"
    assert loaded.max_daily_hours == 4.0


def test_plan_respects_protected_blocks_and_max_hours() -> None:
    settings = SchedulingSettings(
        mode="controlled",
        work_start="09:00",
        work_end="17:00",
        max_daily_hours=2.0,
        protected_blocks="10:00-11:00",
    )
    tasks = [
        {"title": "Deep work", "durationMinutes": 60, "priority": 2},
        {"title": "Email", "durationMinutes": 60, "priority": 1},
        {"title": "Overflow", "durationMinutes": 60, "priority": 0},
    ]
    plan = build_plan([], tasks, settings, "2026-12-01")
    assert [block.title for block in plan] == ["Deep work", "Email"]
    assert plan[0].start_at[11:16] == "09:00"
    assert plan[1].start_at[11:16] == "11:00"


def test_roots_default_to_user_folders(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("AGENT_ALLOWED_ROOTS", raising=False)
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    targets = [tmp_path / "Downloads", tmp_path / "Documents", tmp_path / "Desktop"]
    for target in targets:
        target.mkdir()
    roots = scopes.allowed_roots()
    assert all(any(root == target for root in roots) for target in targets)
    assert scopes.is_allowed(targets[0] / "file.txt") is True


def test_roots_can_be_configured(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("AGENT_ALLOWED_ROOTS", raising=False)
    custom = tmp_path / "work"
    custom.mkdir()
    save_allowed_roots([str(custom)])
    assert get_allowed_roots() == [str(custom)]
    assert scopes.is_allowed(custom / "a.txt") is True
    assert scopes.is_allowed(tmp_path / "other" / "b.txt") is False


def test_planner_tool_risk() -> None:
    assert PlanScheduleTool().definition.action_class == "read"
    assert ApplyScheduleTool().risk_for({"events": []}) == "sensitive"
