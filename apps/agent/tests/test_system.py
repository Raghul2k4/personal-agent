"""Slice 9 tests: metric toggles, on-demand collection, and settings endpoints."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from personal_agent.api.app import create_app
from personal_agent.security.monitoring import MonitoringSettings
from personal_agent.storage.database import initialize
from personal_agent.tools.system import SystemStatusTool


@pytest.fixture()
def fake_psutil(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    calls: list[str] = []

    def cpu_percent(interval: float = 0) -> float:
        calls.append("cpu")
        return 12.5

    def virtual_memory() -> object:
        calls.append("memory")
        return SimpleNamespace(percent=40.0, used=1024 * 1024 * 100, total=1024 * 1024 * 1000)

    def disk_usage(_path: str) -> object:
        calls.append("disk")
        return SimpleNamespace(percent=30.0, used=10 * 1024**3, total=100 * 1024**3)

    def sensors_battery() -> object:
        calls.append("battery")
        return SimpleNamespace(percent=80.0)

    def net_io_counters() -> object:
        calls.append("network")
        return SimpleNamespace(bytes_sent=2048, bytes_recv=4096)

    fake = SimpleNamespace(
        calls=calls,
        cpu_percent=cpu_percent,
        virtual_memory=virtual_memory,
        disk_usage=disk_usage,
        sensors_battery=sensors_battery,
        net_io_counters=net_io_counters,
    )
    monkeypatch.setattr("personal_agent.tools.system.psutil", fake)
    return fake


@pytest.fixture()
def settings(monkeypatch: pytest.MonkeyPatch) -> MonitoringSettings:
    fresh = MonitoringSettings()
    monkeypatch.setattr("personal_agent.runtime.monitoring", fresh)
    return fresh


@pytest.fixture()
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "agent.db"
    monkeypatch.setenv("AGENT_DB_PATH", str(path))
    monkeypatch.setenv("PERSONAL_AGENT_SESSION_TOKEN", "system-token")
    monkeypatch.setenv("AGENT_PROVIDER", "mock")
    initialize(path)
    return path


def test_no_collection_happens_on_import(
    fake_psutil: SimpleNamespace, settings: MonitoringSettings
) -> None:
    assert fake_psutil.calls == []


def test_defaults_collect_only_enabled_metrics(
    fake_psutil: SimpleNamespace, settings: MonitoringSettings
) -> None:
    tool = SystemStatusTool()
    result = asyncio.run(tool.execute({}))
    assert result.ok
    assert "CPU:" in result.message
    assert "Memory:" in result.message
    assert "Disk:" in result.message
    assert "Battery:" not in result.message
    assert "Network:" not in result.message
    assert fake_psutil.calls == ["cpu", "memory", "disk"]


def test_disabled_metric_is_not_collected(
    fake_psutil: SimpleNamespace, settings: MonitoringSettings
) -> None:
    tool = SystemStatusTool()
    assert not tool.scope_allowed({"metrics": ["battery"]})
    settings.enable("battery")
    assert tool.scope_allowed({"metrics": ["battery"]})
    result = asyncio.run(tool.execute({"metrics": ["battery"]}))
    assert "Battery: 80.0%" in result.message
    assert fake_psutil.calls == ["battery"]


def test_network_is_off_until_enabled(
    fake_psutil: SimpleNamespace, settings: MonitoringSettings
) -> None:
    tool = SystemStatusTool()
    assert not tool.scope_allowed({"metrics": ["network"]})
    settings.disable("cpu")
    assert not tool.scope_allowed({"metrics": ["cpu"]})


def test_monitoring_endpoints(db: Path) -> None:
    client = TestClient(create_app())
    headers = {"Authorization": "Bearer system-token"}

    initial = client.get("/monitoring", headers=headers).json()
    assert initial["cpu"] is True and initial["network"] is False

    updated = client.patch("/monitoring", headers=headers, json={"network": True, "cpu": False})
    assert updated.status_code == 200
    assert updated.json()["network"] is True
    assert updated.json()["cpu"] is False

    rejected = client.patch("/monitoring", headers=headers, json={"camera": True})
    assert rejected.status_code == 400
