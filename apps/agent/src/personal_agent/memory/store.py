"""Memory repository: create, inspect, edit, delete, and retrieve."""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from personal_agent.storage.database import open_database

from .embedding import Embedder, HashEmbedder, cosine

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
    """Store one explicit memory with its embedding."""
    identifier = uuid.uuid4().hex
    now = _now()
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
                now,
                now,
            ),
        )
        connection.commit()
    return Memory(identifier, category, content, vector, source, now, now, None)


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
    with open_database() as connection:
        connection.execute(
            "UPDATE memories SET content = ?, category = ?, embedding = ?, updated_at = ? "
            "WHERE id = ?",
            (new_content, new_category, json.dumps(vector), _now(), memory_id),
        )
        connection.commit()
    return get_memory(memory_id)


def delete_memory(memory_id: str) -> bool:
    """Delete a memory and its embedding together (single row)."""
    with open_database() as connection:
        cursor = connection.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
        connection.commit()
    return cursor.rowcount > 0


def search_memories(query: str, limit: int = 3) -> list[tuple[Memory, float]]:
    """Return the most similar non-expired memories with their scores."""
    query_vector = embedder.embed(query)
    scored: list[tuple[Memory, float]] = []
    for memory in list_memories(limit=500):
        if memory.expires_at and memory.expires_at < _now():
            continue
        scored.append((memory, cosine(query_vector, memory.embedding)))
    scored.sort(key=lambda item: item[1], reverse=True)
    return [item for item in scored[:limit] if item[1] > 0]
