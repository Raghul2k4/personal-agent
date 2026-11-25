"""Local calendar event store used by the default provider."""

from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from personal_agent.storage.database import open_database


@dataclass(frozen=True)
class CalendarEvent:
    id: str
    title: str
    start_at: str
    end_at: str
    source: str
    created_at: str


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def add_event(
    title: str, start_at: str, end_at: str, source: str = "local"
) -> CalendarEvent:
    event = CalendarEvent(uuid.uuid4().hex, title, start_at, end_at, source, _now())
    with open_database() as connection:
        connection.execute(
            "INSERT INTO calendar_events(id, title, start_at, end_at, source, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (event.id, event.title, event.start_at, event.end_at, event.source, event.created_at),
        )
        connection.commit()
    return event


def list_events(connection: sqlite3.Connection, limit: int = 100) -> list[CalendarEvent]:
    rows = connection.execute(
        "SELECT id, title, start_at, end_at, source, created_at "
        "FROM calendar_events ORDER BY start_at LIMIT ?",
        (limit,),
    ).fetchall()
    return [CalendarEvent(*row) for row in rows]
