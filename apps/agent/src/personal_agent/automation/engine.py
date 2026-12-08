"""In-process automation scheduler — real actions, real OS notifications."""

from __future__ import annotations

import asyncio
import glob
import json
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


# ---------------------------------------------------------------------------
# OS notification (Windows toast via plyer, falls back to in-app)
# ---------------------------------------------------------------------------

def _os_notify(title: str, body: str) -> None:
    """Fire a real Windows toast notification if plyer is available."""
    try:
        from plyer import notification  # type: ignore[import]
        notification.notify(
            title=title,
            message=body[:256],
            app_name="Personal Agent",
            timeout=8,
        )
    except Exception:
        pass  # graceful fallback — in-app notification still fires


# ---------------------------------------------------------------------------
# Prompt runner (plain — no tools)
# ---------------------------------------------------------------------------

async def run_prompt(prompt: str) -> str:
    """One model turn, no tools — used for 'prompt' action type."""
    parts: list[str] = []
    async for chunk in get_provider().stream([Message(role="user", content=prompt)]):
        if chunk.text:
            parts.append(chunk.text)
    return "".join(parts)


# ---------------------------------------------------------------------------
# Tool runner — same registry gate and approval broker as chat (seamless slice 1)
# ---------------------------------------------------------------------------

ApprovalHandler = Callable[[dict[str, object]], Awaitable[None]] | None

# Pending/recent automation approvals, surfaced to desktop and mobile.
pending_approval_events: list[dict[str, object]] = []


async def default_approval_handler(event: dict[str, object]) -> None:
    """Expose a scheduled approval request and raise an in-app notification."""
    pending_approval_events.append(dict(event))
    add_notification(
        "approval-required",
        "Automation approval",
        str(event.get("reason", "A scheduled action needs approval."))[:200],
    )


async def run_tool_action(
    action_value: str,
    task_id: str = "automation",
    approval_handler: ApprovalHandler = None,
) -> str:
    """Execute a scheduled tool action through the shared registry.

    Sensitive actions cannot bypass approval just because they were scheduled.
    An approval request is forwarded to desktop/mobile through ``approval_handler``
    and the caller waits on the same broker a chat turn uses.
    """
    from personal_agent.runtime import broker, cancellations, registry
    from personal_agent.tools.base import ToolResult

    try:
        payload = json.loads(action_value)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"invalid tool action JSON: {exc}") from exc

    tool_name = str(payload.get("tool", ""))
    args = payload.get("args", {})
    if not tool_name:
        raise ValueError("tool action requires a 'tool' key")
    if not isinstance(args, dict):
        raise ValueError("tool action args must be an object")

    prepared = registry.prepare(tool_name, json.dumps(args), task_id=task_id)
    approval_result = None
    if prepared.approval is not None:
        approval = prepared.approval
        broker.register(approval.id)
        event: dict[str, object] = {
            "type": "approval-request",
            "approvalId": approval.id,
            "tool": approval.tool,
            "args": approval.args,
            "reason": f"Scheduled action wants to use {approval.tool} ({approval.action_class}).",
            "taskId": task_id,
        }
        if approval_handler is not None:
            await approval_handler(event)
        approval_result = await broker.wait_until(
            approval.id, lambda: cancellations.is_cancelled(task_id)
        )
        if approval_result is None:
            raise RuntimeError("scheduled approval was not resolved")
        if not approval_result[0]:
            raise RuntimeError("scheduled approval was denied")

    result: ToolResult = await registry.finish(
        prepared,
        approval_result,
        should_cancel=lambda: cancellations.is_cancelled(task_id),
        task_id=task_id,
    )
    if not result.ok:
        raise RuntimeError(result.message)
    return result.message


# ---------------------------------------------------------------------------
# Cron / trigger helpers
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

class AutomationEngine:
    def __init__(
        self,
        prompt_runner: PromptRunner | None = None,
        approval_handler: ApprovalHandler = None,
    ) -> None:
        self._prompt_runner = prompt_runner or run_prompt
        self.approval_handler = approval_handler
        self._task: asyncio.Task[None] | None = None
        self._file_state: dict[str, tuple[float, int, int]] = {}
        self._app_state: dict[str, bool] = {}

    async def start(self) -> None:
        enabled = os.environ.get("AGENT_AUTOMATIONS_ENABLED", "true").lower()
        if enabled not in {"1", "true", "yes"}:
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
            except Exception as exc:
                add_notification("automation-error", "Scheduler error", str(exc)[:200])

    async def tick(self) -> None:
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

            # interval / once
            if item.next_run_at is None:
                from datetime import timedelta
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
                result = await self._execute_action(item)
                finish_run(run.id, "succeeded", result=result[:1000])
                last_error = None
                break
            except Exception as exc:
                last_error = str(exc)
                finish_run(run.id, "failed", error=last_error[:500])

        if last_error is not None:
            add_notification("automation-error", item.name, last_error[:200])
            _os_notify(f"Automation failed: {item.name}", last_error[:200])
            result = f"failed: {last_error}"

        current = get_automation(item.id)
        if current is None or current.status == "cancelled":
            return result

        if item.trigger_kind == "once":
            set_automation(item.id, enabled=False, status="done", next_run_at=None)
        elif item.trigger_kind == "interval":
            next_run = datetime.now() + timedelta(seconds=int(item.trigger_value))
            set_automation(item.id, next_run_at=next_run.isoformat())

        return result

    async def _execute_action(self, item: Automation) -> str:
        """Dispatch to the right action handler."""

        # ── notify: Windows toast + in-app notification ──────────────────
        if item.action_kind == "notify":
            _os_notify(item.name, item.action_value)
            add_notification("automation", item.name, item.action_value)
            return item.action_value

        # ── os_notify: Windows toast only (no in-app clutter) ────────────
        if item.action_kind == "os_notify":
            _os_notify(item.name, item.action_value)
            return f"notified: {item.action_value}"

        # ── tool: run any registered tool directly ────────────────────────
        if item.action_kind == "tool":
            result = await run_tool_action(
                item.action_value,
                task_id=item.id,
                approval_handler=self.approval_handler,
            )
            add_notification("automation", item.name, result[:200])
            _os_notify(item.name, result[:200])
            return result

        # ── prompt: ask the AI and show its reply ─────────────────────────
        if item.action_kind == "prompt":
            # Wire in the full tool registry so the model can act, not just talk
            result = await self._prompt_runner(item.action_value)
            add_notification("automation", item.name, result[:200])
            _os_notify(item.name, result[:200])
            return result

        # ── job: start a durable Cowork-lite job from a template ───────────
        if item.action_kind == "job":
            from personal_agent.jobs import run_template

            job = await run_template(item.action_value.strip())
            result = f"job {job.id} ({job.status}): {job.goal[:120]}"
            add_notification("automation", item.name, result[:200])
            _os_notify(item.name, result[:200])
            return result

        raise ValueError(f"unknown action_kind: {item.action_kind!r}")


engine = AutomationEngine()
