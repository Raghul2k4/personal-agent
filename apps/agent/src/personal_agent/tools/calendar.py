"""Calendar read/create tools. Creation always requires approval."""

from __future__ import annotations

from datetime import datetime

import personal_agent.runtime as runtime
from personal_agent.calendar.providers import CalendarError, calendar_provider
from personal_agent.calendar.scheduling import detect_conflicts

from .base import CancelCheck, OutputSink, Tool, ToolDefinition, ToolResult


class CalendarListTool(Tool):
    definition = ToolDefinition(
        name="calendar_list_events",
        description="List upcoming calendar events and check for conflicts.",
        parameters={"type": "object", "properties": {}, "additionalProperties": False},
        action_class="read",
    )

    async def execute(
        self,
        args: dict[str, object],
        on_output: OutputSink | None = None,
        should_cancel: CancelCheck | None = None,
    ) -> ToolResult:
        try:
            events = calendar_provider().list_events()
        except CalendarError as exc:
            return ToolResult(False, str(exc))
        if not events:
            return ToolResult(True, "No calendar events found.")
        lines = [f"{event.start_at} - {event.title}" for event in events]
        if on_output is not None:
            for line in lines:
                on_output(line + "\n")
        return ToolResult(True, "\n".join(lines))


class CalendarCreateTool(Tool):
    definition = ToolDefinition(
        name="calendar_create_event",
        description="Create a calendar event. Requires user approval.",
        parameters={
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "start_at": {"type": "string", "description": "ISO 8601 datetime."},
                "end_at": {"type": "string", "description": "ISO 8601 datetime."},
            },
            "required": ["title", "start_at", "end_at"],
            "additionalProperties": False,
        },
        action_class="send",
    )

    def scope_allowed(self, args: dict[str, object]) -> bool:
        if runtime.calendar_mode == "read-only":
            return False
        required = ("title", "start_at", "end_at")
        return all(isinstance(args.get(key), str) and args[key] for key in required)

    async def execute(
        self,
        args: dict[str, object],
        on_output: OutputSink | None = None,
        should_cancel: CancelCheck | None = None,
    ) -> ToolResult:
        try:
            start = datetime.fromisoformat(str(args["start_at"]))
            end = datetime.fromisoformat(str(args["end_at"]))
        except ValueError as exc:
            return ToolResult(False, f"invalid datetime: {exc}")
        if end <= start:
            return ToolResult(False, "end must be after start")

        provider = calendar_provider()
        try:
            conflicts = detect_conflicts(provider.list_events(), args["start_at"], args["end_at"])
            event = provider.create_event(
                str(args["title"]), args["start_at"], args["end_at"]
            )
        except CalendarError as exc:
            return ToolResult(False, str(exc))
        note = f"Conflicts: {', '.join(conflicts)}" if conflicts else "No conflicts"
        message = f"Scheduled {event.title} at {start.isoformat()}. {note}."
        if on_output is not None:
            on_output(message + "\n")
        return ToolResult(True, message)
