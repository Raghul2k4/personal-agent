"""Google tools enabled by the Connectors OAuth flow.

Each tool calls ``google_auth.access_token()``, which refreshes the token when
needed. Nothing is cached in the model context beyond the small response text.
"""

from __future__ import annotations

import asyncio
import base64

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


def _extract_body(payload: dict[str, object]) -> str:
    """Extract a plain-text body preview from a Gmail message payload."""
    mime = str(payload.get("mimeType", ""))
    body = payload.get("body")
    if isinstance(body, dict) and body.get("data") and mime == "text/plain":
        raw = str(body["data"])
        try:
            decoded = base64.urlsafe_b64decode(raw + "==").decode("utf-8", errors="replace")
            return decoded.strip()
        except Exception:
            return ""
    parts = payload.get("parts")
    if isinstance(parts, list):
        for part in parts:
            if isinstance(part, dict):
                text = _extract_body(part)
                if text:
                    return text
    return ""


def _format_gmail_message(msg: dict[str, object], index: int) -> str:
    payload = msg.get("payload")
    headers: dict[str, str] = {}
    body_text = ""
    if isinstance(payload, dict):
        raw_headers = payload.get("headers")
        if isinstance(raw_headers, list):
            for header in raw_headers:
                if isinstance(header, dict):
                    name = str(header.get("name", "")).lower()
                    if name in ("from", "subject", "date"):
                        headers[name] = str(header.get("value", ""))
        body_text = _extract_body(payload)
    snippet = str(msg.get("snippet", "")).strip()
    preview = (body_text or snippet)[:800]
    subject = headers.get("subject", "(No subject)")
    sender = headers.get("from", "Unknown sender")
    date = headers.get("date", "")
    msg_id = str(msg.get("id", ""))
    lines = [
        f"{index}. Subject: {subject}",
        f"   From: {sender}",
    ]
    if date:
        lines.append(f"   Date: {date}")
    if msg_id:
        lines.append(f"   ID: {msg_id}")
    if preview:
        lines.append(f"   Content: {preview}")
    return "\n".join(lines)


class GoogleGmailSearchTool(Tool):
    definition = ToolDefinition(
        name="google_gmail_search",
        description=(
            "Search or list emails in the connected Gmail account and return "
            "sender, subject, date, and body preview. Leave query empty or pass "
            "'in:inbox' to read the latest emails."
        ),
        parameters={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "Gmail search query (e.g. 'in:inbox', 'from:alice', 'is:unread')."
                    ),
                },
                "max_results": {"type": "integer", "minimum": 1, "maximum": 10},
            },
            "additionalProperties": False,
        },
        action_class="read",
    )

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        query = str(args.get("query", "")).strip()
        try:
            token = access_token()
        except ConnectorError as exc:
            return _unavailable(exc)
        limit = min(int(args.get("max_results", 5)), 10)
        params: dict[str, object] = {"maxResults": limit}
        if query:
            params["q"] = query
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                response = await client.get(
                    GMAIL_API,
                    headers=_headers(token),
                    params=params,
                )
                if response.status_code != 200:
                    return ToolResult(False, f"Gmail returned {response.status_code}")
                messages = response.json().get("messages", [])[:limit]
                if not messages:
                    return ToolResult(True, "No matching Gmail messages.")

                async def _fetch(msg_id: str) -> dict[str, object] | None:
                    detail = await client.get(
                        f"{GMAIL_API}/{msg_id}",
                        headers=_headers(token),
                        params={"format": "full"},
                    )
                    if detail.status_code == 200:
                        data = detail.json()
                        return data if isinstance(data, dict) else None
                    return None

                fetched = await asyncio.gather(
                    *(_fetch(str(item.get("id", ""))) for item in messages if item.get("id"))
                )
        except httpx.HTTPError as exc:
            return ToolResult(False, f"Gmail request failed: {exc}")

        formatted = [
            _format_gmail_message(msg, idx + 1)
            for idx, msg in enumerate(fetched)
            if msg is not None
        ]
        if not formatted:
            return ToolResult(True, "No matching Gmail messages.")
        return ToolResult(True, "\n\n".join(formatted))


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


class GoogleGmailDraftTool(Tool):
    definition = ToolDefinition(
        name="google_gmail_draft",
        description=(
            "Create an email draft (never sends it) in the connected Gmail "
            "account. Requires approval."
        ),
        parameters={
            "type": "object",
            "properties": {
                "to": {"type": "string"},
                "subject": {"type": "string"},
                "body": {"type": "string"},
            },
            "required": ["to", "subject", "body"],
            "additionalProperties": False,
        },
        action_class="send",
    )

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        try:
            token = access_token()
        except ConnectorError as exc:
            return ToolResult(False, f"Google connector unavailable: {exc}")
        to = str(args.get("to", "")).strip()
        subject = str(args.get("subject", "")).strip()
        body = str(args.get("body", ""))
        if not to or not subject:
            return ToolResult(False, "Recipient and subject are required")
        raw = base64.urlsafe_b64encode(
            f"To: {to}\r\nSubject: {subject}\r\n\r\n{body}".encode()
        ).decode("ascii")
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                response = await client.post(
                    "https://gmail.googleapis.com/gmail/v1/users/me/drafts",
                    headers=_headers(token),
                    json={"message": {"raw": raw}},
                )
        except httpx.HTTPError as exc:
            return ToolResult(False, f"Gmail draft failed: {exc}")
        if response.status_code not in (200, 201):
            return ToolResult(False, f"Gmail returned {response.status_code}")
        identifier = str(response.json().get("id", ""))
        return ToolResult(True, f"Draft created ({identifier}); nothing was sent.")


class GoogleDocCreateTool(Tool):
    definition = ToolDefinition(
        name="google_doc_create",
        description=(
            "Create a Google Doc with a title and optional body text in the "
            "connected account. Requires approval."
        ),
        parameters={
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "body": {"type": "string"},
            },
            "required": ["title"],
            "additionalProperties": False,
        },
        action_class="write",
    )

    def risk_for(self, args: dict[str, object]) -> str:
        return "sensitive"

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        try:
            token = access_token()
        except ConnectorError as exc:
            return ToolResult(False, f"Google connector unavailable: {exc}")
        title = str(args.get("title", "")).strip()
        body = str(args.get("body", ""))
        if not title:
            return ToolResult(False, "A title is required")
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                created = await client.post(
                    "https://docs.googleapis.com/v1/documents",
                    headers=_headers(token),
                    json={"title": title},
                )
                if created.status_code not in (200, 201):
                    return ToolResult(False, f"Docs API returned {created.status_code}")
                document_id = str(created.json().get("documentId", ""))
                if body:
                    update = await client.post(
                        f"https://docs.googleapis.com/v1/documents/{document_id}:batchUpdate",
                        headers=_headers(token),
                        json={
                            "requests": [
                                {
                                    "insertText": {
                                        "location": {"index": 1},
                                        "text": body[:20_000],
                                    }
                                }
                            ]
                        },
                    )
                    if update.status_code != 200:
                        return ToolResult(
                            True,
                            f"Doc created ({document_id}) but body insert failed: "
                            f"{update.status_code}",
                        )
        except httpx.HTTPError as exc:
            return ToolResult(False, f"Docs request failed: {exc}")
        return ToolResult(True, f"Created Google Doc '{title}' ({document_id}).")
