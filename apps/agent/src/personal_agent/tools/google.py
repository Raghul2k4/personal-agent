"""Read-only Google tools enabled by the Connectors OAuth flow.

Each tool calls ``google_auth.access_token()``, which refreshes the token when
needed. Nothing is cached in the model context beyond the small response text.
"""

from __future__ import annotations

import httpx

from personal_agent.google_auth import ConnectorError, access_token

from .base import Tool, ToolDefinition, ToolResult

CALENDAR_API = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
DRIVE_API = "https://www.googleapis.com/drive/v3/files"


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _unavailable(exc: ConnectorError) -> ToolResult:
    return ToolResult(False, f"Google connector unavailable: {exc}")


class GoogleCalendarEventsTool(Tool):
    definition = ToolDefinition(
        name="google_calendar_events",
        description="List upcoming events from the connected Google Calendar.",
        parameters={
            "type": "object",
            "properties": {"max_results": {"type": "integer", "minimum": 1, "maximum": 50}},
            "additionalProperties": False,
        },
        action_class="read",
    )

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        try:
            token = access_token()
        except ConnectorError as exc:
            return _unavailable(exc)
        limit = min(int(args.get("max_results", 10)), 50)
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                response = await client.get(
                    CALENDAR_API,
                    headers=_headers(token),
                    params={"singleEvents": True, "orderBy": "startTime", "maxResults": limit},
                )
        except httpx.HTTPError as exc:
            return ToolResult(False, f"Google Calendar request failed: {exc}")
        if response.status_code != 200:
            return ToolResult(False, f"Google Calendar returned {response.status_code}")
        items = response.json().get("items", [])[:limit]
        if not items:
            return ToolResult(True, "No upcoming Google Calendar events.")
        lines = []
        for item in items:
            start = item.get("start", {}).get("dateTime") or item.get("start", {}).get("date", "")
            lines.append(f"- {item.get('summary', 'Untitled')} @ {start}")
        return ToolResult(True, "\n".join(lines))


class GoogleGmailSearchTool(Tool):
    definition = ToolDefinition(
        name="google_gmail_search",
        description="Search the connected Gmail account and return subject snippets.",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Gmail search query."},
                "max_results": {"type": "integer", "minimum": 1, "maximum": 25},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        action_class="read",
    )

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        query = str(args.get("query", "")).strip()
        if not query:
            return ToolResult(False, "A Gmail search query is required")
        try:
            token = access_token()
        except ConnectorError as exc:
            return _unavailable(exc)
        limit = min(int(args.get("max_results", 10)), 25)
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                response = await client.get(
                    GMAIL_API,
                    headers=_headers(token),
                    params={"q": query, "maxResults": limit},
                )
        except httpx.HTTPError as exc:
            return ToolResult(False, f"Gmail request failed: {exc}")
        if response.status_code != 200:
            return ToolResult(False, f"Gmail returned {response.status_code}")
        messages = response.json().get("messages", [])[:limit]
        if not messages:
            return ToolResult(True, "No matching Gmail messages.")
        return ToolResult(
            True,
            "\n".join(
                f"- {message.get('id', '')}" for message in messages
            ),
        )


class GoogleDriveSearchTool(Tool):
    definition = ToolDefinition(
        name="google_drive_search",
        description="Search file names in the connected Google Drive.",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Drive file name to search for."},
                "max_results": {"type": "integer", "minimum": 1, "maximum": 50},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        action_class="read",
    )

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        query = str(args.get("query", "")).strip().replace("'", "\\'")
        if not query:
            return ToolResult(False, "A Drive search query is required")
        try:
            token = access_token()
        except ConnectorError as exc:
            return _unavailable(exc)
        limit = min(int(args.get("max_results", 10)), 50)
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                response = await client.get(
                    DRIVE_API,
                    headers=_headers(token),
                    params={
                        "q": f"name contains '{query}' and trashed = false",
                        "pageSize": limit,
                        "fields": "files(id,name,mimeType,modifiedTime)",
                    },
                )
        except httpx.HTTPError as exc:
            return ToolResult(False, f"Drive request failed: {exc}")
        if response.status_code != 200:
            return ToolResult(False, f"Drive returned {response.status_code}")
        files = response.json().get("files", [])[:limit]
        if not files:
            return ToolResult(True, "No matching Drive files.")
        return ToolResult(
            True,
            "\n".join(
                f"- {item.get('name', '')} ({item.get('id', '')})" for item in files
            ),
        )
