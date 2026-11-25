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

TOOLS_UP = """
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tool TEXT NOT NULL,
    action_class TEXT NOT NULL,
    decision TEXT NOT NULL,
    resource TEXT,
    detail TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY,
    tool TEXT NOT NULL,
    action_class TEXT NOT NULL,
    args_json TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    resolved_at TEXT
);
"""

TOOLS_DOWN = """
DROP TABLE IF EXISTS approvals;
DROP TABLE IF EXISTS audit_log;
"""

TASKS_UP = """
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    description TEXT NOT NULL,
    status TEXT NOT NULL,
    mode TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    result TEXT
);

CREATE TABLE IF NOT EXISTS task_steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    status TEXT NOT NULL,
    detail TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_task_steps_task ON task_steps(task_id, id);
"""

TASKS_DOWN = """
DROP INDEX IF EXISTS idx_task_steps_task;
DROP TABLE IF EXISTS task_steps;
DROP TABLE IF EXISTS tasks;
"""

MEMORIES_UP = """
CREATE TABLE IF NOT EXISTS memories (
    id TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    content TEXT NOT NULL,
    embedding TEXT NOT NULL,
    source TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    expires_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_memories_category ON memories(category);
"""

MEMORIES_DOWN = """
DROP INDEX IF EXISTS idx_memories_category;
DROP TABLE IF EXISTS memories;
"""

MIGRATIONS: tuple[tuple[str, str, str], ...] = (
    ("001_initial", INITIAL_UP, INITIAL_DOWN),
    ("002_tools", TOOLS_UP, TOOLS_DOWN),
    ("003_tasks", TASKS_UP, TASKS_DOWN),
    ("004_memories", MEMORIES_UP, MEMORIES_DOWN),
)
