"""Natural-language scheduling proposals and conflict detection."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from datetime import time as dt_time

from .store import CalendarEvent

_TIME_TOKEN = re.compile(
    r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", re.IGNORECASE
)
_DAY = re.compile(r"\b(today|tomorrow|next\s+monday|next\s+friday)\b", re.IGNORECASE)
_VERB = re.compile(r"^\s*(?:please\s+)?(?:schedule|book|add)\s+", re.IGNORECASE)


@dataclass(frozen=True)
class Proposal:
    title: str
    start_at: str
    end_at: str
    conflicts: tuple[str, ...]


def _parse_time(token: str) -> dt_time | None:
    match = _TIME_TOKEN.search(token)
    if not match:
        return None
    hour = int(match.group(1))
    minute = int(match.group(2) or 0)
    meridiem = (match.group(3) or "").lower()
    if meridiem == "pm" and hour < 12:
        hour += 12
    if meridiem == "am" and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
        return None
    return dt_time(hour, minute)


def parse_schedule(text: str, now: datetime | None = None) -> Proposal | None:
    """Parse a simple 'schedule X tomorrow at 3pm' request."""
    verb = _VERB.match(text)
    if not verb:
        return None
    body = text[verb.end():].strip()
    day_match = _DAY.search(body)
    time_match = _TIME_TOKEN.search(body)
    if not time_match:
        return None
    parsed_time = _parse_time(body[time_match.start():])
    if parsed_time is None:
        return None

    reference = now or datetime.now()
    if day_match:
        day = day_match.group(1).lower().replace("  ", " ")
        if day.startswith("tomorrow"):
            target_date = reference.date() + timedelta(days=1)
        elif day.startswith("today"):
            target_date = reference.date()
        elif "monday" in day:
            target_date = reference.date() + timedelta(
                days=(7 - reference.weekday()) % 7 or 7
            )
        else:
            target_date = reference.date() + timedelta(
                days=(4 - reference.weekday()) % 7 or 7
            )
    else:
        target_date = reference.date()

    start = datetime.combine(target_date, parsed_time)
    end = start + timedelta(hours=1)
    title = body[: time_match.start()]
    if day_match:
        title = title.replace(day_match.group(0), "")
    title = re.sub(r"\s*(?:at|on|for)\s*$", "", title).strip(" ,.;:")
    if not title:
        return None

    return Proposal(title, start.isoformat(), end.isoformat(), ())


def detect_conflicts(
    events: list[CalendarEvent], start_at: str, end_at: str
) -> tuple[str, ...]:
    """Return titles of events overlapping the proposed interval."""
    start = datetime.fromisoformat(start_at)
    end = datetime.fromisoformat(end_at)
    conflicts: list[str] = []
    for event in events:
        try:
            event_start = datetime.fromisoformat(event.start_at)
            event_end = datetime.fromisoformat(event.end_at)
        except ValueError:
            continue
        if event_start < end and start < event_end:
            conflicts.append(event.title)
    return tuple(conflicts)
