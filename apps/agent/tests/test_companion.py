"""Phase 7 companion check-ins + honest daily briefing."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

import personal_agent.companion as companion_mod
from personal_agent import companion
from personal_agent.automation.store import list_notifications
from personal_agent.preferences import CompanionSettings, save_companion
from personal_agent.security.control import set_control
from personal_agent.storage.database import initialize, open_database
from personal_agent.storage.tasks import create_task


@pytest.fixture()
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "agent.db"
    monkeypatch.setenv("AGENT_DB_PATH", str(path))
    initialize(path)
    return path


def _enable(**kwargs: object) -> None:
    save_companion(
        CompanionSettings(checkins_enabled=True, checkin_minutes=15, **kwargs)  # type: ignore[arg-type]
    )


def test_disabled_never_fires(db: Path) -> None:
    assert asyncio.run(companion.run_checkin_once()) is None


def test_paused_never_fires(db: Path) -> None:
    _enable()
    set_control(True, "test")
    try:
        assert asyncio.run(companion.run_checkin_once()) is None
    finally:
        set_control(False)


def test_fires_once_then_waits(db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _enable(proactive_notifications=False)
    seen_prompts: list[str] = []

    async def fake_prompt(prompt: str) -> str:
        seen_prompts.append(prompt)
        return "How's it going?"

    monkeypatch.setattr(companion, "run_prompt", fake_prompt)
    monkeypatch.setattr(companion, "_os_notify", lambda *a: None)

    first = asyncio.run(companion.run_checkin_once())
    assert first is not None
    assert first.kind == companion.CHECKIN_KIND
    assert first.body == "How's it going?"

    second = asyncio.run(companion.run_checkin_once())
    assert second is None  # not due yet

    notifications = list_notifications()
    assert len(notifications) == 1
    assert notifications[0].kind == companion.CHECKIN_KIND
    assert seen_prompts == ["Check in: what should I focus on next?"]


def test_custom_prompt_is_used(db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _enable(proactive_notifications=False, checkin_prompt="Ask about my focus")
    seen: list[str] = []

    async def fake_prompt(prompt: str) -> str:
        seen.append(prompt)
        return "ok"

    monkeypatch.setattr(companion, "run_prompt", fake_prompt)
    monkeypatch.setattr(companion, "_os_notify", lambda *a: None)
    asyncio.run(companion.run_checkin_once())
    assert seen == ["Ask about my focus"]


def test_model_failure_is_honest_and_does_not_raise(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable(proactive_notifications=False)

    async def broken(prompt: str) -> str:
        raise RuntimeError("provider down")

    monkeypatch.setattr(companion, "run_prompt", broken)
    monkeypatch.setattr(companion, "_os_notify", lambda *a: None)
    notification = asyncio.run(companion.run_checkin_once())
    assert notification is not None
    assert "couldn't reach the model" in notification.body


def test_proactive_notifications_toggles_toast(db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    toasts: list[tuple[str, str]] = []

    async def fake_prompt(prompt: str) -> str:
        return "hi"

    monkeypatch.setattr(companion, "run_prompt", fake_prompt)
    monkeypatch.setattr(companion, "_os_notify", lambda title, body: toasts.append((title, body)))

    _enable(proactive_notifications=False)
    asyncio.run(companion.run_checkin_once())
    assert toasts == []


def test_proactive_toast_when_enabled(db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    toasts: list[tuple[str, str]] = []

    async def fake_prompt(prompt: str) -> str:
        return "hi"

    monkeypatch.setattr(companion, "run_prompt", fake_prompt)
    monkeypatch.setattr(companion, "_os_notify", lambda title, body: toasts.append((title, body)))

    _enable(proactive_notifications=True)
    asyncio.run(companion.run_checkin_once())
    assert len(toasts) == 1


# ---- daily briefing -------------------------------------------------------


def test_daily_briefing_uses_only_real_facts_and_no_tools(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    today = companion_mod._now().date().isoformat()

    monkeypatch.setenv("AGENT_CALENDAR_PROVIDER", "local")
    with open_database() as connection:
        create_task("finish the report")
        connection.execute(
            "INSERT INTO calendar_events(id, title, start_at, end_at, source, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                "e1",
                "Team sync",
                today + "T09:00",
                today + "T09:30",
                "local",
                "2026-12-02T00:00:00+00:00",
            ),
        )
        connection.commit()

    captured: list[str] = []

    async def fake_prompt(prompt: str) -> str:
        captured.append(prompt)
        return "- Team sync 09:00\n- finish the report"

    monkeypatch.setattr(companion_mod, "run_prompt", fake_prompt)
    monkeypatch.setattr(companion_mod, "_os_notify", lambda *a: None)
    monkeypatch.setattr(companion_mod, "_recent_memory", lambda *a, **k: [])
    monkeypatch.setattr(
        companion_mod, "get_companion", lambda: CompanionSettings(proactive_notifications=False)
    )

    notification = asyncio.run(companion_mod.run_briefing_once())
    assert notification is not None
    assert notification.kind == companion_mod.BRIEFING_KIND
    assert any(n.kind == companion_mod.BRIEFING_KIND for n in list_notifications())

    # The model only ever sees facts we gathered; no tools are passed.
    assert len(captured) == 1
    assert "Team sync" in captured[0]
    assert "finish the report" in captured[0]
    assert "Never invent" in captured[0]


def test_daily_briefing_is_honest_when_model_fails(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(prompt: str) -> str:
        raise RuntimeError("provider down")

    monkeypatch.setattr(companion_mod, "run_prompt", broken)
    monkeypatch.setattr(companion_mod, "_os_notify", lambda *a: None)
    monkeypatch.setattr(companion_mod, "_today_events", lambda *a, **k: [])
    monkeypatch.setattr(companion_mod, "_open_tasks", lambda: [])
    monkeypatch.setattr(companion_mod, "_recent_memory", lambda *a, **k: [])

    notification = asyncio.run(companion_mod.run_briefing_once())
    assert notification is not None
    assert "couldn't reach the model" in notification.body
    assert "TODAY SCHEDULE: none" in notification.body


def test_daily_briefing_blocked_while_paused(db: Path) -> None:
    set_control(True, "test")
    try:
        assert asyncio.run(companion_mod.run_briefing_once()) is None
    finally:
        set_control(False)
