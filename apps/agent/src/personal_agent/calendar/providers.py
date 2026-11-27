"""Calendar providers behind one interface.

Default is a local store (no Google account needed). The Google provider uses an
OAuth access token from Windows Credential Manager and never stores it in text.
"""

from __future__ import annotations

import os
from typing import Protocol

import httpx

from personal_agent.credentials import get_google_token
from personal_agent.google_auth import access_token as google_access_token
from personal_agent.storage.database import open_database

from .store import CalendarEvent, add_event, list_events

PROVIDER_ENV = "AGENT_CALENDAR_PROVIDER"
GOOGLE_API = "https://www.googleapis.com/calendar/v3/calendars/primary/events"


class CalendarError(RuntimeError):
    """A calendar provider failure that should be shown to the user."""


class CalendarProvider(Protocol):
    name: str

    def list_events(self) -> list[CalendarEvent]: ...

    def create_event(
        self, title: str, start_at: str, end_at: str
    ) -> CalendarEvent: ...


class LocalCalendarProvider:
    name = "local"

    def list_events(self) -> list[CalendarEvent]:
        with open_database() as connection:
            return list_events(connection)

    def create_event(
        self, title: str, start_at: str, end_at: str
    ) -> CalendarEvent:
        return add_event(title, start_at, end_at, source="local")


class GoogleCalendarProvider:
    name = "google"

    def __init__(self, token: str) -> None:
        self._token = token

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._token}",
            "Content-Type": "application/json",
        }

    def list_events(self) -> list[CalendarEvent]:
        with httpx.Client(timeout=20) as client:
            response = client.get(
                GOOGLE_API,
                headers=self._headers(),
                params={"singleEvents": True, "maxResults": 100},
            )
            if response.status_code != 200:
                raise CalendarError(f"Google Calendar returned {response.status_code}")
            items = response.json().get("items", [])
        events: list[CalendarEvent] = []
        for item in items:
            start = item.get("start", {}).get("dateTime") or item.get("start", {}).get("date", "")
            end = item.get("end", {}).get("dateTime") or item.get("end", {}).get("date", "")
            if start and end:
                events.append(
                    CalendarEvent(
                        str(item.get("id", "")),
                        str(item.get("summary", "Untitled")),
                        start,
                        end,
                        "google",
                        "",
                    )
                )
        return events

    def create_event(
        self, title: str, start_at: str, end_at: str
    ) -> CalendarEvent:
        with httpx.Client(timeout=20) as client:
            response = client.post(
                GOOGLE_API,
                headers=self._headers(),
                json={
                    "summary": title,
                    "start": {"dateTime": start_at},
                    "end": {"dateTime": end_at},
                },
            )
            if response.status_code not in (200, 201):
                raise CalendarError(f"Google Calendar returned {response.status_code}")
            item = response.json()
        return CalendarEvent(
            str(item.get("id", "")),
            title,
            start_at,
            end_at,
            "google",
            "",
        )


def calendar_provider() -> CalendarProvider:
    name = os.environ.get(PROVIDER_ENV, "").strip().lower()
    if name == "local":
        return LocalCalendarProvider()
    if name in {"", "google"}:
        # A connected Google account takes precedence unless the user forced
        # the local provider explicitly.
        try:
            return GoogleCalendarProvider(google_access_token())
        except Exception:
            if name == "google":
                token = get_google_token()
                if token:
                    return GoogleCalendarProvider(token)
                raise CalendarError(
                    "Google is not connected. Connect it in the Connectors tab."
                ) from None
            return LocalCalendarProvider()
    raise CalendarError(f"unknown calendar provider: {name}")
