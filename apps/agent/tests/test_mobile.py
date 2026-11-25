"""Slice 15 tests: pairing, device isolation, and remote tasks."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import personal_agent.runtime as runtime
from personal_agent.api.app import create_app
from personal_agent.security.audit import create_approval, get_approval
from personal_agent.storage.database import initialize


@pytest.fixture()
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "agent.db"
    monkeypatch.setenv("AGENT_DB_PATH", str(path))
    monkeypatch.setenv("PERSONAL_AGENT_SESSION_TOKEN", "mobile-token")
    monkeypatch.setenv("AGENT_PROVIDER", "mock")
    monkeypatch.setenv("AGENT_AUTOMATIONS_ENABLED", "false")
    monkeypatch.setattr(runtime, "pairing_code", "ABC123")
    initialize(path)
    return path


def _auth() -> dict[str, str]:
    return {"Authorization": "Bearer mobile-token"}


def test_pairing_requires_the_code(db: Path) -> None:
    client = TestClient(create_app())
    wrong = client.post("/mobile/pair", json={"code": "WRONG", "name": "Phone"})
    assert wrong.status_code == 401

    good = client.post("/mobile/pair", json={"code": "ABC123", "name": "Phone"})
    assert good.status_code == 200
    assert good.json()["deviceToken"]
    # Code is single-use: it rotates after a successful pair.
    assert client.post("/mobile/pair", json={"code": "ABC123"}).status_code == 401


def test_unpaired_device_cannot_read_state(db: Path) -> None:
    client = TestClient(create_app())
    assert client.get("/mobile/state", params={"device_token": "nope"}).status_code == 401


def test_remote_task_round_trip_and_device_isolation(db: Path) -> None:
    client = TestClient(create_app())
    pair = client.post("/mobile/pair", json={"code": "ABC123", "name": "Phone"}).json()
    token = pair["deviceToken"]

    result = client.post(
        "/mobile/tasks", json={"device_token": token, "message": "hello"}
    )
    assert result.status_code == 200
    assert "echo: hello" in result.json()["reply"]

    state = client.get("/mobile/state", params={"device_token": token}).json()
    assert len(state["tasks"]) == 1
    assert state["tasks"][0]["status"] == "succeeded"

    assert client.get(
        "/mobile/state", params={"device_token": "another-device"}
    ).status_code == 401


def test_approval_can_be_resolved_from_mobile(db: Path) -> None:
    client = TestClient(create_app())
    token = client.post(
        "/mobile/pair", json={"code": "ABC123", "name": "Phone"}
    ).json()["deviceToken"]
    approval = create_approval("launch_application", "execute", {"app": "notepad"})

    response = client.post(
        f"/mobile/approvals/{approval.id}",
        json={"device_token": token, "approved": True, "remember": False},
    )
    assert response.status_code == 200
    assert get_approval(approval.id).status == "approved"
