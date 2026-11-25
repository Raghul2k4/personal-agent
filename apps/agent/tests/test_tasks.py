"""Slice 6 tests: persisted task state, steps, and cancellation."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from personal_agent.api.app import create_app
from personal_agent.storage.database import initialize, open_database
from personal_agent.storage.tasks import (
    add_step,
    create_task,
    get_steps,
    get_task,
    list_tasks,
    set_step_status,
    set_task_status,
)


@pytest.fixture()
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "agent.db"
    monkeypatch.setenv("AGENT_DB_PATH", str(path))
    monkeypatch.setenv("PERSONAL_AGENT_SESSION_TOKEN", "task-token")
    monkeypatch.setenv("AGENT_PROVIDER", "mock")
    initialize(path)
    return path


def _auth() -> dict[str, str]:
    return {"Authorization": "Bearer task-token"}


def test_task_and_steps_round_trip(db: Path) -> None:
    task = create_task("do something")
    with open_database() as connection:
        step = add_step(connection, task.id, "first step")
        set_step_status(connection, step.id, "succeeded", "done")
        set_task_status(connection, task.id, "succeeded", "all done")

    with open_database() as connection:
        stored = get_task(connection, task.id)
        steps = get_steps(connection, task.id)
        listed = list_tasks(connection)

    assert stored is not None and stored.status == "succeeded"
    assert stored.result == "all done"
    assert [item.status for item in steps] == ["succeeded"]
    assert [item.id for item in listed] == [task.id]


def test_task_endpoints_expose_steps(db: Path) -> None:
    client = TestClient(create_app())
    with client.stream(
        "POST",
        "/chat/stream",
        headers=_auth(),
        json={"message": "hello"},
    ) as response:
        lines = [line for line in response.iter_lines() if line.startswith("data:")]
    events = [json.loads(line.removeprefix("data:")) for line in lines]
    task_id = next(item["taskId"] for item in events if item["type"] == "task-started")

    listed = client.get("/tasks", headers=_auth()).json()
    detail = client.get(f"/tasks/{task_id}", headers=_auth()).json()

    assert any(item["id"] == task_id for item in listed)
    assert detail["status"] == "succeeded"
    assert [step["title"] for step in detail["steps"]] == [
        "Prepare request",
        "Call model",
        "Persist reply",
    ]


def test_cancel_marks_task_cancelled(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Force the stream to use a known task so it can be cancelled before start.
    from personal_agent.api import streaming
    from personal_agent.runtime import cancellations

    task = create_task("cancel me")
    monkeypatch.setattr(streaming, "create_task", lambda *args, **kwargs: task)
    cancellations.cancel(task.id)

    client = TestClient(create_app())
    with client.stream(
        "POST",
        "/chat/stream",
        headers=_auth(),
        json={"message": "hello"},
    ) as response:
        lines = [line for line in response.iter_lines() if line.startswith("data:")]

    types = [json.loads(line.removeprefix("data:"))["type"] for line in lines]
    assert "task-cancelled" in types
    assert types.index("task-cancelled") < types.index("done")

    stored = client.get(f"/tasks/{task.id}", headers=_auth()).json()
    assert stored["status"] == "cancelled"
    cancellations.clear(task.id)
