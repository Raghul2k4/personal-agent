"""Natural-language scheduling proposals and conflict detection."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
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


@dataclass(frozen=True)
class PlannedBlock:
    title: str
    start_at: str
    end_at: str
    duration_minutes: int


def _clock(value: str) -> dt_time | None:
    try:
        hour, minute = value.strip().split(":")
        return dt_time(int(hour), int(minute))
    except (ValueError, AttributeError):
        return None


def _protected_intervals(spec: str, day: date) -> list[tuple[datetime, datetime]]:
    intervals: list[tuple[datetime, datetime]] = []
    for part in spec.split(","):
        try:
            start_text, end_text = part.strip().split("-")
        except ValueError:
            continue
        start_time, end_time = _clock(start_text), _clock(end_text)
        if start_time and end_time and end_time > start_time:
            intervals.append(
                (
                    datetime.combine(day, start_time),
                    datetime.combine(day, end_time),
                )
            )
    return intervals


def build_plan(
    events: list[CalendarEvent],
    tasks: list[dict[str, object]],
    settings: object,
    target_date: str,
) -> list[PlannedBlock]:
    """Allocate tasks into free slots within the user's working boundaries."""
    day = date.fromisoformat(target_date)
    start_time = _clock(str(getattr(settings, "work_start", "09:00")))
    end_time = _clock(str(getattr(settings, "work_end", "18:00")))
    if not start_time or not end_time:
        return []

    window_start = datetime.combine(day, start_time)
    window_end = datetime.combine(day, end_time)
    busy: list[tuple[datetime, datetime]] = _protected_intervals(
        str(getattr(settings, "protected_blocks", "")), day
    )
    for event in events:
        try:
            event_start = datetime.fromisoformat(event.start_at).replace(tzinfo=None)
            event_end = datetime.fromisoformat(event.end_at).replace(tzinfo=None)
        except ValueError:
            continue
        if event_start.date() == day:
            busy.append((event_start, event_end))

    max_minutes = float(getattr(settings, "max_daily_hours", 6.0)) * 60
    used = 0.0
    plan: list[PlannedBlock] = []
    ordered = sorted(
        tasks,
        key=lambda item: int(item.get("priority", 0)) if isinstance(item, dict) else 0,
        reverse=True,
    )
    for task in ordered:
        if not isinstance(task, dict):
            continue
        title = str(task.get("title", "")).strip()
        duration = int(task.get("durationMinutes", 60) or 60)
        if not title or duration <= 0 or used + duration > max_minutes:
            continue
        cursor = window_start
        placed = False
        while cursor + timedelta(minutes=duration) <= window_end:
            candidate_end = cursor + timedelta(minutes=duration)
            if not any(cursor < end and start < candidate_end for start, end in busy):
                plan.append(
                    PlannedBlock(
                        title=title,
                        start_at=cursor.isoformat(),
                        end_at=candidate_end.isoformat(),
                        duration_minutes=duration,
                    )
                )
                busy.append((cursor, candidate_end))
                used += duration
                placed = True
                break
            cursor += timedelta(minutes=15)
        if not placed:
            continue
    return plan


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
