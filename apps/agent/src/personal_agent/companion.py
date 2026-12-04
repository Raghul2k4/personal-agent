"""Phase 7 companion check-ins.

A quiet scheduler that, when `CompanionSettings.checkins_enabled` is on, makes
one model turn (no tools — nothing is done on the PC) every `checkin_minutes`
and stores it as a `checkin` notification. It respects the global pause switch,
never fires while the agent is paused, and marks the time *before* calling the
model so a failing provider cannot hot-loop. `proactive_notifications` controls
whether a desktop toast is shown on top of the stored notification.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

from personal_agent.automation.engine import _os_notify, run_prompt
from personal_agent.automation.store import Notification, add_notification
from personal_agent.preferences import get_companion
from personal_agent.security.control import is_paused
from personal_agent.storage.database import open_database

LAST_CHECKIN_KEY = "companion.last_checkin"
CHECKIN_KIND = "checkin"
CHECKIN_TITLE = "Companion check-in"
DEFAULT_CHECKIN_PROMPT = (
    "You are my desktop companion. A gentle, brief check-in is due. "
    "Say one short, warm sentence asking how things are going or offering a "
    "relevant, harmless suggestion. Do not claim to have done anything on my "
    "computer. Reply with just the message."
)
DEFAULT_CHECKIN_BODY = "Just checking in — anything on your mind?"

# How often the scheduler wakes up; a check-in fires when due.
TICK_SECONDS = 30.0


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _read_last() -> datetime | None:
    with open_database() as connection:
        row = connection.execute(
            "SELECT value FROM agent_preferences WHERE key = ?", (LAST_CHECKIN_KEY,)
        ).fetchone()
    if row is None:
        return None
    try:
        return datetime.fromisoformat(json.loads(row[0])["at"])
    except (ValueError, TypeError, KeyError):
        return None


def _write_last(at: datetime) -> None:
    with open_database() as connection:
        connection.execute(
            "INSERT INTO agent_preferences(key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
            "updated_at = excluded.updated_at",
            (LAST_CHECKIN_KEY, json.dumps({"at": at.isoformat()}), at.isoformat()),
        )
        connection.commit()


async def run_checkin_once() -> Notification | None:
    """Emit one check-in if due; returns the notification, else None."""
    companion = get_companion()
    if not companion.checkins_enabled or is_paused():
        return None

    now = _now()
    last = _read_last()
    minutes = max(15, int(companion.checkin_minutes))
    if last is not None and (now - last).total_seconds() < minutes * 60:
        return None

    # Mark first so a slow or failing provider cannot hot-loop.
    _write_last(now)

    prompt = companion.checkin_prompt.strip() or DEFAULT_CHECKIN_PROMPT
    try:
        body = (await run_prompt(prompt)).strip() or DEFAULT_CHECKIN_BODY
    except Exception:
        body = "Check-in couldn't reach the model this time."

    notification = add_notification(
        CHECKIN_KIND,
        CHECKIN_TITLE,
        body[:500],
        dedupe_key=f"checkin:{now.strftime('%Y%m%d%H%M')}",
    )
    if companion.proactive_notifications:
        _os_notify(CHECKIN_TITLE, notification.body)
    return notification


# ---------------------------------------------------------------------------
# Daily companion briefing (honest, no tools)
# ---------------------------------------------------------------------------

BRIEFING_KIND = "briefing"
BRIEFING_TITLE = "Daily briefing"

BRIEFING_PROMPT = (
    "You are my companion writing a short daily briefing. Use ONLY the facts "
    "in the sections below. Never invent events, tasks, memories, times, or "
    "numbers. If a section says 'unavailable' or 'none', say nothing about it. "
    "Reply in at most 6 short bullets, no preamble. Include: today's schedule, "
    "what is still open, then 1-3 gentle suggestions for my day. Suggestions "
    "are suggestions, not actions; do not claim to have done anything."
)


def _today_events(now: datetime) -> list[str]:
    from personal_agent.calendar.providers import calendar_provider

    today = now.date().isoformat()
    lines: list[str] = []
    for event in calendar_provider().list_events():
        start = event.start_at or ""
        if start[:10] != today:
            continue
        when = start[11:16] if len(start) >= 16 else ""
        end = (event.end_at or "")
        span = f"-{end[11:16]}" if len(end) >= 16 and end[11:16] else ""
        lines.append(f"{when}{span} {event.title}".strip())
    return lines


def _open_tasks() -> list[str]:
    from personal_agent.storage.database import open_database
    from personal_agent.storage.tasks import list_tasks

    with open_database() as connection:
        tasks = list_tasks(connection, limit=50)
    closed = {"succeeded", "failed", "cancelled"}
    return [t.description[:120] for t in tasks if t.status not in closed]


def _recent_memory(limit: int = 6) -> list[str]:
    from personal_agent.memory.store import list_memories

    return [m.content[:160] for m in list_memories(limit=limit)]


def _section(title: str, items: list[str], *, unavailable: bool = False) -> str:
    if unavailable:
        return f"{title}: unavailable"
    if not items:
        return f"{title}: none"
    return title + ":\n" + "\n".join(f"- {item}" for item in items)


async def run_briefing_once() -> Notification | None:
    """One honest, no-tool daily briefing notification; None if paused."""
    if is_paused():
        return None

    sections: list[str] = []

    try:
        schedule = _today_events(_now())
        sections.append(_section("TODAY SCHEDULE", schedule))
    except Exception:
        sections.append(_section("TODAY SCHEDULE", [], unavailable=True))

    try:
        sections.append(_section("OPEN TASKS", _open_tasks()))
    except Exception:
        sections.append(_section("OPEN TASKS", [], unavailable=True))

    try:
        sections.append(_section("RECENT MEMORY", _recent_memory()))
    except Exception:
        sections.append(_section("RECENT MEMORY", [], unavailable=True))

    facts = "\n\n".join(sections)
    try:
        body = (await run_prompt(f"{BRIEFING_PROMPT}\n\n{facts}")).strip()
        if not body:
            body = facts
    except Exception:
        body = "Briefing couldn't reach the model; raw facts:\n\n" + facts

    notification = add_notification(
        BRIEFING_KIND,
        BRIEFING_TITLE,
        body[:1500],
        dedupe_key=f"briefing:{_now().date().isoformat()}",
    )
    companion = get_companion()
    if companion.proactive_notifications:
        _os_notify(BRIEFING_TITLE, notification.body)
    return notification


async def checkin_loop(tick_seconds: float = TICK_SECONDS) -> None:
    while True:
        try:
            await run_checkin_once()
        except asyncio.CancelledError:
            raise
        except Exception:
            # A broken check-in must never take down the agent.
            pass
        await asyncio.sleep(tick_seconds)
