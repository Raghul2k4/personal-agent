"""Persistence for automations, runs, and notifications."""

from __future__ import annotations

import hashlib
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from personal_agent.storage.database import open_database

DEDUPE_WINDOW_SECONDS = 60

VALID_TRIGGER_KINDS = {"interval", "once", "cron", "file", "app"}
VALID_ACTION_KINDS  = {"notify", "os_notify", "tool", "prompt"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class Automation:
    id: str
    name: str
    trigger_kind: str
    trigger_value: str
    action_kind: str
    action_value: str
    enabled: bool
    status: str
    next_run_at: str | None
    last_run_at: str | None
    max_retries: int
    created_at: str


@dataclass(frozen=True)
class AutomationRun:
    id: str
    automation_id: str
    status: str
    attempt: int
    result: str | None
    error: str | None
    started_at: str
    finished_at: str | None


@dataclass(frozen=True)
class Notification:
    id: str
    kind: str
    title: str
    body: str
    dedupe_key: str
    created_at: str


def _automation(row: sqlite3.Row) -> Automation:
    return Automation(
        row["id"], row["name"], row["trigger_kind"], row["trigger_value"],
        row["action_kind"], row["action_value"], bool(row["enabled"]), row["status"],
        row["next_run_at"], row["last_run_at"], row["max_retries"], row["created_at"],
    )


def add_automation(
    name: str,
    trigger_kind: str,
    trigger_value: str,
    action_kind: str,
    action_value: str,
    max_retries: int = 2,
) -> Automation:
    if trigger_kind not in VALID_TRIGGER_KINDS:
        raise ValueError(f"trigger_kind must be one of {sorted(VALID_TRIGGER_KINDS)}")
    if action_kind not in VALID_ACTION_KINDS:
        raise ValueError(f"action_kind must be one of {sorted(VALID_ACTION_KINDS)}")
    if trigger_kind == "interval":
        try:
            if int(trigger_value) < 1:
                raise ValueError("interval must be at least 1 second")
        except (TypeError, ValueError) as exc:
            raise ValueError(f"interval trigger_value must be an integer: {exc}") from exc

    item = Automation(
        uuid.uuid4().hex, name, trigger_kind, trigger_value, action_kind,
        action_value, True, "idle", None, None, max_retries, _now(),
    )
    with open_database() as connection:
        connection.execute(
            "INSERT INTO automations(id, name, trigger_kind, trigger_value, action_kind, "
            "action_value, enabled, status, next_run_at, last_run_at, max_retries, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 1, 'idle', NULL, NULL, ?, ?)",
            (item.id, item.name, item.trigger_kind, str(item.trigger_value),
             item.action_kind, item.action_value, item.max_retries, item.created_at),
        )
        connection.commit()
    return item


def list_automations(limit: int = 100) -> list[Automation]:
    with open_database() as connection:
        rows = connection.execute(
            "SELECT * FROM automations ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [_automation(row) for row in rows]


def get_automation(automation_id: str) -> Automation | None:
    with open_database() as connection:
        row = connection.execute(
            "SELECT * FROM automations WHERE id = ?", (automation_id,)
        ).fetchone()
    return _automation(row) if row else None


def set_automation(
    automation_id: str, *, enabled: bool | None = None, status: str | None = None,
    next_run_at: str | None = None,
) -> None:
    fields: list[str] = []
    values: list[object] = []
    if enabled is not None:
        fields.append("enabled = ?")
        values.append(int(enabled))
    if status is not None:
        fields.append("status = ?")
        values.append(status)
    if next_run_at is not None:
        fields.append("next_run_at = ?")
        values.append(next_run_at)
    if not fields:
        return
    values.append(automation_id)
    with open_database() as connection:
        connection.execute(
            f"UPDATE automations SET {', '.join(fields)} WHERE id = ?", values
        )
        connection.commit()


def delete_automation(automation_id: str) -> bool:
    with open_database() as connection:
        cursor = connection.execute(
            "DELETE FROM automations WHERE id = ?", (automation_id,)
        )
        connection.commit()
    return cursor.rowcount > 0


def start_run(automation_id: str, attempt: int) -> AutomationRun:
    item = AutomationRun(
        uuid.uuid4().hex, automation_id, "running", attempt, None, None, _now(), None
    )
    with open_database() as connection:
        connection.execute(
            "INSERT INTO automation_runs(id, automation_id, status, attempt, started_at) "
            "VALUES (?, ?, 'running', ?, ?)",
            (item.id, automation_id, attempt, item.started_at),
        )
        connection.commit()
    return item


def finish_run(
    run_id: str, status: str, result: str | None = None, error: str | None = None
) -> None:
    with open_database() as connection:
        connection.execute(
            "UPDATE automation_runs SET status = ?, result = ?, error = ?, finished_at = ? "
            "WHERE id = ?",
            (status, result, error, _now(), run_id),
        )
        connection.commit()


def list_runs(automation_id: str | None = None, limit: int = 100) -> list[AutomationRun]:
    with open_database() as connection:
        if automation_id:
            rows = connection.execute(
                "SELECT * FROM automation_runs WHERE automation_id = ? "
                "ORDER BY started_at DESC LIMIT ?",
                (automation_id, limit),
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT * FROM automation_runs ORDER BY started_at DESC LIMIT ?", (limit,)
            ).fetchall()
    return [
        AutomationRun(row["id"], row["automation_id"], row["status"], row["attempt"],
                      row["result"], row["error"], row["started_at"], row["finished_at"])
        for row in rows
    ]


def add_notification(
    kind: str, title: str, body: str, dedupe_key: str | None = None
) -> Notification:
    key = dedupe_key or hashlib.sha256(
        f"{kind}|{title}|{body}".encode()
    ).hexdigest()
    now = datetime.now(timezone.utc)
    with open_database() as connection:
        previous = connection.execute(
            "SELECT * FROM notifications WHERE dedupe_key = ? "
            "ORDER BY created_at DESC LIMIT 1",
            (key,),
        ).fetchone()
        if previous is not None:
            try:
                created = datetime.fromisoformat(previous["created_at"])
                if now - created < timedelta(seconds=DEDUPE_WINDOW_SECONDS):
                    return Notification(
                        previous["id"], previous["kind"], previous["title"],
                        previous["body"], previous["dedupe_key"], previous["created_at"],
                    )
            except ValueError:
                pass
        item = Notification(uuid.uuid4().hex, kind, title, body, key, now.isoformat())
        connection.execute(
            "INSERT INTO notifications(id, kind, title, body, dedupe_key, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (item.id, item.kind, item.title, item.body, item.dedupe_key, item.created_at),
        )
        connection.commit()
    return item


def list_notifications(limit: int = 100) -> list[Notification]:
    with open_database() as connection:
        rows = connection.execute(
            "SELECT * FROM notifications ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [
        Notification(row["id"], row["kind"], row["title"], row["body"],
                     row["dedupe_key"], row["created_at"])
        for row in rows
    ]


def delete_notification(notification_id: str) -> bool:
    with open_database() as connection:
        cursor = connection.execute(
            "DELETE FROM notifications WHERE id = ?", (notification_id,)
        )
        connection.commit()
    return cursor.rowcount > 0
