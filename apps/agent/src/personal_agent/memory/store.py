"""Memory repository: create, inspect, edit, delete, and retrieve."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

from personal_agent.storage.database import open_database

from . import files_store
from . import index as memory_index
from .embedding import Embedder, HashEmbedder

embedder: Embedder = HashEmbedder()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class Memory:
    id: str
    category: str
    content: str
    embedding: list[float]
    source: str
    created_at: str
    updated_at: str
    expires_at: str | None


def _row_to_memory(row: sqlite3.Row) -> Memory:
    return Memory(
        row["id"],
        row["category"],
        row["content"],
        json.loads(row["embedding"]),
        row["source"],
        row["created_at"],
        row["updated_at"],
        row["expires_at"],
    )


def save_memory(
    category: str, content: str, source: str = "user"
) -> Memory:
    """Store one memory as a file, mirror it in SQLite, and sync the index."""
    record = files_store.new_memory(category, content, source=source)
    files_store.write(record)
    identifier = record.id
    vector = embedder.embed(content)
    with open_database() as connection:
        connection.execute(
            "INSERT INTO memories(id, category, content, embedding, source, "
            "created_at, updated_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, NULL)",
            (
                identifier,
                category,
                content,
                json.dumps(vector),
                source,
                record.created_at,
                record.updated_at,
            ),
        )
        connection.commit()
    memory_index.sync()
    return Memory(
        identifier, category, content, vector, source,
        record.created_at, record.updated_at, None,
    )


def list_memories(limit: int = 100) -> list[Memory]:
    with open_database() as connection:
        rows = connection.execute(
            "SELECT id, category, content, embedding, source, created_at, updated_at, "
            "expires_at FROM memories ORDER BY updated_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [_row_to_memory(row) for row in rows]


def get_memory(memory_id: str) -> Memory | None:
    with open_database() as connection:
        row = connection.execute(
            "SELECT id, category, content, embedding, source, created_at, updated_at, "
            "expires_at FROM memories WHERE id = ?",
            (memory_id,),
        ).fetchone()
    return _row_to_memory(row) if row else None


def update_memory(
    memory_id: str, *, content: str | None = None, category: str | None = None
) -> Memory | None:
    """Edit a memory; recompute its embedding when content changes."""
    current = get_memory(memory_id)
    if current is None:
        return None
    new_content = content if content is not None else current.content
    new_category = category if category is not None else current.category
    vector = (
        embedder.embed(new_content)
        if new_content != current.content
        else current.embedding
    )
    files_store.update(memory_id, content=new_content, category=new_category)
    with open_database() as connection:
        connection.execute(
            "UPDATE memories SET content = ?, category = ?, embedding = ?, updated_at = ? "
            "WHERE id = ?",
            (new_content, new_category, json.dumps(vector), _now(), memory_id),
        )
        connection.commit()
    memory_index.sync()
    return get_memory(memory_id)


def delete_memory(memory_id: str) -> bool:
    """Delete a memory and its embedding together (single row)."""
    with open_database() as connection:
        cursor = connection.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
        connection.commit()
    files_store.invalidate(memory_id)
    memory_index.sync()
    return cursor.rowcount > 0


def _from_file(record: files_store.MemoryFile, score: float) -> tuple[Memory, float]:
    return (
        Memory(
            record.id,
            record.category,
            record.content,
            embedder.embed(record.content),
            record.source,
            record.created_at,
            record.updated_at,
            record.expires_at,
        ),
        score,
    )


def supersede_memory(
    memory_id: str, content: str, category: str | None = None
) -> Memory | None:
    """Create a successor and archive the original with a supersede link."""
    current = get_memory(memory_id)
    if current is None:
        return None
    successor = save_memory(category or current.category, content, source=current.source)
    files_store.invalidate(memory_id, superseded_by=successor.id)
    with open_database() as connection:
        connection.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
        connection.commit()
    memory_index.sync()
    return successor


def search_memories(query: str, limit: int = 3) -> list[tuple[Memory, float]]:
    """Rank active memories via the rebuildable FTS5 + embedding index."""
    return [_from_file(record, score) for record, score in memory_index.search(query, limit)]


def rebuild_from_files() -> int:
    """Restore both indexes from Markdown truth. Returns the record count."""

    count = memory_index.rebuild()
    records = [
        record
        for record in files_store.all_records()
        if not (record.expires_at and record.expires_at < _now())
    ]
    with open_database() as connection:
        connection.execute("DELETE FROM memories")
        for record in records:
            connection.execute(
                "INSERT INTO memories(id, category, content, embedding, source, "
                "created_at, updated_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    record.id,
                    record.category,
                    record.content,
                    json.dumps(embedder.embed(record.content)),
                    record.source,
                    record.created_at,
                    record.updated_at,
                    record.expires_at,
                ),
            )
        connection.commit()
    return count
