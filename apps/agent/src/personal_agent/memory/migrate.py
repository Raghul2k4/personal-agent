"""One-time migration of legacy database-only memories into Markdown truth.

Rows created before MEM-0 have no file. Migration creates one file per row,
preserving id, content, category, source, timestamps and expiry. Existing files
are never overwritten, so repeated runs are safe.
"""

from __future__ import annotations

import re
from datetime import datetime

from personal_agent.storage.database import open_database

from . import files_store
from . import index as memory_index

_MIGRATED_PROVENANCE = "migrated-from-database"


def _safe_stamp(value: object) -> str:
    if isinstance(value, str):
        try:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
            return value
        except ValueError:
            pass
    return files_store.now()


def _safe_category(value: object) -> str:
    if not isinstance(value, str):
        return "general"
    cleaned = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    if not cleaned or not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", cleaned):
        return "general"
    return cleaned


def migrate_database_memories() -> int:
    """Create files for any `memories` row that has no file yet.

    Returns the number of rows migrated. The database rows are left in place —
    they are a cache that `rebuild_from_files()` can recreate.
    """
    with open_database() as connection:
        rows = connection.execute(
            "SELECT id, category, content, source, created_at, updated_at, expires_at "
            "FROM memories"
        ).fetchall()
    migrated = 0
    for row in rows:
        identifier = str(row["id"])
        if files_store.get(identifier) is not None:
            continue
        created = _safe_stamp(row["created_at"])
        expires = row["expires_at"]
        if expires is not None and not isinstance(expires, str):
            expires = None
        try:
            record = files_store.MemoryFile(
                id=identifier,
                category=_safe_category(row["category"]),
                content=str(row["content"]),
                source=str(row["source"] or "user"),
                created_at=created,
                updated_at=_safe_stamp(row["updated_at"]),
                expires_at=expires,
                valid_from=created,
                invalid_at=None,
                superseded_by=None,
                provenance=_MIGRATED_PROVENANCE,
                weight=1.0,
                links=(),
            )
            files_store.write(record)
        except (files_store.MemoryFileError, OSError):
            continue
        migrated += 1
    if migrated:
        memory_index.sync()
    return migrated
