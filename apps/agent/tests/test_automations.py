"""Slice 14 tests: scheduler ticks, retries, notifications, and endpoints."""

from __future__ import annotations

import asyncio
import types
from datetime import datetime, timedelta
from pathlib import Path

import psutil
import pytest
from fastapi.testclient import TestClient

from personal_agent.api.app import create_app
from personal_agent.automation.engine import AutomationEngine
from personal_agent.automation.store import (
    add_automation,
    add_notification,
    get_automation,
    list_notifications,
    list_runs,
    set_automation,
)
from personal_agent.storage.database import initialize


@pytest.fixture()
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "agent.db"
    monkeypatch.setenv("AGENT_DB_PATH", str(path))
    monkeypatch.setenv("PERSONAL_AGENT_SESSION_TOKEN", "automation-token")
    monkeypatch.setenv("AGENT_PROVIDER", "mock")
    monkeypatch.setenv("AGENT_AUTOMATIONS_ENABLED", "false")
    initialize(path)
    return path


def _auth() -> dict[str, str]:
    return {"Authorization": "Bearer automation-token"}


async def _runner(prompt: str) -> str:
    return f"ran: {prompt}"


def test_interval_automation_runs_and_logs(db: Path) -> None:
    item = add_automation("Hourly check", "interval", "60", "prompt", "status")
    past = (datetime.now() - timedelta(seconds=1)).isoformat()
    set_automation(item.id, next_run_at=past)

    asyncio.run(AutomationEngine(_runner).tick())

    runs = list_runs(item.id)
    assert len(runs) == 1
    assert runs[0].status == "succeeded"
    updated = get_automation(item.id)
    assert updated is not None
    assert updated.status == "idle"
    assert updated.next_run_at is not None


def test_failed_action_retries_then_notifies(db: Path) -> None:
    async def failing(prompt: str) -> str:
        raise RuntimeError("boom")

    item = add_automation("Failing", "once", "0", "prompt", "x", max_retries=1)
    result = asyncio.run(AutomationEngine(failing).run_now(item))

    assert result.startswith("failed:")
    assert len(list_runs(item.id)) == 2
    kinds = [item.kind for item in list_notifications()]
    assert "automation-error" in kinds


def test_paused_automation_is_skipped(db: Path) -> None:
    item = add_automation("Paused", "interval", "60", "notify", "hello")
    set_automation(item.id, enabled=False)
    asyncio.run(AutomationEngine(_runner).tick())
    assert list_runs(item.id) == []


def test_notifications_are_deduplicated(db: Path) -> None:
    first = add_notification("automation", "Check", "all good")
    second = add_notification("automation", "Check", "all good")
    assert first.id == second.id
    assert len(list_notifications()) == 1


def test_automation_endpoints(db: Path) -> None:
    client = TestClient(create_app())
    headers = _auth()

    created = client.post(
        "/automations",
        headers=headers,
        json={
            "name": "Ping",
            "trigger_kind": "interval",
            "trigger_value": "60",
            "action_kind": "notify",
            "action_value": "hello",
        },
    )
    assert created.status_code == 200
    automation_id = created.json()["id"]

    paused = client.patch(
        f"/automations/{automation_id}", headers=headers, json={"enabled": False}
    )
    assert paused.json()["enabled"] is False

    resumed = client.patch(
        f"/automations/{automation_id}", headers=headers, json={"enabled": True}
    )
    assert resumed.json()["enabled"] is True

    manual = client.post(f"/automations/{automation_id}/run", headers=headers)
    assert manual.status_code == 200
    assert len(client.get("/automation-runs", headers=headers).json()) == 1
    assert len(client.get("/notifications", headers=headers).json()) >= 1

    assert client.delete(f"/automations/{automation_id}", headers=headers).status_code == 200


def test_cron_trigger_rules(tmp_path: Path) -> None:
    from datetime import datetime

    from personal_agent.automation.engine import cron_due

    now = datetime(2026, 12, 1, 9, 15)
    assert cron_due("*/15 * * * *", now, None) is True
    assert cron_due("*/15 * * * *", now, "2026-12-01T09:15:10") is False
    assert cron_due("30 9 * * *", now, None) is False
    assert cron_due("15 9 * * *", now, None) is True
    assert cron_due("bad spec", now, None) is False


def test_app_trigger_detects_process(monkeypatch: pytest.MonkeyPatch) -> None:
    from personal_agent.automation.engine import process_running

    fake = types.SimpleNamespace(info={"name": "Notepad.exe"})
    monkeypatch.setattr(psutil, "process_iter", lambda attrs=None: [fake])
    assert process_running("notepad.exe") is True
    assert process_running("chrome.exe") is False


def test_file_trigger_signature(tmp_path: Path) -> None:
    from personal_agent.automation.engine import file_signature

    target = tmp_path / "watch.txt"
    target.write_text("one", encoding="utf-8")
    before = file_signature(str(target))
    target.write_text("a much longer value", encoding="utf-8")
    assert file_signature(str(target)) != before
