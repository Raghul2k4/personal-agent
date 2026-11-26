"""Credential storage boundary.

Secrets live in the Windows Credential Manager, never in source, `.env`, or the
local database. This module is the only place that reads them.
"""

from __future__ import annotations

import keyring
from keyring.errors import PasswordDeleteError

SERVICE = "personal-agent"
KILO_KEY_USERNAME = "kilo-api-key"
GOOGLE_TOKEN_USERNAME = "google-calendar-token"
GOOGLE_CONNECTOR_USERNAME = "google-connector-token"


def store_kilo_key(key: str) -> None:
    """Store the Kilo gateway key in the OS credential store."""
    if not key.strip():
        raise ValueError("empty API key")
    keyring.set_password(SERVICE, KILO_KEY_USERNAME, key.strip())


def get_kilo_key() -> str | None:
    """Read the Kilo gateway key from the OS credential store."""
    return keyring.get_password(SERVICE, KILO_KEY_USERNAME)


def store_google_token(token: str) -> None:
    """Store a Google OAuth access token in the OS credential store."""
    if not token.strip():
        raise ValueError("empty Google token")
    keyring.set_password(SERVICE, GOOGLE_TOKEN_USERNAME, token.strip())


def get_google_token() -> str | None:
    return keyring.get_password(SERVICE, GOOGLE_TOKEN_USERNAME)


def store_google_connector(payload: str) -> None:
    """Store the full OAuth token set; never returns it to callers."""
    if not payload.strip():
        raise ValueError("empty Google token")
    keyring.set_password(SERVICE, GOOGLE_CONNECTOR_USERNAME, payload.strip())


def get_google_connector() -> str | None:
    return keyring.get_password(SERVICE, GOOGLE_CONNECTOR_USERNAME)


def delete_google_connector() -> None:
    try:
        keyring.delete_password(SERVICE, GOOGLE_CONNECTOR_USERNAME)
    except PasswordDeleteError:
        pass
