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

MCP_UP = """
CREATE TABLE IF NOT EXISTS mcp_servers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    command TEXT NOT NULL,
    args_json TEXT NOT NULL,
    cwd TEXT,
    status TEXT NOT NULL,
    last_error TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mcp_tools (
    id TEXT PRIMARY KEY,
    server_id TEXT NOT NULL REFERENCES mcp_servers(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    external_name TEXT NOT NULL,
    description TEXT,
    schema_json TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    UNIQUE(server_id, name)
);
"""

MCP_DOWN = """
DROP TABLE IF EXISTS mcp_tools;
DROP TABLE IF EXISTS mcp_servers;
"""

CALENDAR_UP = """
CREATE TABLE IF NOT EXISTS calendar_events (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    start_at TEXT NOT NULL,
    end_at TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'local',
    created_at TEXT NOT NULL
);
"""

CALENDAR_DOWN = """
DROP TABLE IF EXISTS calendar_events;
"""

AUTOMATIONS_UP = """
CREATE TABLE IF NOT EXISTS automations (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    trigger_kind TEXT NOT NULL,
    trigger_value TEXT NOT NULL,
    action_kind TEXT NOT NULL,
    action_value TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'idle',
    next_run_at TEXT,
    last_run_at TEXT,
    max_retries INTEGER NOT NULL DEFAULT 2,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS automation_runs (
    id TEXT PRIMARY KEY,
    automation_id TEXT NOT NULL REFERENCES automations(id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    attempt INTEGER NOT NULL DEFAULT 0,
    result TEXT,
    error TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS notifications (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    dedupe_key TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_notifications_dedupe ON notifications(dedupe_key, created_at);
"""

AUTOMATIONS_DOWN = """
DROP INDEX IF EXISTS idx_notifications_dedupe;
DROP TABLE IF EXISTS notifications;
DROP TABLE IF EXISTS automation_runs;
DROP TABLE IF EXISTS automations;
"""

MOBILE_UP = """
CREATE TABLE IF NOT EXISTS mobile_devices (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    token TEXT NOT NULL UNIQUE,
    paired_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mobile_tasks (
    id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL REFERENCES mobile_devices(id) ON DELETE CASCADE,
    message TEXT NOT NULL,
    status TEXT NOT NULL,
    result TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT
);
"""

MOBILE_DOWN = """
DROP TABLE IF EXISTS mobile_tasks;
DROP TABLE IF EXISTS mobile_devices;
"""

CONNECTORS_UP = """
CREATE TABLE IF NOT EXISTS connector_settings (
    name TEXT PRIMARY KEY,
    config_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""

CONNECTORS_DOWN = """
DROP TABLE IF EXISTS connector_settings;
"""

SUMMARIES_UP = """
CREATE TABLE IF NOT EXISTS conversation_summaries (
    conversation_id TEXT PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
    summary TEXT NOT NULL,
    up_to_message_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""

SUMMARIES_DOWN = """
DROP TABLE IF EXISTS conversation_summaries;
"""

PREFERENCES_UP = """
CREATE TABLE IF NOT EXISTS agent_preferences (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""

PREFERENCES_DOWN = """
DROP TABLE IF EXISTS agent_preferences;
"""

CHECKPOINTS_UP = """
CREATE TABLE IF NOT EXISTS graph_checkpoints (
    task_id TEXT PRIMARY KEY,
    state_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""

CHECKPOINTS_DOWN = """
DROP TABLE IF EXISTS graph_checkpoints;
"""

MCP_TRANSPORT_DOWN = """
CREATE TABLE mcp_servers_old (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    command TEXT NOT NULL,
    args_json TEXT NOT NULL,
    cwd TEXT,
    status TEXT NOT NULL,
    last_error TEXT,
    created_at TEXT NOT NULL
);
INSERT INTO mcp_servers_old SELECT id, name, command, args_json, cwd, status,
    last_error, created_at FROM mcp_servers;
DROP TABLE mcp_servers;
ALTER TABLE mcp_servers_old RENAME TO mcp_servers;
"""

MCP_PERMISSION_DOWN = """
CREATE TABLE mcp_tools_old (
    id TEXT PRIMARY KEY,
    server_id TEXT NOT NULL REFERENCES mcp_servers(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    external_name TEXT NOT NULL,
    description TEXT,
    schema_json TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    UNIQUE(server_id, name)
);
INSERT INTO mcp_tools_old SELECT id, server_id, name, external_name, description,
    schema_json, enabled FROM mcp_tools;
DROP TABLE mcp_tools;
ALTER TABLE mcp_tools_old RENAME TO mcp_tools;
"""

MCP_AUTH_DOWN = """
CREATE TABLE mcp_servers_old (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    command TEXT NOT NULL,
    args_json TEXT NOT NULL,
    cwd TEXT,
    status TEXT NOT NULL,
    last_error TEXT,
    created_at TEXT NOT NULL,
    transport TEXT NOT NULL DEFAULT 'stdio',
    url TEXT,
    auth_key_id TEXT,
    last_connected_at TEXT,
    tool_count INTEGER NOT NULL DEFAULT 0
);
INSERT INTO mcp_servers_old SELECT id, name, command, args_json, cwd, status,
    last_error, created_at, transport, url, auth_key_id, last_connected_at,
    tool_count FROM mcp_servers;
DROP TABLE mcp_servers;
ALTER TABLE mcp_servers_old RENAME TO mcp_servers;
"""

AUDIT_CHAIN_DOWN = """
CREATE TABLE audit_log_old (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tool TEXT NOT NULL,
    action_class TEXT NOT NULL,
    decision TEXT NOT NULL,
    resource TEXT,
    detail TEXT,
    created_at TEXT NOT NULL
);
INSERT INTO audit_log_old(id, tool, action_class, decision, resource, detail, created_at)
    SELECT id, tool, action_class, decision, resource, detail, created_at FROM audit_log;
DROP TABLE audit_log;
ALTER TABLE audit_log_old RENAME TO audit_log;
"""

MIGRATIONS: tuple[tuple[str, str, str], ...] = (
    ("001_initial", INITIAL_UP, INITIAL_DOWN),
    ("002_tools", TOOLS_UP, TOOLS_DOWN),
    ("003_tasks", TASKS_UP, TASKS_DOWN),
    ("004_memories", MEMORIES_UP, MEMORIES_DOWN),
    ("005_mcp", MCP_UP, MCP_DOWN),
    ("006_calendar", CALENDAR_UP, CALENDAR_DOWN),
    ("007_automations", AUTOMATIONS_UP, AUTOMATIONS_DOWN),
    ("008_mobile", MOBILE_UP, MOBILE_DOWN),
    ("009_connectors", CONNECTORS_UP, CONNECTORS_DOWN),
    ("010_summaries", SUMMARIES_UP, SUMMARIES_DOWN),
    ("011_preferences", PREFERENCES_UP, PREFERENCES_DOWN),
    ("012_checkpoints", CHECKPOINTS_UP, CHECKPOINTS_DOWN),
    (
        "013_mcp_transport",
        """
        ALTER TABLE mcp_servers ADD COLUMN transport TEXT NOT NULL DEFAULT 'stdio';
        ALTER TABLE mcp_servers ADD COLUMN url TEXT;
        ALTER TABLE mcp_servers ADD COLUMN auth_key_id TEXT;
        ALTER TABLE mcp_servers ADD COLUMN last_connected_at TEXT;
        ALTER TABLE mcp_servers ADD COLUMN tool_count INTEGER NOT NULL DEFAULT 0;
        """,
        MCP_TRANSPORT_DOWN,
    ),
    (
        "014_mcp_tool_permission",
        "ALTER TABLE mcp_tools ADD COLUMN permission TEXT NOT NULL DEFAULT 'execute';",
        MCP_PERMISSION_DOWN,
    ),
    (
        "015_mcp_auth_mode",
        "ALTER TABLE mcp_servers ADD COLUMN auth_mode TEXT NOT NULL DEFAULT 'bearer';",
        MCP_AUTH_DOWN,
    ),
    (
        "016_audit_chain",
        "ALTER TABLE audit_log ADD COLUMN prev_hash TEXT NOT NULL DEFAULT '';\n"
        "ALTER TABLE audit_log ADD COLUMN entry_hash TEXT NOT NULL DEFAULT '';",
        AUDIT_CHAIN_DOWN,
    ),
    (
        "017_jobs",
        """
        CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY,
            goal TEXT NOT NULL,
            workspace TEXT NOT NULL,
            status TEXT NOT NULL,
            template TEXT NOT NULL DEFAULT '',
            steps_json TEXT NOT NULL DEFAULT '[]',
            max_steps INTEGER NOT NULL DEFAULT 12,
            deadline_minutes INTEGER NOT NULL DEFAULT 60,
            detail TEXT NOT NULL DEFAULT '',
            report_path TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            started_at TEXT,
            finished_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status, created_at);
        """,
        """
        DROP INDEX IF EXISTS idx_jobs_status;
        DROP TABLE IF EXISTS jobs;
        """,
    ),
)
