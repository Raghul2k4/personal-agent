"""Rolling conversation summaries used to bound the model's working context."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class ConversationSummaryRecord:
    conversation_id: str
    summary: str
    up_to_message_id: int
    created_at: str
    updated_at: str


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_summary(
    connection: sqlite3.Connection, conversation_id: str
) -> ConversationSummaryRecord | None:
    row = connection.execute(
        "SELECT conversation_id, summary, up_to_message_id, created_at, updated_at "
        "FROM conversation_summaries WHERE conversation_id = ?",
        (conversation_id,),
    ).fetchone()
    return ConversationSummaryRecord(*row) if row else None


def save_summary(
    connection: sqlite3.Connection,
    conversation_id: str,
    summary: str,
    up_to_message_id: int,
) -> ConversationSummaryRecord:
    now = _now()
    connection.execute(
        "INSERT INTO conversation_summaries(conversation_id, summary, "
        "up_to_message_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(conversation_id) DO UPDATE SET summary = excluded.summary, "
        "up_to_message_id = excluded.up_to_message_id, updated_at = excluded.updated_at",
        (conversation_id, summary.strip(), up_to_message_id, now, now),
    )
    connection.commit()
    return ConversationSummaryRecord(conversation_id, summary, up_to_message_id, now, now)
