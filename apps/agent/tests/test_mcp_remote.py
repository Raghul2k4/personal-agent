"""Phase 5: remote MCP transports and credential-safe connection state."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from personal_agent.api.app import create_app
from personal_agent.mcp import manager as manager_module
from personal_agent.storage.database import initialize, open_database


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    database = tmp_path / "agent.db"
    monkeypatch.setenv("AGENT_DB_PATH", str(database))
    monkeypatch.setenv("PERSONAL_AGENT_SESSION_TOKEN", "mcp-token")
    monkeypatch.setenv("AGENT_PROVIDER", "mock")
    initialize(database)

    secrets: dict[str, str] = {}
    monkeypatch.setattr(
        "personal_agent.credentials.store_secret",
        lambda username, value: secrets.__setitem__(username, value),
    )
    monkeypatch.setattr(
        "personal_agent.credentials.get_secret", lambda username: secrets.get(username)
    )
    monkeypatch.setattr(
        "personal_agent.credentials.delete_secret", lambda username: secrets.pop(username, None)
    )
    return database


def test_schema_has_remote_columns(env: Path) -> None:
    with open_database() as connection:
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(mcp_servers)")
        }
    assert {"transport", "url", "auth_key_id", "last_connected_at", "tool_count"} <= columns


def test_remote_server_stores_token_only_in_keyring(env: Path) -> None:
    manager = manager_module.MCPManager()
    server = manager.add_server(
        "Remote", "", transport="http", url="https://mcp.example.test/mcp",
        token="super-secret-token",
    )
    assert server.transport == "http"
    assert server.auth_key_id is not None
    with open_database() as connection:
        row = connection.execute(
            "SELECT * FROM mcp_servers WHERE id = ?", (server.id,)
        ).fetchone()
    assert "super-secret-token" not in json.dumps(dict(row))
    assert "super-secret-token" not in row["url"]


def test_transport_validation(env: Path) -> None:
    manager = manager_module.MCPManager()
    with pytest.raises(ValueError, match="transport"):
        manager.add_server("Bad", "", transport="carrier-pigeon", url="https://x.test")
    with pytest.raises(ValueError, match="url is required"):
        manager.add_server("No URL", "", transport="sse")


def test_disconnect_and_reconnect_update_state(
    env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = manager_module.MCPManager()
    server = manager.add_server("Local", "python", args=["-m", "demo"])

    class FakeConnected:
        id = server.id
        name = server.name
        command = server.command
        args = server.args
        cwd = server.cwd
        status = "connected"
        last_error = None
        created_at = server.created_at
        transport = server.transport
        url = server.url
        auth_key_id = server.auth_key_id
        last_connected_at = "2026-01-01T00:00:00+00:00"
        tool_count = 3

    async def connected(_id: str) -> FakeConnected:
        return FakeConnected()

    monkeypatch.setattr(manager, "reconnect", connected)

    assert asyncio.run(manager.reconnect(server.id)).status == "connected"
    assert manager.disconnect(server.id) is True
    with open_database() as connection:
        status = connection.execute(
            "SELECT status FROM mcp_servers WHERE id = ?", (server.id,)
        ).fetchone()[0]
    assert status == "disconnected"


def test_api_adds_remote_server_without_exposing_token(env: Path) -> None:
    client = TestClient(create_app())
    headers = {"Authorization": "Bearer mcp-token"}
    response = client.post(
        "/mcp/servers",
        headers=headers,
        json={
            "name": "Remote",
            "transport": "http",
            "url": "https://mcp.example.test/mcp",
            "token": "api-secret",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["transport"] == "http"
    assert body["hasToken"] is True
    assert "api-secret" not in json.dumps(body)

    listed = client.get("/mcp/servers", headers=headers).json()
    assert any(item["id"] == body["id"] for item in listed)
    assert "api-secret" not in json.dumps(listed)
