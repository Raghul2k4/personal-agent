"""Google connector: PKCE authorization-code flow and token lifecycle.

The desktop connector uses the OAuth 2.0 installed-app flow:

1. the UI stores a public OAuth *client id* (not a secret) and asks for a URL;
2. the system browser opens Google's consent screen;
3. Google redirects to a loopback listener in this process with a one-time code;
4. the code is exchanged with PKCE for an access/refresh token pair;
5. the token set is written to Windows Credential Manager, never to a file.

No client secret is required for a Google Desktop OAuth client.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from personal_agent.credentials import (
    delete_google_connector,
    get_google_client_secret,
    get_google_connector,
    store_google_connector,
)
from personal_agent.storage.database import open_database

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"
REDIRECT_URI = "http://127.0.0.1:8790/callback"
CLIENT_ID_ENV = "GOOGLE_CLIENT_ID"
# Advanced/testing overrides for white-label or self-hosted OAuth endpoints.
AUTH_URL_ENV = "GOOGLE_AUTH_URL"
TOKEN_URL_ENV = "GOOGLE_TOKEN_URL"
USERINFO_URL_ENV = "GOOGLE_USERINFO_URL"

SCOPES = (
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/userinfo.email",
)


class ConnectorError(RuntimeError):
    """A user-facing connector failure."""


_pending: dict[str, tuple[str, threading.Event]] = {}
_result: dict[str, tuple[bool, str]] = {}
_server: ThreadingHTTPServer | None = None


def _endpoint(env_name: str, default: str) -> str:
    import os

    return os.environ.get(env_name, default).strip() or default


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def get_client_id() -> str:
    import os
    from pathlib import Path

    # Administrator-provided config: drop connectors.json into the app-data
    # directory and end users never see any setup screen.
    config_dir = os.environ.get("AGENT_CONFIG_DIR", "").strip()
    if config_dir:
        path = Path(config_dir) / "connectors.json"
        try:
            # utf-8-sig also accepts a BOM written by PowerShell's UTF8 encoder.
            payload = json.loads(path.read_text(encoding="utf-8-sig"))
            configured = str(payload.get("googleClientId", "")).strip()
            if configured:
                return configured
        except (OSError, ValueError, TypeError):
            pass
    configured = os.environ.get(CLIENT_ID_ENV, "").strip()
    if configured:
        return configured
    with open_database() as connection:
        row = connection.execute(
            "SELECT config_json FROM connector_settings WHERE name = ?", ("google",)
        ).fetchone()
    if row is None:
        return ""
    try:
        return str(json.loads(row[0]).get("clientId", ""))
    except (ValueError, TypeError):
        return ""


def set_client_id(client_id: str) -> None:
    value = client_id.strip()
    if not value:
        raise ConnectorError("Client ID cannot be empty")
    with open_database() as connection:
        connection.execute(
            "INSERT INTO connector_settings(name, config_json, updated_at) "
            "VALUES (?, ?, datetime('now')) "
            "ON CONFLICT(name) DO UPDATE SET config_json = excluded.config_json, "
            "updated_at = excluded.updated_at",
            ("google", json.dumps({"clientId": value})),
        )
        connection.commit()


class _CallbackHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - stdlib handler API
        query = parse_qs(urlparse(self.path).query)
        state = (query.get("state") or [""])[0]
        code = (query.get("code") or [""])[0]
        error = (query.get("error") or [""])[0]
        pending = _pending.get(state)
        if pending is None:
            self.send_response(400)
            self.end_headers()
            self.wfile.write(b"Unknown sign-in request. You can close this window.")
            return

        verifier, done = pending
        if error or not code:
            _result[state] = (False, error or "Google did not return an authorization code")
        else:
            try:
                _exchange(code, verifier)
                _result[state] = (True, "connected")
            except (ConnectorError, httpx.HTTPError) as exc:
                _result[state] = (False, str(exc))
        done.set()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(
            b"<html><body style='font-family:system-ui;background:#000;color:#fff;"
            b"display:grid;place-items:center;height:100vh;margin:0'>"
            b"<div style='text-align:center'><h2>Connected</h2>"
            b"<p style='opacity:.6'>You can close this window and return to Companion.</p>"
            b"</div></body></html>"
        )

    def log_message(self, format: str, *args: object) -> None:
        # Never log callback URLs: they contain authorization codes.
        return


def _exchange(code: str, verifier: str) -> None:
    client_id = get_client_id()
    if not client_id:
        raise ConnectorError("No Google client ID configured")
    secret = get_google_client_secret() or ""
    with httpx.Client(timeout=30) as client:
        response = client.post(
            _endpoint(TOKEN_URL_ENV, TOKEN_URL),
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": secret,
                "redirect_uri": REDIRECT_URI,
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            },
        )
        if response.status_code != 200:
            detail = response.text[:300]
            raise ConnectorError(
                f"Google token exchange failed ({response.status_code}): {detail}"
            )
        token = response.json()
        access = str(token.get("access_token", ""))
        if not access:
            raise ConnectorError("Google did not return an access token")
        email = ""
        profile = client.get(
            _endpoint(USERINFO_URL_ENV, USERINFO_URL),
            headers={"Authorization": f"Bearer {access}"},
        )
        if profile.status_code == 200:
            email = str(profile.json().get("email", ""))
    store_google_connector(
        json.dumps(
            {
                "access_token": access,
                "refresh_token": str(token.get("refresh_token", "")),
                "expires_at": time.time() + int(token.get("expires_in", 3600)),
                "scope": str(token.get("scope", "")),
                "email": email,
            }
        )
    )


def _ensure_server() -> None:
    global _server
    if _server is not None:
        return
    try:
        server = ThreadingHTTPServer(("127.0.0.1", 8790), _CallbackHandler)
    except OSError as exc:
        raise ConnectorError(
            "Port 8790 is in use. Close the other application and try again."
        ) from exc
    server.daemon_threads = True
    _server = server
    threading.Thread(target=server.serve_forever, daemon=True).start()


def begin_connect() -> tuple[str, str]:
    """Start the loopback listener. Returns ``(state, consent_url)``."""
    client_id = get_client_id()
    if not client_id:
        raise ConnectorError(
            "Set a Google Desktop OAuth client ID in Connectors first."
        )
    _ensure_server()
    verifier = secrets.token_urlsafe(64)
    state = secrets.token_urlsafe(24)
    _pending[state] = (verifier, threading.Event())
    params = {
        "client_id": client_id,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "state": state,
        "code_challenge": _challenge(verifier),
        "code_challenge_method": "S256",
        "access_type": "offline",
        "prompt": "consent",
    }
    auth_url = _endpoint(AUTH_URL_ENV, AUTH_URL)
    return state, f"{auth_url}?{urlencode(params)}"


def finish_connect(state: str, timeout: float = 180.0) -> None:
    """Wait for the browser callback and surface any failure."""
    pending = _pending.get(state)
    if pending is None:
        raise ConnectorError("Unknown sign-in request")
    _verifier, done = pending
    if not done.wait(timeout):
        raise ConnectorError("Google sign-in timed out. Try connecting again.")
    ok, message = _result.pop(state, (False, "no callback received"))
    _pending.pop(state, None)
    if not ok:
        raise ConnectorError(message)


def _read_token() -> dict[str, object] | None:
    raw = get_google_connector()
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def access_token() -> str:
    """Return a valid access token, refreshing it when needed."""
    token = _read_token()
    if token is None:
        raise ConnectorError("Google is not connected")
    expires_at = float(token.get("expires_at", 0))
    access = str(token.get("access_token", ""))
    refresh = str(token.get("refresh_token", ""))
    if access and expires_at - time.time() > 60:
        return access
    if not refresh:
        raise ConnectorError("Google connection expired; reconnect it in Connectors")
    with httpx.Client(timeout=30) as client:
        response = client.post(
            _endpoint(TOKEN_URL_ENV, TOKEN_URL),
            data={
                "client_id": get_client_id(),
                "client_secret": get_google_client_secret() or "",
                "refresh_token": refresh,
                "grant_type": "refresh_token",
            },
        )
    if response.status_code != 200:
        raise ConnectorError("Google refresh failed; reconnect in Connectors")
    payload = response.json()
    token["access_token"] = str(payload.get("access_token", ""))
    token["expires_at"] = time.time() + int(payload.get("expires_in", 3600))
    store_google_connector(json.dumps(token))
    return str(token["access_token"])


def status() -> dict[str, object]:
    """Non-secret connection state for the UI."""
    token = _read_token()
    configured = bool(get_client_id())
    secret_configured = bool(get_google_client_secret())
    if token is None:
        return {
            "connected": False,
            "clientIdConfigured": configured,
            "clientSecretConfigured": secret_configured,
            "email": "",
            "scopes": list(SCOPES),
            "expiresAt": None,
        }
    return {
        "connected": bool(token.get("access_token")),
        "clientIdConfigured": configured,
        "clientSecretConfigured": secret_configured,
        "email": str(token.get("email", "")),
        "scopes": str(token.get("scope", "")).split(),
        "expiresAt": token.get("expires_at"),
    }


def disconnect() -> None:
    delete_google_connector()


def set_client_secret(secret: str) -> None:
    from personal_agent.credentials import store_google_client_secret

    store_google_client_secret(secret)
