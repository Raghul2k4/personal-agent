"""OAuth 2.1 PKCE for remote MCP servers.

Implements the common flow: discover metadata, dynamic client registration,
local loopback redirect, code exchange, and token refresh. All secrets (client
registration and tokens) go to the OS credential store; SQLite holds only the
auth mode and the keyring identifiers.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from personal_agent.credentials import get_secret, store_secret


@dataclass
class OAuthSession:
    server_id: str
    state: str
    verifier: str
    redirect_uri: str
    authorization_url: str
    token_endpoint: str
    client_id: str
    code: str | None = None
    error: str | None = None
    ready: threading.Event = field(default_factory=threading.Event)
    server: HTTPServer | None = None


_sessions: dict[str, OAuthSession] = {}
_lock = threading.Lock()


def token_key(server_id: str) -> str:
    return f"mcp:{server_id}:oauth-tokens"


def client_key(server_id: str) -> str:
    return f"mcp:{server_id}:oauth-client"


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _discover(server_url: str) -> dict[str, object]:
    parsed = urlparse(server_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    candidates = [
        f"{origin}/.well-known/oauth-authorization-server{parsed.path.rstrip('/')}",
        f"{origin}/.well-known/oauth-authorization-server",
        f"{origin}/.well-known/openid-configuration",
    ]
    with httpx.Client(timeout=10, follow_redirects=True) as client:
        for url in candidates:
            try:
                response = client.get(url)
            except httpx.HTTPError:
                continue
            if response.status_code == 200:
                data = response.json()
                if isinstance(data, dict) and "authorization_endpoint" in data:
                    return data
    raise RuntimeError("could not discover OAuth metadata for this MCP server")


def _register(server_url: str, metadata: dict[str, object], redirect_uri: str) -> str:
    endpoint = str(metadata.get("registration_endpoint") or "")
    if not endpoint:
        raise RuntimeError("server does not support dynamic client registration")
    payload = {
        "redirect_uris": [redirect_uri],
        "client_name": "Personal Agent Desktop",
        "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
    }
    with httpx.Client(timeout=10) as client:
        response = client.post(
            endpoint,
            json=payload,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
        )
    if response.status_code not in (200, 201):
        raise RuntimeError(f"client registration failed: {response.status_code}")
    client_id = response.json().get("client_id")
    if not isinstance(client_id, str) or not client_id:
        raise RuntimeError("registration response had no client_id")
    return client_id


class _CallbackHandler(BaseHTTPRequestHandler):
    session: OAuthSession

    def do_GET(self) -> None:  # noqa: N802
        query = parse_qs(urlparse(self.path).query)
        self.session.code = (query.get("code") or [None])[0]
        self.session.error = (query.get("error") or [None])[0]
        body = (
            b"<html><body><h1>Authorization complete</h1>"
            b"<p>You can close this window.</p></body></html>"
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        self.session.ready.set()

    def log_message(self, format: str, *args: object) -> None:
        return


def start_oauth(server_id: str, server_url: str) -> dict[str, object]:
    """Begin a PKCE flow and return the URL the user must open."""
    metadata = _discover(server_url)
    server = HTTPServer(("127.0.0.1", 0), _CallbackHandler)
    port = server.server_address[1]
    redirect_uri = f"http://127.0.0.1:{port}/callback"
    client_id = _register(server_url, metadata, redirect_uri)

    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()
    state = secrets.token_urlsafe(24)
    session = OAuthSession(
        server_id=server_id,
        state=state,
        verifier=verifier,
        redirect_uri=redirect_uri,
        authorization_url="",
        token_endpoint=str(metadata.get("token_endpoint", "")),
        client_id=client_id,
        server=server,
    )
    _CallbackHandler.session = session
    threading.Thread(target=server.serve_forever, daemon=True).start()

    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "state": state,
        "code_challenge": _challenge(verifier),
        "code_challenge_method": "S256",
        "resource": server_url,
    }
    scope = metadata.get("scopes_supported")
    if isinstance(scope, list) and scope:
        params["scope"] = " ".join(str(item) for item in scope)
    authorization_endpoint = str(metadata["authorization_endpoint"])
    separator = "&" if "?" in authorization_endpoint else "?"
    session.authorization_url = f"{authorization_endpoint}{separator}{urlencode(params)}"

    with _lock:
        _sessions[server_id] = session
    store_secret(
        client_key(server_id),
        json.dumps({"client_id": client_id, "redirect_uri": redirect_uri}),
    )
    return {
        "authorizationUrl": session.authorization_url,
        "state": state,
        "redirectUri": redirect_uri,
    }


def finish_oauth(server_id: str, timeout: int = 180) -> dict[str, object]:
    """Wait for the loopback callback, exchange the code, and store tokens."""
    with _lock:
        session = _sessions.get(server_id)
    if session is None:
        raise RuntimeError("no OAuth flow in progress for this server")
    if not session.ready.wait(timeout):
        raise RuntimeError("authorization was not completed in time")
    if session.error:
        raise RuntimeError(f"authorization failed: {session.error}")
    if not session.code:
        raise RuntimeError("authorization returned no code")
    if session.server is not None:
        session.server.shutdown()
        session.server.server_close()
    with _lock:
        _sessions.pop(server_id, None)

    payload = {
        "grant_type": "authorization_code",
        "code": session.code,
        "redirect_uri": session.redirect_uri,
        "client_id": session.client_id,
        "code_verifier": session.verifier,
        "resource": session.redirect_uri,
    }
    with httpx.Client(timeout=15) as client:
        response = client.post(
            session.token_endpoint,
            data=payload,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            },
        )
    if response.status_code != 200:
        raise RuntimeError(f"token exchange failed: {response.status_code}")
    tokens = response.json()
    tokens["expires_at"] = time.time() + float(tokens.get("expires_in") or 3600)
    tokens["client_id"] = session.client_id
    tokens["token_endpoint"] = session.token_endpoint
    store_secret(token_key(server_id), json.dumps(tokens))
    return {
        "expiresIn": tokens.get("expires_in"),
        "scope": tokens.get("scope"),
        "hasRefreshToken": bool(tokens.get("refresh_token")),
    }


def cancel_oauth(server_id: str) -> bool:
    with _lock:
        session = _sessions.pop(server_id, None)
    if session is None:
        return False
    if session.server is not None:
        session.server.shutdown()
        session.server.server_close()
    return True


def access_token(server_id: str) -> str | None:
    raw = get_secret(token_key(server_id))
    if not raw:
        return None
    try:
        tokens = json.loads(raw)
    except ValueError:
        return None
    access = tokens.get("access_token")
    return access if isinstance(access, str) and access else None


def refresh_if_needed(server_id: str) -> str | None:
    """Return a valid access token, refreshing with the stored token if possible."""
    raw = get_secret(token_key(server_id))
    if not raw:
        return None
    try:
        tokens = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(tokens, dict):
        return None
    expiry = float(tokens.get("expires_at") or 0)
    if tokens.get("access_token") and (not expiry or expiry > time.time() + 30):
        return str(tokens["access_token"])
    refresh = tokens.get("refresh_token")
    if not refresh:
        return str(tokens.get("access_token")) if tokens.get("access_token") else None
    token_endpoint = str(tokens.get("token_endpoint") or "")
    if not token_endpoint:
        return None
    payload = {
        "grant_type": "refresh_token",
        "refresh_token": refresh,
        "client_id": str(tokens.get("client_id") or ""),
    }
    with httpx.Client(timeout=15) as client:
        response = client.post(
            token_endpoint,
            data=payload,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
    if response.status_code != 200:
        return None
    refreshed = response.json()
    refreshed.setdefault("refresh_token", refresh)
    store_secret(token_key(server_id), json.dumps(refreshed))
    return str(refreshed.get("access_token") or "")
