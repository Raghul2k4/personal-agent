"""Connector contract tests: non-secret config, PKCE URL, and graceful tool failure."""

from __future__ import annotations

import asyncio
import json

import pytest

import personal_agent.google_auth as google_auth
from personal_agent.google_auth import ConnectorError
from personal_agent.storage import database
from personal_agent.tools.google import (
    GoogleDriveSearchTool,
    GoogleGmailSearchTool,
)


def test_client_id_config_roundtrip(
    monkeypatch: pytest.MonkeyPatch, tmp_path: object
) -> None:
    monkeypatch.setenv("AGENT_DB_PATH", str(tmp_path / "agent.db"))  # type: ignore[operator]
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    database.initialize()
    assert google_auth.get_client_id() == ""
    google_auth.set_client_id("  client-123.apps.googleusercontent.com  ")
    assert google_auth.get_client_id() == "client-123.apps.googleusercontent.com"


def test_admin_config_file_takes_precedence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: object
) -> None:
    config = tmp_path / "connectors.json"  # type: ignore[operator]
    # PowerShell 5 writes a BOM; the loader must tolerate it.
    config.write_text(
        '\ufeff{"googleClientId": "admin.apps.googleusercontent.com"}',
        encoding="utf-8",
    )
    monkeypatch.setenv("AGENT_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "env.apps.googleusercontent.com")
    assert google_auth.get_client_id() == "admin.apps.googleusercontent.com"


def test_status_never_exposes_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(google_auth, "get_google_connector", lambda: None)
    monkeypatch.setattr(google_auth, "get_client_id", lambda: "client-123")
    state = google_auth.status()
    assert state["connected"] is False
    assert state["clientIdConfigured"] is True
    assert "access_token" not in json.dumps(state)


def test_begin_connect_builds_pkce_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(google_auth, "get_client_id", lambda: "client-123")
    monkeypatch.setattr(google_auth, "_ensure_server", lambda: None)
    state, url = google_auth.begin_connect()
    assert "code_challenge_method=S256" in url
    assert f"state={state}" in url
    assert "gmail.readonly" in url
    assert "drive.readonly" in url
    assert "client_secret" not in url


def test_tools_report_missing_connector(monkeypatch: pytest.MonkeyPatch) -> None:
    def unavailable() -> str:
        raise ConnectorError("Google is not connected")

    monkeypatch.setattr("personal_agent.tools.google.access_token", unavailable)

    async def run() -> list[object]:
        gmail = await GoogleGmailSearchTool().execute({"query": "invoice"})
        drive = await GoogleDriveSearchTool().execute({"query": "report"})
        return [gmail, drive]

    results = asyncio.run(run())
    assert all(not result.ok for result in results)
    assert all("not connected" in result.message for result in results)


def test_gmail_search_fetches_subject_sender_and_body(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import base64

    import httpx

    monkeypatch.setattr("personal_agent.tools.google.access_token", lambda: "tok")
    encoded_body = base64.urlsafe_b64encode(b"Hi, meeting is at 4pm.").decode("ascii")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/messages"):
            return httpx.Response(200, json={"messages": [{"id": "m1", "threadId": "t1"}]})
        if request.url.path.endswith("/messages/m1"):
            return httpx.Response(
                200,
                json={
                    "id": "m1",
                    "snippet": "Hi, meeting",
                    "payload": {
                        "mimeType": "text/plain",
                        "headers": [
                            {"name": "Subject", "value": "Project Sync"},
                            {"name": "From", "value": "alice@example.com"},
                            {"name": "Date", "value": "Fri, 27 Nov 2026 10:00:00 +0530"},
                        ],
                        "body": {"data": encoded_body},
                    },
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    real_client = httpx.AsyncClient

    class PatchedClient(real_client):
        def __init__(self, *args: object, **kwargs: object) -> None:
            kwargs["transport"] = transport
            super().__init__(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("personal_agent.tools.google.httpx.AsyncClient", PatchedClient)

    result = asyncio.run(GoogleGmailSearchTool().execute({}))
    assert result.ok is True
    assert "Project Sync" in result.message
    assert "alice@example.com" in result.message
    assert "Hi, meeting is at 4pm." in result.message
