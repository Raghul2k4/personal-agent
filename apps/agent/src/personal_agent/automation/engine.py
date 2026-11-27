"""In-process automation scheduler with retries and deduplicated notifications."""

from __future__ import annotations

import asyncio
import glob
import os
from collections.abc import Awaitable, Callable
from datetime import datetime

import psutil

from personal_agent.providers.base import Message
from personal_agent.providers.factory import get_provider

from .store import (
    Automation,
    add_notification,
    finish_run,
    get_automation,
    list_automations,
    set_automation,
    start_run,
)

PromptRunner = Callable[[str], Awaitable[str]]


async def run_prompt(prompt: str) -> str:
    """Default prompt action: one model turn with no tools or approvals."""
    parts: list[str] = []
    async for chunk in get_provider().stream([Message(role="user", content=prompt)]):
        if chunk.text:
            parts.append(chunk.text)
    return "".join(parts)


def cron_due(spec: str, now: datetime, last_run_at: str | None) -> bool:
    """Minimal cron support: '*/N * * * *' and 'M H * * *'."""
    parts = spec.strip().split()
    if len(parts) != 5:
        return False
    minute_part, hour_part = parts[0], parts[1]
    if minute_part.startswith("*/"):
        try:
            if now.minute % int(minute_part[2:]) != 0:
                return False
        except ValueError:
            return False
    elif minute_part.isdigit():
        if now.minute != int(minute_part):
            return False
    else:
        return False
    if hour_part != "*":
        if not hour_part.isdigit() or now.hour != int(hour_part):
            return False
    if last_run_at:
        try:
            if (now - datetime.fromisoformat(last_run_at)).total_seconds() < 55:
                return False
        except ValueError:
            pass
    return True


def process_running(name: str) -> bool:
    wanted = name.strip().lower()
    if not wanted:
        return False
    for process in psutil.process_iter(["name"]):
        try:
            if (process.info.get("name") or "").lower() == wanted:
                return True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return False


def file_signature(pattern: str) -> tuple[float, int, int]:
    paths = glob.glob(pattern)
    latest = 0.0
    total = 0
    for path in paths:
        try:
            stat = os.stat(path)
        except OSError:
            continue
        latest = max(latest, stat.st_mtime)
        total += stat.st_size
    return latest, total, len(paths)


class AutomationEngine:
    def __init__(self, prompt_runner: PromptRunner | None = None) -> None:
        self._prompt_runner = prompt_runner or run_prompt
        self._task: asyncio.Task[None] | None = None
        self._file_state: dict[str, tuple[float, int, int]] = {}
        self._app_state: dict[str, bool] = {}

    async def start(self) -> None:
        if os.environ.get("AGENT_AUTOMATIONS_ENABLED", "true").lower() not in {"1", "true", "yes"}:
            return
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            self._task = None

    async def _loop(self) -> None:
        tick = 2.0
        try:
            tick = max(0.2, float(os.environ.get("AGENT_AUTOMATION_TICK", "2")))
        except ValueError:
            pass
        while True:
            await asyncio.sleep(tick)
            try:
                await self.tick()
            except Exception as exc:  # keep the scheduler alive
                add_notification("automation-error", "Scheduler error", str(exc)[:200])

    async def tick(self) -> None:
        from datetime import datetime, timedelta

        now = datetime.now()
        for item in list_automations():
            if not item.enabled or item.status == "cancelled":
                continue
            if item.trigger_kind == "cron":
                if cron_due(item.trigger_value, now, item.last_run_at):
                    await self.run_now(item)
                continue
            if item.trigger_kind == "file":
                signature = file_signature(item.trigger_value)
                previous = self._file_state.get(item.id)
                self._file_state[item.id] = signature
                if previous is not None and signature != previous:
                    await self.run_now(item)
                continue
            if item.trigger_kind == "app":
                running = process_running(item.trigger_value)
                previous = self._app_state.get(item.id)
                self._app_state[item.id] = running
                if previous is not None and running and not previous:
                    await self.run_now(item)
                continue
            if item.next_run_at is None:
                initial = (
                    now
                    if item.trigger_kind == "once"
                    else now + timedelta(seconds=int(item.trigger_value))
                )
                set_automation(item.id, next_run_at=initial.isoformat())
                continue
            try:
                due = datetime.fromisoformat(item.next_run_at) <= now
            except ValueError:
                due = True
            if due:
                await self.run_now(item)

    async def run_now(self, item: Automation) -> str:
        from datetime import datetime, timedelta

        last_error: str | None = None
        result = ""
        for attempt in range(item.max_retries + 1):
            run = start_run(item.id, attempt)
            try:
                if item.action_kind == "notify":
                    add_notification("automation", item.name, item.action_value)
                    result = item.action_value
                elif item.action_kind == "prompt":
                    result = await self._prompt_runner(item.action_value)
                    add_notification("automation", item.name, result[:200])
                else:
                    raise ValueError(f"unknown action: {item.action_kind}")
                finish_run(run.id, "succeeded", result=result[:1000])
                last_error = None
                break
            except Exception as exc:
                last_error = str(exc)
                finish_run(run.id, "failed", error=last_error[:500])

        if last_error is not None:
            add_notification("automation-error", item.name, last_error[:200])
            result = f"failed: {last_error}"

        current = get_automation(item.id)
        if current is None or current.status == "cancelled":
            return result
        if item.trigger_kind == "once":
            set_automation(item.id, enabled=False, status="done", next_run_at=None)
        else:
            next_run = datetime.now() + timedelta(seconds=int(item.trigger_value))
            set_automation(item.id, next_run_at=next_run.isoformat())
        return result


engine = AutomationEngine()
