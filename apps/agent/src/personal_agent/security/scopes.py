"""Configurable filesystem boundaries for file tools.

No roots means no access. Paths are resolved before comparison so `..` segments,
symlinks, and junction tricks cannot escape an allowed root.
"""

from __future__ import annotations

import os
from pathlib import Path

ROOTS_ENV = "AGENT_ALLOWED_ROOTS"
EXCLUSIONS_ENV = "AGENT_EXCLUDED_PATHS"


def _configured(env_name: str) -> list[Path]:
    raw = os.environ.get(env_name, "")
    return [Path(part.strip()).resolve() for part in raw.split(",") if part.strip()]


def allowed_roots() -> list[Path]:
    return _configured(ROOTS_ENV)


def excluded_paths() -> list[Path]:
    return _configured(EXCLUSIONS_ENV)


def is_allowed(value: str | Path) -> bool:
    """Return True only when the path is inside an allowed root and not excluded."""
    roots = allowed_roots()
    if not roots:
        return False
    try:
        path = Path(value).resolve()
    except (OSError, RuntimeError):
        return False

    inside = any(path == root or root in path.parents for root in roots)
    if not inside:
        return False

    exclusions = excluded_paths()
    return not any(path == item or item in path.parents for item in exclusions)
