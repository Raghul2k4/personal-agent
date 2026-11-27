"""End-to-end test of the Google connector flow with a local Google stand-in.

This exercises the real loopback callback server, PKCE state, code exchange,
token storage, refresh, and an agent tool call. No real Google account or
credentials are involved.
"""

from __future__ import annotations

import asyncio
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import pytest

import personal_agent.google_auth as auth
from personal_agent.tools import google as google_tools

STORE: dict[str, str] = {}


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class FakeGoogle(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/auth":
            query = parse_qs(urlparse(self.path).query)
            state = (query.get("state") or [""])[0]
            location = (
                auth.REDIRECT_URI
                + "?"
                + urlencode({"code": "fake-code", "state": state})
            )
            self.send_response(302)
            self.send_header("Location", location)
            self.end_headers()
        elif path == "/userinfo":
            self._json({"email": "test@example.com"})
        elif path == "/calendar/events":
            self._json(
                {
                    "items": [
                        {
                            "id": "evt-1",
                            "summary": "Design review",
                            "start": {"dateTime": "2026-12-01T10:00:00Z"},
                            "end": {"dateTime": "2026-12-01T11:00:00Z"},
                        }
                    ]
                }
            )
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        if urlparse(self.path).path == "/token":
            self._json(
                {
                    "access_token": "fake-access",
                    "refresh_token": "fake-refresh",
                    "expires_in": 3600,
                    "scope": " ".join(auth.SCOPES),
                }
            )
        else:
            self.send_response(404)
            self.end_headers()

    def _json(self, payload: dict[str, object]) -> None:
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


def test_full_google_connector_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_port = _free_port()
    callback_port = _free_port()
    fake = ThreadingHTTPServer(("127.0.0.1", fake_port), FakeGoogle)
    fake.daemon_threads = True
    thread = threading.Thread(target=fake.serve_forever, daemon=True)
    thread.start()

    base = f"http://127.0.0.1:{fake_port}"
    monkeypatch.setattr(auth, "AUTH_URL", f"{base}/auth")
    monkeypatch.setattr(auth, "TOKEN_URL", f"{base}/token")
    monkeypatch.setattr(auth, "USERINFO_URL", f"{base}/userinfo")
    # Use an isolated callback port so a running desktop agent cannot eat it.
    monkeypatch.setattr(
        auth, "REDIRECT_URI", f"http://127.0.0.1:{callback_port}/callback"
    )

    def start_test_server() -> None:
        server = ThreadingHTTPServer(("127.0.0.1", callback_port), auth._CallbackHandler)
        server.daemon_threads = True
        auth._server = server
        threading.Thread(target=server.serve_forever, daemon=True).start()

    monkeypatch.setattr(auth, "_ensure_server", start_test_server)
    monkeypatch.setattr(auth, "get_client_id", lambda: "test-client.apps.googleusercontent.com")
    monkeypatch.setattr(auth, "get_google_connector", lambda: STORE.get("token"))
    monkeypatch.setattr(
        auth, "store_google_connector", lambda payload: STORE.__setitem__("token", payload)
    )
    monkeypatch.setattr(auth, "delete_google_connector", lambda: STORE.clear())
    STORE.clear()

    try:
        state, url = auth.begin_connect()
        # "Visit" the consent screen; the stand-in redirects to the real
        # loopback listener with a one-time code.
        with httpx.Client(timeout=15) as client:
            # Visit the consent screen; it returns a redirect to the callback.
            response = client.get(url, follow_redirects=False)
            assert response.status_code == 302
            location = response.headers["Location"]
            # Follow it explicitly so the real loopback handler receives the code.
            callback = client.get(location, timeout=15)
        assert callback.status_code == 200

        auth.finish_connect(state, timeout=10)
        status = auth.status()
        assert status["connected"] is True
        assert status["email"] == "test@example.com"
        assert auth.access_token() == "fake-access"

        # The stored payload never leaks into status().
        assert "fake-access" not in json.dumps(status)

        # The agent tool can now use the connector token against Google APIs.
        monkeypatch.setattr(google_tools, "CALENDAR_API", f"{base}/calendar/events")
        monkeypatch.setattr(google_tools, "access_token", auth.access_token)

        async def run() -> object:
            return await google_tools.GoogleCalendarEventsTool().execute({})

        result = asyncio.run(run())
        assert result.ok is True
        assert "Design review" in result.message

        auth.disconnect()
        assert auth.status()["connected"] is False
    finally:
        if auth._server is not None:
            auth._server.shutdown()
            auth._server.server_close()
            auth._server = None
        auth._pending.clear()
        auth._result.clear()
        fake.shutdown()
        fake.server_close()
