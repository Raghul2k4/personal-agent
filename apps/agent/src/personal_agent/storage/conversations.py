"""Repository for conversations and their raw messages."""

from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class Conversation:
    id: str
    title: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class Message:
    id: int
    conversation_id: str
    role: str
    content: str
    created_at: str


def create_conversation(
    connection: sqlite3.Connection,
    title: str = "New conversation",
    conversation_id: str | None = None,
) -> Conversation:
    """Create and return a conversation."""
    identifier = conversation_id or uuid.uuid4().hex
    now = _now()
    connection.execute(
        "INSERT INTO conversations(id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
        (identifier, title, now, now),
    )
    connection.commit()
    return Conversation(identifier, title, now, now)


def get_conversation(
    connection: sqlite3.Connection, conversation_id: str
) -> Conversation | None:
    """Return a conversation by id, or None when it does not exist."""
    row = connection.execute(
        "SELECT id, title, created_at, updated_at FROM conversations WHERE id = ?",
        (conversation_id,),
    ).fetchone()
    return Conversation(*row) if row else None


def append_message(
    connection: sqlite3.Connection,
    conversation_id: str,
    role: str,
    content: str,
) -> Message:
    """Append one message and touch the conversation."""
    now = _now()
    cursor = connection.execute(
        "INSERT INTO messages(conversation_id, role, content, created_at) "
        "VALUES (?, ?, ?, ?)",
        (conversation_id, role, content, now),
    )
    connection.execute(
        "UPDATE conversations SET updated_at = ? WHERE id = ?", (now, conversation_id)
    )
    connection.commit()
    return Message(cursor.lastrowid, conversation_id, role, content, now)


def list_conversations(
    connection: sqlite3.Connection, limit: int = 50
) -> list[Conversation]:
    """Return conversations ordered by most recently updated."""
    rows = connection.execute(
        "SELECT id, title, created_at, updated_at FROM conversations "
        "ORDER BY updated_at DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [Conversation(*row) for row in rows]


def get_messages(
    connection: sqlite3.Connection, conversation_id: str
) -> list[Message]:
    """Return all messages of a conversation in chronological order."""
    rows = connection.execute(
        "SELECT id, conversation_id, role, content, created_at FROM messages "
        "WHERE conversation_id = ? ORDER BY id",
        (conversation_id,),
    ).fetchall()
    return [Message(*row) for row in rows]
