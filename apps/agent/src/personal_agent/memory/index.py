"""Disposable SQLite/FTS5 index over Markdown memory files.

The index can be deleted and rebuilt from ``files_store`` at any time. It holds
no knowledge that is not present in the files.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from personal_agent.memory.embedding import HashEmbedder, cosine

from . import files_store as files

_RRF_K = 60

SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS files (
        id TEXT PRIMARY KEY,
        content_hash TEXT NOT NULL,
        path TEXT NOT NULL,
        indexed_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS records (
        id TEXT PRIMARY KEY,
        active INTEGER NOT NULL,
        payload TEXT NOT NULL
    )
    """,
    """
    CREATE VIRTUAL TABLE IF NOT EXISTS chunks USING fts5(
        id UNINDEXED, category UNINDEXED, text
    )
    """,
    """
    CREATE VIRTUAL TABLE IF NOT EXISTS history USING fts5(
        id UNINDEXED, category UNINDEXED, text
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS access_log (
        at TEXT NOT NULL,
        id TEXT NOT NULL,
        query TEXT NOT NULL
    )
    """,
)


_initialized: set[str] = set()


def db_path() -> Path:
    return files.index_dir() / "index.db"


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    key = str(path)
    # CREATE VIRTUAL TABLE is expensive and only needed once per index file.
    if key not in _initialized:
        for statement in SCHEMA:
            connection.execute(statement)
        connection.commit()
        _initialized.add(key)
    return connection


@contextmanager
def session() -> Iterator[sqlite3.Connection]:
    """Commit and close the connection; sqlite's ``with`` alone does not close."""
    connection = connect()
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def drop() -> None:
    """Delete the whole index. Rebuilding restores every memory."""
    path = db_path()
    _initialized.discard(str(path))
    if path.exists():
        path.unlink()


def _index_one(connection: sqlite3.Connection, record: files.MemoryFile) -> None:
    payload = files.serialize(record)
    connection.execute(
        "INSERT OR REPLACE INTO records(id, active, payload) VALUES (?, ?, ?)",
        (record.id, 1 if record.active else 0, payload),
    )
    connection.execute(
        "INSERT OR REPLACE INTO files(id, content_hash, path, indexed_at) VALUES (?, ?, ?, ?)",
        (record.id, record.content_hash, str(files._path(record)), files.now()),
    )
    table = "chunks" if record.active else "history"
    connection.execute(f"DELETE FROM {table} WHERE id = ?", (record.id,))
    connection.execute(
        f"INSERT INTO {table}(id, category, text) VALUES (?, ?, ?)",
        (record.id, record.category, record.content),
    )


def rebuild() -> int:
    """Rebuild every index table from the files. Returns the record count."""
    records = files.all_records(include_invalid=True)
    with session() as connection:
        for table in ("records", "files", "chunks", "history"):
            connection.execute(f"DELETE FROM {table}")
        for record in records:
            _index_one(connection, record)
    return len(records)


def sync() -> int:
    """Hash-diff files against the index and update only what changed."""
    records = files.all_records(include_invalid=True)
    changed = 0
    with session() as connection:
        known = {
            row["id"]: row["content_hash"]
            for row in connection.execute("SELECT id, content_hash FROM files")
        }
        present = set()
        for record in records:
            present.add(record.id)
            if known.get(record.id) != record.content_hash:
                _index_one(connection, record)
                changed += 1
        for stale in set(known) - present:
            connection.execute("DELETE FROM records WHERE id = ?", (stale,))
            connection.execute("DELETE FROM files WHERE id = ?", (stale,))
            connection.execute("DELETE FROM chunks WHERE id = ?", (stale,))
            connection.execute("DELETE FROM history WHERE id = ?", (stale,))
            changed += 1
    return changed


def _from_payload(payload: str) -> files.MemoryFile:
    return files.parse(payload)


def _tokens(query: str) -> list[str]:
    return [token for token in re.findall(r"[a-z0-9]+", query.lower()) if len(token) > 1]


def active_records() -> list[files.MemoryFile]:
    with session() as connection:
        rows = connection.execute(
            "SELECT payload FROM records WHERE active = 1"
        ).fetchall()
    return [_from_payload(row["payload"]) for row in rows]


def search(query: str, limit: int = 20) -> list[tuple[files.MemoryFile, float]]:
    """Return active memories ranked by FTS5 BM25, with an embedding fallback.

    Writes already call ``sync()``, so reads never re-index. That keeps a chat
    turn cheap even though every turn recalls memories. A missing index is
    rebuilt once on first use.
    """
    if not db_path().exists():
        rebuild()
    tokens = _tokens(query)
    fts_order: list[str] = []
    with session() as connection:
        rows = connection.execute(
            "SELECT payload FROM records WHERE active = 1"
        ).fetchall()
        if tokens:
            match = " OR ".join(f'"{token}"' for token in tokens)
            try:
                ranked = connection.execute(
                    "SELECT id FROM chunks WHERE chunks MATCH ? "
                    "ORDER BY bm25(chunks) LIMIT 100",
                    (match,),
                ).fetchall()
                fts_order = [str(row["id"]) for row in ranked]
            except sqlite3.OperationalError:
                fts_order = []
    candidates = [
        record
        for record in (_from_payload(row["payload"]) for row in rows)
        if not (record.expires_at and record.expires_at < files.now())
    ]
    embedder = HashEmbedder()
    vector = embedder.embed(query)
    semantic = {record.id: cosine(vector, embedder.embed(record.content)) for record in candidates}
    semantic_order = sorted(semantic, key=lambda key: semantic[key], reverse=True)
    fts_rank = {identifier: index + 1 for index, identifier in enumerate(fts_order)}
    semantic_rank = {identifier: index + 1 for index, identifier in enumerate(semantic_order)}
    # Reciprocal rank fusion keeps the two rankings comparable; adding raw
    # BM25 scores to cosines mixed incomparable scales.
    results: list[tuple[files.MemoryFile, float]] = []
    for record in candidates:
        score = 0.0
        if record.id in fts_rank:
            score += 1.0 / (_RRF_K + fts_rank[record.id])
        if record.id in semantic_rank:
            score += 1.0 / (_RRF_K + semantic_rank[record.id])
        if score > 0:
            results.append((record, score))
    results.sort(key=lambda item: item[1], reverse=True)
    selected = results[: max(1, limit)]
    log_access([record.id for record, _ in selected], query)
    return selected


def access_counts() -> dict[str, int]:
    """Number of times each memory was returned by retrieval."""
    with session() as connection:
        rows = connection.execute(
            "SELECT id, COUNT(*) AS hits FROM access_log GROUP BY id"
        ).fetchall()
    return {str(row["id"]): int(row["hits"]) for row in rows}


def log_access(identifiers: list[str], query: str) -> None:
    if not identifiers:
        return
    stamp = files.now()
    with session() as connection:
        connection.executemany(
            "INSERT INTO access_log(at, id, query) VALUES (?, ?, ?)",
            [(stamp, identifier, query) for identifier in identifiers],
        )
