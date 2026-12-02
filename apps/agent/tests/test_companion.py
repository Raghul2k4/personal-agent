"""Phase 7 companion check-ins."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from personal_agent import companion
from personal_agent.automation.store import list_notifications
from personal_agent.preferences import CompanionSettings, save_companion
from personal_agent.security.control import set_control
from personal_agent.storage.database import initialize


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
