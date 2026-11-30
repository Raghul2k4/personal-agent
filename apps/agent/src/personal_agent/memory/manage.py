"""Sleep-time Manage layer: batch weights and proposal-only consolidation.

Manage never destroys information unattended. A sleep pass may settle weights
(rule-only) and write proposals; only an explicit approval may invalidate a
memory. Physical deletion remains a human action elsewhere.
"""

from __future__ import annotations

import json
import re
import uuid
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path

from . import files_store
from . import index as memory_index

MAX_CONSOLIDATIONS_PER_SLEEP = 5
MAX_EXPIRIES_PER_SLEEP = 5
MIN_WEIGHT = 0.1
MAX_WEIGHT = 5.0
WEIGHT_PER_HIT = 0.1
VALID_KINDS = frozenset({"consolidate", "expire"})


@dataclass(frozen=True)
class Proposal:
    id: str
    kind: str
    keep_id: str
    duplicate_ids: tuple[str, ...]
    reason: str
    created_at: str

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["duplicate_ids"] = list(self.duplicate_ids)
        return data


@dataclass(frozen=True)
class SleepReport:
    weights_settled: int
    consolidation_proposals: int
    expiry_proposals: int


def proposals_dir() -> Path:
    return files_store.memory_dir() / "proposals"


def _path(identifier: str) -> Path:
    return proposals_dir() / f"{identifier}.json"


def _load(path: Path) -> Proposal | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("kind") not in VALID_KINDS:
        return None
    duplicates = data.get("duplicate_ids", [])
    if not isinstance(duplicates, list) or any(
        not isinstance(item, str) for item in duplicates
    ):
        return None
    return Proposal(
        id=str(data["id"]),
        kind=str(data["kind"]),
        keep_id=str(data["keep_id"]),
        duplicate_ids=tuple(duplicates),
        reason=str(data.get("reason", "")),
        created_at=str(data.get("created_at", "")),
    )


def list_proposals() -> list[Proposal]:
    directory = proposals_dir()
    if not directory.is_dir():
        return []
    return [
        proposal
        for path in sorted(directory.glob("*.json"))
        if (proposal := _load(path)) is not None
    ]


def get_proposal(identifier: str) -> Proposal | None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", identifier):
        return None
    path = _path(identifier)
    return _load(path) if path.is_file() else None


def _save(proposal: Proposal) -> None:
    path = _path(proposal.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(proposal.to_dict(), sort_keys=True, indent=2), encoding="utf-8"
    )
    temporary.replace(path)


def settle_weights() -> int:
    """Fold retrieval counts into frontmatter weights in one batch."""
    counts = memory_index.access_counts()
    changed = 0
    for record in files_store.all_records():
        hits = counts.get(record.id, 0)
        weight = round(
            min(MAX_WEIGHT, max(MIN_WEIGHT, 1.0 + hits * WEIGHT_PER_HIT)), 3
        )
        if weight != record.weight:
            if files_store.reweigh(record.id, weight) is not None:
                changed += 1
    if changed:
        memory_index.sync()
    return changed


def _normalized(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def propose_consolidations(limit: int = MAX_CONSOLIDATIONS_PER_SLEEP) -> int:
    """Propose superseding exact-normalized duplicates; never apply them."""
    groups: dict[str, list[files_store.MemoryFile]] = defaultdict(list)
    for record in files_store.all_records():
        groups[_normalized(record.content)].append(record)
    existing = {proposal.keep_id for proposal in list_proposals()}
    created = 0
    for key, group in groups.items():
        if len(group) < 2 or not key:
            continue
        group.sort(key=lambda item: (item.created_at, item.id))
        keep = group[0]
        if keep.id in existing:
            continue
        if created >= limit:
            break
        proposal = Proposal(
            id=uuid.uuid4().hex,
            kind="consolidate",
            keep_id=keep.id,
            duplicate_ids=tuple(item.id for item in group[1:]),
            reason="Identical normalized content",
            created_at=files_store.now(),
        )
        _save(proposal)
        created += 1
    return created


def propose_expiries(limit: int = MAX_EXPIRIES_PER_SLEEP) -> int:
    """Propose invalidation of memories whose expires_at has passed."""
    now = files_store.now()
    existing = {proposal.keep_id for proposal in list_proposals()}
    created = 0
    for record in files_store.all_records():
        if not record.expires_at or record.expires_at >= now:
            continue
        if record.id in existing or created >= limit:
            continue
        proposal = Proposal(
            id=uuid.uuid4().hex,
            kind="expire",
            keep_id=record.id,
            duplicate_ids=(),
            reason="Memory expired",
            created_at=now,
        )
        _save(proposal)
        created += 1
    return created


def sleep() -> SleepReport:
    """One unattended pass: rule-only writes plus proposals, never erasure."""
    settled = settle_weights()
    consolidations = propose_consolidations()
    expiries = propose_expiries()
    return SleepReport(settled, consolidations, expiries)


def approve_proposal(identifier: str) -> bool:
    """Apply one reviewed proposal. Only this function may invalidate truth."""
    proposal = get_proposal(identifier)
    if proposal is None:
        return False
    if proposal.kind == "consolidate":
        for duplicate in proposal.duplicate_ids:
            files_store.invalidate(duplicate, superseded_by=proposal.keep_id)
    elif proposal.kind == "expire":
        if files_store.invalidate(proposal.keep_id) is None:
            return False
    else:
        return False
    memory_index.sync()
    _path(identifier).unlink(missing_ok=True)
    return True


def reject_proposal(identifier: str) -> bool:
    """Discard a proposal without touching memory truth."""
    path = _path(identifier)
    if not path.is_file():
        return False
    path.unlink()
    return True
