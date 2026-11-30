"""Markdown memory files: the single source of truth.

Every index is derived from these files. Writes are validated and serialized
here; callers never edit an index directly. See
``docs/ADR-MEMORY-TRUTH-CACHE.md``.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

ENV_MEMORY_DIR = "AGENT_MEMORY_DIR"
DEFAULT_MEMORY_DIR = Path(__file__).resolve().parents[3] / "data" / "memory"
ARCHIVE_DIR = "archive"
INDEX_DIR = ".index"

_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_CATEGORY = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
FIELDS = frozenset(
    {
        "id", "category", "content", "source", "created_at", "updated_at",
        "expires_at", "valid_from", "invalid_at", "superseded_by",
        "provenance", "weight", "links",
    }
)
META_FIELDS = FIELDS - {"content"}


class MemoryFileError(ValueError):
    """Raised when a memory file is malformed or unsafe."""


@dataclass(frozen=True)
class MemoryFile:
    id: str
    category: str
    content: str
    source: str
    created_at: str
    updated_at: str
    expires_at: str | None
    valid_from: str
    invalid_at: str | None
    superseded_by: str | None
    provenance: str | None
    weight: float
    links: tuple[str, ...]

    @property
    def active(self) -> bool:
        return self.invalid_at is None

    def to_meta(self) -> dict[str, object]:
        data = asdict(self)
        data["links"] = list(self.links)
        data.pop("content")
        return data

    def canonical(self) -> bytes:
        payload = dict(self.to_meta())
        payload["content"] = self.content
        return json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.canonical()).hexdigest()


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def memory_dir() -> Path:
    override = os.environ.get(ENV_MEMORY_DIR, "").strip()
    return Path(override) if override else DEFAULT_MEMORY_DIR


def index_dir() -> Path:
    return memory_dir() / INDEX_DIR


def _check(meta: dict[str, object]) -> None:
    if set(meta) != META_FIELDS:
        raise MemoryFileError(f"unexpected frontmatter fields: {sorted(set(meta) ^ META_FIELDS)}")
    if not isinstance(meta["id"], str) or not _ID.fullmatch(meta["id"]):
        raise MemoryFileError("invalid memory id")
    if not isinstance(meta["category"], str) or not _CATEGORY.fullmatch(meta["category"]):
        raise MemoryFileError("invalid memory category")
    for key in ("created_at", "updated_at", "valid_from"):
        value = meta[key]
        if not isinstance(value, str):
            raise MemoryFileError(f"{key} must be a timestamp string")
        try:
            datetime.fromisoformat(value)
        except ValueError as exc:
            raise MemoryFileError(f"{key} is not a valid timestamp") from exc
    for key in ("expires_at", "invalid_at"):
        value = meta[key]
        if value is not None:
            if not isinstance(value, str):
                raise MemoryFileError(f"{key} must be null or a timestamp")
            try:
                datetime.fromisoformat(value)
            except ValueError as exc:
                raise MemoryFileError(f"{key} is not a valid timestamp") from exc
    for key in ("source", "provenance", "superseded_by"):
        value = meta[key]
        if value is not None and (not isinstance(value, str) or len(value) > 256):
            raise MemoryFileError(f"{key} must be a short string or null")
    if not isinstance(meta["weight"], (int, float)) or isinstance(meta["weight"], bool):
        raise MemoryFileError("weight must be a number")
    links = meta["links"]
    if not isinstance(links, list) or any(
        not isinstance(item, str) or not _ID.fullmatch(item) for item in links
    ):
        raise MemoryFileError("links must be a list of memory ids")


def new_memory(
    category: str,
    content: str,
    *,
    source: str = "user",
    provenance: str | None = None,
    links: tuple[str, ...] = (),
) -> MemoryFile:
    if not isinstance(content, str) or not content.strip():
        raise MemoryFileError("memory content must not be empty")
    stamp = now()
    return MemoryFile(
        id=uuid.uuid4().hex,
        category=category,
        content=content,
        source=source,
        created_at=stamp,
        updated_at=stamp,
        expires_at=None,
        valid_from=stamp,
        invalid_at=None,
        superseded_by=None,
        provenance=provenance,
        weight=1.0,
        links=tuple(links),
    )


def _path(record: MemoryFile) -> Path:
    base = memory_dir()
    if not record.active:
        return base / ARCHIVE_DIR / f"{record.id}.md"
    return base / record.category / f"{record.id}.md"


def serialize(record: MemoryFile) -> str:
    _check(record.to_meta())
    header = json.dumps(record.to_meta(), sort_keys=True, ensure_ascii=False, indent=2)
    return f"---\n{header}\n---\n{record.content}\n"


def parse(text: str) -> MemoryFile:
    parts = text.split("---\n", 2)
    if len(parts) != 3 or parts[0] != "":
        raise MemoryFileError("memory file must start with a frontmatter block")
    try:
        meta = json.loads(parts[1])
    except ValueError as exc:
        raise MemoryFileError("frontmatter is not valid JSON") from exc
    if not isinstance(meta, dict):
        raise MemoryFileError("frontmatter must be an object")
    _check(meta)
    content = parts[2].removesuffix("\n")
    if not content.strip():
        raise MemoryFileError("memory body must not be empty")
    return MemoryFile(content=content, links=tuple(meta["links"]), **{
        key: value for key, value in meta.items() if key != "links"
    })


def write(record: MemoryFile) -> Path:
    """Write one memory file atomically and return its path."""
    path = _path(record)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(serialize(record), encoding="utf-8")
    temporary.replace(path)
    return path


def _read_path(path: Path) -> MemoryFile | None:
    try:
        return parse(path.read_text(encoding="utf-8"))
    except (OSError, MemoryFileError):
        return None


def get(identifier: str) -> MemoryFile | None:
    if not _ID.fullmatch(identifier):
        return None
    base = memory_dir()
    candidates = [base / ARCHIVE_DIR / f"{identifier}.md"]
    candidates += [
        child / f"{identifier}.md"
        for child in base.iterdir()
        if child.is_dir() and child.name not in {INDEX_DIR, ARCHIVE_DIR}
    ] if base.is_dir() else []
    for path in candidates:
        if path.is_file():
            record = _read_path(path)
            if record is not None:
                return record
    return None


def all_records(*, include_invalid: bool = False) -> list[MemoryFile]:
    base = memory_dir()
    if not base.is_dir():
        return []
    records: list[MemoryFile] = []
    for path in sorted(base.glob("*/*.md")):
        if INDEX_DIR in path.parts or ARCHIVE_DIR in path.parts:
            continue
        record = _read_path(path)
        if record is not None and (include_invalid or record.active):
            records.append(record)
    if include_invalid:
        for path in sorted((base / ARCHIVE_DIR).glob("*.md")):
            record = _read_path(path)
            if record is not None:
                records.append(record)
    return records


def update(
    identifier: str, *, content: str | None = None, category: str | None = None
) -> MemoryFile | None:
    record = get(identifier)
    if record is None or not record.active:
        return None
    new_content = record.content if content is None else content
    new_category = record.category if category is None else category
    if not isinstance(new_content, str) or not new_content.strip():
        raise MemoryFileError("memory content must not be empty")
    if not _CATEGORY.fullmatch(new_category):
        raise MemoryFileError("invalid memory category")
    old_path = _path(record)
    updated = replace(
        record, content=new_content, category=new_category, updated_at=now()
    )
    new_path = write(updated)
    if new_path != old_path and old_path.exists():
        old_path.unlink()
    return updated


def reweigh(identifier: str, weight: float) -> MemoryFile | None:
    """Manage-only batch update of the weight frontmatter field."""
    record = get(identifier)
    if record is None or not record.active:
        return None
    updated = replace(record, weight=float(weight), updated_at=now())
    path = _path(updated)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(serialize(updated), encoding="utf-8")
    temporary.replace(path)
    return updated


def invalidate(identifier: str, *, superseded_by: str | None = None) -> MemoryFile | None:
    """Mark a memory invalid and move it to the archive (no physical erasure)."""
    record = get(identifier)
    if record is None or not record.active:
        return None
    old_path = _path(record)
    archived = replace(
        record,
        invalid_at=now(),
        updated_at=now(),
        superseded_by=superseded_by,
    )
    new_path = write(archived)
    if new_path != old_path and old_path.exists():
        old_path.unlink()
    return archived
