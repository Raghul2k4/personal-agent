"""Schema definitions and a reversible initial migration.

Conversation history lives in `conversations`/`messages`. Structured memory will
be a separate store in Slice 8; raw history must never be written there.
"""

from __future__ import annotations

INITIAL_UP = """
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT 'New conversation',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_conversation
    ON messages(conversation_id, id);
"""

INITIAL_DOWN = """
DROP INDEX IF EXISTS idx_messages_conversation;
DROP TABLE IF EXISTS messages;
DROP TABLE IF EXISTS conversations;
"""

MIGRATIONS: tuple[tuple[str, str, str], ...] = (
    ("001_initial", INITIAL_UP, INITIAL_DOWN),
)
