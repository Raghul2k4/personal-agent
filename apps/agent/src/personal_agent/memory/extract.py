"""Conservative memory extraction from user messages.

Only explicit signals create a memory. Ordinary conversation is never stored.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("preference", re.compile(r"^\s*(?:please\s+)?(?:i\s+)?(?:prefer|like|love)\s+(.+)", re.I)),
    ("identity", re.compile(r"^\s*my\s+name\s+is\s+(.+)", re.I)),
    ("instruction", re.compile(r"^\s*(?:please\s+)?(?:always|never)\s+(.+)", re.I)),
    ("context", re.compile(r"^\s*remember\s+that\s+(.+)", re.I)),
)


@dataclass(frozen=True)
class ExtractedMemory:
    category: str
    content: str


def extract_memories(message: str) -> list[ExtractedMemory]:
    """Return at most one memory per explicit statement in the message."""
    found: list[ExtractedMemory] = []
    for sentence in re.split(r"[.!?\n]+", message):
        text = sentence.strip()
        if not text:
            continue
        for category, pattern in _PATTERNS:
            match = pattern.match(text)
            if not match:
                continue
            content = match.group(1).strip(" \t,;:\"'")
            if 2 <= len(content) <= 200:
                found.append(ExtractedMemory(category, content))
            break
    return found
