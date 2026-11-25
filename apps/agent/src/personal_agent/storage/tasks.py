"""Repository for task state and execution steps."""

from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

STATUSES = frozenset({"pending", "running", "succeeded", "failed", "cancelled"})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class Task:
    id: str
    description: str
    status: str
    mode: str
    created_at: str
    updated_at: str
    result: str | None


@dataclass(frozen=True)
class TaskStep:
    id: int
    task_id: str
    title: str
    status: str
    detail: str | None
    created_at: str
    updated_at: str


def create_task(description: str, mode: str = "operator") -> Task:
    """Create a task in `running` state with a fresh id."""
    from .database import open_database

    identifier = uuid.uuid4().hex
    now = _now()
    with open_database() as connection:
        connection.execute(
            "INSERT INTO tasks(id, description, status, mode, created_at, updated_at, result) "
            "VALUES (?, ?, 'running', ?, ?, ?, NULL)",
            (identifier, description, mode, now, now),
        )
        connection.commit()
    return Task(identifier, description, "running", mode, now, now, None)


def set_task_status(
    connection: sqlite3.Connection,
    task_id: str,
    status: str,
    result: str | None = None,
) -> None:
    if status not in STATUSES:
        raise ValueError(f"unknown task status: {status}")
    connection.execute(
        "UPDATE tasks SET status = ?, result = ?, updated_at = ? WHERE id = ?",
        (status, result, _now(), task_id),
    )
    connection.commit()


def add_step(
    connection: sqlite3.Connection,
    task_id: str,
    title: str,
    status: str = "pending",
) -> TaskStep:
    now = _now()
    cursor = connection.execute(
        "INSERT INTO task_steps(task_id, title, status, detail, created_at, updated_at) "
        "VALUES (?, ?, ?, NULL, ?, ?)",
        (task_id, title, status, now, now),
    )
    connection.commit()
    return TaskStep(cursor.lastrowid, task_id, title, status, None, now, now)


def set_step_status(
    connection: sqlite3.Connection,
    step_id: int,
    status: str,
    detail: str | None = None,
) -> None:
    connection.execute(
        "UPDATE task_steps SET status = ?, detail = ?, updated_at = ? WHERE id = ?",
        (status, detail, _now(), step_id),
    )
    connection.commit()


def list_tasks(connection: sqlite3.Connection, limit: int = 50) -> list[Task]:
    rows = connection.execute(
        "SELECT id, description, status, mode, created_at, updated_at, result "
        "FROM tasks ORDER BY created_at DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [Task(*row) for row in rows]


def get_task(connection: sqlite3.Connection, task_id: str) -> Task | None:
    row = connection.execute(
        "SELECT id, description, status, mode, created_at, updated_at, result "
        "FROM tasks WHERE id = ?",
        (task_id,),
    ).fetchone()
    return Task(*row) if row else None


def get_steps(connection: sqlite3.Connection, task_id: str) -> list[TaskStep]:
    rows = connection.execute(
        "SELECT id, task_id, title, status, detail, created_at, updated_at "
        "FROM task_steps WHERE task_id = ? ORDER BY id",
        (task_id,),
    ).fetchall()
    return [TaskStep(*row) for row in rows]
