"""Paired device and remote task persistence."""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from personal_agent.storage.database import open_database


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class MobileDevice:
    id: str
    name: str
    token: str
    paired_at: str
    last_seen_at: str


@dataclass(frozen=True)
class MobileTask:
    id: str
    device_id: str
    message: str
    status: str
    result: str | None
    created_at: str
    finished_at: str | None


def pair_device(code: str, expected_code: str, name: str) -> MobileDevice:
    if code != expected_code:
        raise ValueError("invalid pairing code")
    device = MobileDevice(uuid.uuid4().hex, name or "Mobile", uuid.uuid4().hex, _now(), _now())
    with open_database() as connection:
        connection.execute(
            "INSERT INTO mobile_devices(id, name, token, paired_at, last_seen_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (device.id, device.name, device.token, device.paired_at, device.last_seen_at),
        )
        connection.commit()
    return device


def get_device_by_token(token: str) -> MobileDevice | None:
    with open_database() as connection:
        row = connection.execute(
            "SELECT * FROM mobile_devices WHERE token = ?", (token,)
        ).fetchone()
    if row is None:
        return None
    return MobileDevice(row["id"], row["name"], row["token"], row["paired_at"], row["last_seen_at"])


def list_devices() -> list[MobileDevice]:
    with open_database() as connection:
        rows = connection.execute("SELECT * FROM mobile_devices ORDER BY paired_at").fetchall()
    return [
        MobileDevice(row["id"], row["name"], row["token"], row["paired_at"], row["last_seen_at"])
        for row in rows
    ]


def add_task(device_id: str, message: str) -> MobileTask:
    task = MobileTask(uuid.uuid4().hex, device_id, message, "running", None, _now(), None)
    with open_database() as connection:
        connection.execute(
            "INSERT INTO mobile_tasks(id, device_id, message, status, created_at) "
            "VALUES (?, ?, ?, 'running', ?)",
            (task.id, device_id, message, task.created_at),
        )
        connection.commit()
    return task


def finish_task(task_id: str, result: str, status: str = "succeeded") -> None:
    with open_database() as connection:
        connection.execute(
            "UPDATE mobile_tasks SET status = ?, result = ?, finished_at = ? WHERE id = ?",
            (status, result[:2000], _now(), task_id),
        )
        connection.commit()


def list_tasks(connection: sqlite3.Connection, device_id: str) -> list[MobileTask]:
    rows = connection.execute(
        "SELECT * FROM mobile_tasks WHERE device_id = ? ORDER BY created_at DESC LIMIT 50",
        (device_id,),
    ).fetchall()
    return [
        MobileTask(row["id"], row["device_id"], row["message"], row["status"],
                   row["result"], row["created_at"], row["finished_at"])
        for row in rows
    ]


def list_pending_approvals(connection: sqlite3.Connection) -> list[dict[str, object]]:
    rows = connection.execute(
        "SELECT id, tool, args_json, created_at FROM approvals WHERE status = 'pending'"
    ).fetchall()
    return [
        {
            "id": row["id"],
            "tool": row["tool"],
            "args": json.loads(row["args_json"]),
            "createdAt": row["created_at"],
        }
        for row in rows
    ]
