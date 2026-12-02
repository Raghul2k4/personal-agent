"""SQLite connection lifecycle and migration runner."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .schema import MIGRATIONS

DB_PATH_ENV = "AGENT_DB_PATH"
DEFAULT_DB_PATH = Path(__file__).resolve().parents[3] / "data" / "agent.db"


def db_path() -> Path:
    """Return the configured database path (may be overridden in tests)."""
    return Path(os.environ.get(DB_PATH_ENV, str(DEFAULT_DB_PATH)))


def connect(path: Path | None = None) -> sqlite3.Connection:
    """Open a connection with foreign keys enabled."""
    target = path or db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(target)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


@contextmanager
def open_database(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """Open a connection and always close it."""
    connection = connect(path)
    try:
        yield connection
    finally:
        connection.close()


def initialize(path: Path | None = None) -> None:
    """Apply all pending migrations in order."""
    with open_database(path) as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        applied = {
            row[0] for row in connection.execute("SELECT name FROM schema_migrations")
        }
        for name, up, _down in MIGRATIONS:
            if name not in applied:
                connection.executescript(up)
                connection.execute(
                    "INSERT INTO schema_migrations(name, applied_at) "
                    "VALUES (?, datetime('now'))",
                    (name,),
                )
        connection.commit()
        # Re-chain any audit rows written before hashing existed (or restored
        # without hashes) so the whole log is verifiable.
        from personal_agent.security.audit import backfill_chain

        backfill_chain(connection)
        connection.commit()


def rollback_last(path: Path | None = None) -> str | None:
    """Roll back the most recently applied migration. Returns its name."""
    with open_database(path) as connection:
        row = connection.execute(
            "SELECT name FROM schema_migrations ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        name = str(row[0])
        down = next((down for n, _up, down in MIGRATIONS if n == name), None)
        if down is None:
            raise RuntimeError(f"no rollback script for migration {name}")
        connection.executescript(down)
        connection.execute("DELETE FROM schema_migrations WHERE name = ?", (name,))
        connection.commit()
        return name
