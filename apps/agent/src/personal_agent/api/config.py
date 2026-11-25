"""Boundary validation for bridge configuration.

The bridge must stay on loopback and must never run without a session token.
Both rules are enforced here so every entry point shares the same guarantees.
"""

from __future__ import annotations

import os
from hmac import compare_digest

TOKEN_ENV = "PERSONAL_AGENT_SESSION_TOKEN"
HOST_ENV = "AGENT_HOST"
PORT_ENV = "AGENT_PORT"

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class ConfigurationError(RuntimeError):
    """Raised when the bridge cannot be started safely."""


def get_session_token() -> str:
    """Return the per-session token supplied by the parent process."""
    token = os.environ.get(TOKEN_ENV)
    if not token:
        raise ConfigurationError(f"{TOKEN_ENV} is not set; refusing to serve requests")
    return token


def token_matches(provided: str | None) -> bool:
    """Constant-time comparison of the presented token with the session token."""
    if not provided:
        return False
    return compare_digest(provided, get_session_token())


def get_bind_host() -> str:
    """Return the loopback-only bind address."""
    host = os.environ.get(HOST_ENV, "127.0.0.1")
    if host not in _LOOPBACK_HOSTS:
        raise ConfigurationError(
            f"refusing to bind to {host!r}; the bridge is loopback-only"
        )
    return host


def get_bind_port() -> int:
    """Return the configured port, defaulting to 8787."""
    raw = os.environ.get(PORT_ENV, "8787")
    try:
        port = int(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{PORT_ENV} must be an integer, got {raw!r}") from exc
    if not 1 <= port <= 65535:
        raise ConfigurationError(f"{PORT_ENV} out of range: {port}")
    return port
