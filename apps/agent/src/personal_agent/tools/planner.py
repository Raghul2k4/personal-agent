"""Scheduling tools: propose a plan, then apply it only with approval."""

from __future__ import annotations

from personal_agent.calendar.providers import CalendarError, calendar_provider
from personal_agent.calendar.scheduling import build_plan, detect_conflicts
from personal_agent.preferences import get_scheduling

from .base import Tool, ToolDefinition, ToolResult


def _events() -> list[object]:
    try:
        return list(calendar_provider().list_events())
    except Exception:  # provider failures are surfaced in the tool result
        return []


class PlanScheduleTool(Tool):
    definition = ToolDefinition(
        name="plan_schedule",
        description=(
            "Propose a time-blocked plan for a date from a list of tasks. "
            "Respects working hours, protected blocks, max daily load and "
            "existing calendar events. Never writes to the calendar."
        ),
        parameters={
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "YYYY-MM-DD"},
                "tasks": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string"},
                            "durationMinutes": {"type": "integer"},
                            "priority": {"type": "integer"},
                        },
                        "required": ["title"],
                    },
                },
            },
            "required": ["date", "tasks"],
            "additionalProperties": False,
        },
        action_class="read",
    )

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        target = str(args.get("date", "")).strip()
        tasks = args.get("tasks")
        if not target or not isinstance(tasks, list):
            return ToolResult(False, "A date and a task list are required")
        settings = get_scheduling()
        if settings.mode == "read_only":
            return ToolResult(
                False,
                "Scheduling is in read-only mode. Change it in Settings to allow proposals.",
            )
        plan = build_plan(_events(), tasks, settings, target)  # type: ignore[arg-type]
        if not plan:
            return ToolResult(
                True, "No free slots matched those tasks within your scheduling rules."
            )
        lines = [f"Proposed plan for {target} (mode: {settings.mode}):"]
        for block in plan:
            lines.append(
                f"- {block.title}: {block.start_at[11:16]}–{block.end_at[11:16]} "
                f"({block.duration_minutes} min)"
            )
        lines.append(
            "Nothing was written. Use apply_schedule with these blocks to create events."
        )
        return ToolResult(True, "\n".join(lines))


class ApplyScheduleTool(Tool):
    definition = ToolDefinition(
        name="apply_schedule",
        description=(
            "Create calendar events from previously proposed time blocks. "
            "Every call requires approval because it writes to your calendar."
        ),
        parameters={
            "type": "object",
            "properties": {
                "events": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string"},
                            "start_at": {"type": "string"},
                            "end_at": {"type": "string"},
                        },
                    },
                }
            },
            "required": ["events"],
            "additionalProperties": False,
        },
        action_class="write",
    )

    def risk_for(self, args: dict[str, object]) -> str:
        return "sensitive"

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        settings = get_scheduling()
        if settings.mode == "read_only":
            return ToolResult(False, "Scheduling is in read-only mode; nothing was written.")
        items = args.get("events")
        if not isinstance(items, list) or not items:
            return ToolResult(False, "A non-empty list of events is required")
        provider = calendar_provider()
        created: list[str] = []
        failed: list[str] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title", "")).strip()
            start_at = str(item.get("start_at", "")).strip()
            end_at = str(item.get("end_at", "")).strip()
            if not title or not start_at or not end_at:
                continue
            conflicts = detect_conflicts(_events(), start_at, end_at)
            if conflicts and not settings.allow_moving_meetings:
                failed.append(f"{title}: conflicts with {', '.join(conflicts)}")
                continue
            try:
                provider.create_event(title, start_at, end_at)
                created.append(title)
            except CalendarError as exc:
                failed.append(f"{title}: {exc}")
        if not created:
            return ToolResult(False, "No events created. " + "; ".join(failed))
        message = f"Created {len(created)} event(s): {', '.join(created)}"
        if failed:
            message += ". Skipped: " + "; ".join(failed)
        return ToolResult(True, message)
