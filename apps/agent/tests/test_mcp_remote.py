"""Phase 5: remote MCP transports and credential-safe connection state."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from personal_agent.api.app import create_app
from personal_agent.mcp import manager as manager_module
from personal_agent.mcp.manager import (
    MCPToolAdapter,
    MCPToolRecord,
    infer_permission,
)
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
    assert "auth_mode" in columns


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


def test_permission_inference_from_tool_metadata() -> None:
    assert infer_permission("delete_file") == "delete"
    assert infer_permission("get_weather", "Read current weather") == "read"
    assert infer_permission("send_email") == "write"
    assert infer_permission("grant_user_access") == "admin"
    assert infer_permission("run_custom_action") == "execute"


def test_tool_adapter_uses_permission_classification() -> None:
    manager = manager_module.MCPManager()
    record = MCPToolRecord(
        "t1", "s1", "mcp_demo_delete", "delete_file", "", {"type": "object"},
        True, "delete",
    )
    adapter = MCPToolAdapter(record, manager)
    assert adapter.definition.action_class == "delete"
    assert adapter.risk_for({}) == "destructive"
    assert adapter.scope_allowed({}) is True

    disabled = MCPToolAdapter(
        MCPToolRecord("t2", "s1", "mcp_demo_read", "get", "", {}, False, "read"),
        manager,
    )
    assert disabled.risk_for({}) == "low"
    assert disabled.scope_allowed({}) is False


def test_api_can_change_tool_permission(env: Path) -> None:
    import types

    manager = manager_module.MCPManager()
    server = manager.add_server("Demo", "python")
    manager._upsert_tools(
        server,
        [
            types.SimpleNamespace(
                name="get_file",
                description="Read a file",
                inputSchema={"type": "object"},
            )
        ],
    )
    tool = manager.list_tools()[0]
    assert tool.permission == "read"

    client = TestClient(create_app())
    headers = {"Authorization": "Bearer mcp-token"}
    response = client.patch(
        f"/mcp/tools/{tool.id}", headers=headers, json={"permission": "delete"}
    )
    assert response.status_code == 200
    listed = client.get("/mcp/tools", headers=headers).json()
    assert listed[0]["permission"] == "delete"

    invalid = client.patch(
        f"/mcp/tools/{tool.id}", headers=headers, json={"permission": "nope"}
    )
    assert invalid.status_code == 400


def test_remote_health_check_updates_status(
    env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    manager = manager_module.MCPManager()
    server = manager.add_server(
        "Health", "", transport="http", url="https://mcp.example.test/mcp"
    )

    class FakeResponse:
        status_code = 200

    class FakeClient:
        async def __aenter__(self) -> FakeClient:
            return self

        async def __aexit__(self, *args: object) -> bool:
            return False

        async def get(self, url: str) -> FakeResponse:
            return FakeResponse()

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: FakeClient())
    updated = asyncio.run(manager.check_server(server.id))
    assert updated.status == "connected"
    assert updated.last_connected_at is not None


def test_oauth_tokens_live_in_keyring_only(
    env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from personal_agent.mcp import oauth

    oauth.store_secret(oauth.token_key("srv"), json.dumps({
        "access_token": "access-123",
        "refresh_token": "refresh-123",
        "expires_at": 9_999_999_999.0,
    }))
    assert oauth.access_token("srv") == "access-123"
    assert oauth.refresh_if_needed("srv") == "access-123"
    with open_database() as connection:
        rows = connection.execute("SELECT * FROM mcp_servers").fetchall()
    assert "access-123" not in json.dumps(rows)


def test_auth_mode_can_be_set(env: Path) -> None:
    manager = manager_module.MCPManager()
    server = manager.add_server(
        "OAuth", "", transport="http", url="https://mcp.example.test/mcp"
    )
    assert server.auth_mode == "bearer"
    assert manager.set_auth_mode(server.id, "oauth") is True
    updated = manager.get_server(server.id)
    assert updated is not None and updated.auth_mode == "oauth"
    with pytest.raises(ValueError, match="auth_mode"):
        manager.set_auth_mode(server.id, "magic")


def test_api_exposes_oauth_start_and_finish(
    env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = manager_module.MCPManager()
    server = manager.add_server(
        "OAuth API", "", transport="http", url="https://mcp.example.test/mcp"
    )
    monkeypatch.setattr(
        manager_module.manager,
        "start_oauth",
        lambda _id: {
            "authorizationUrl": "https://auth.example.test/authorize?state=x",
            "state": "x",
            "redirectUri": "http://127.0.0.1:1234/callback",
        },
    )
    monkeypatch.setattr(
        manager_module.manager,
        "finish_oauth",
        lambda _id, timeout: {"expiresIn": 3600, "scope": "read", "hasRefreshToken": True},
    )

    client = TestClient(create_app())
    headers = {"Authorization": "Bearer mcp-token"}
    started = client.post(f"/mcp/servers/{server.id}/oauth/start", headers=headers)
    assert started.status_code == 200
    assert started.json()["state"] == "x"

    finished = client.post(f"/mcp/servers/{server.id}/oauth/finish", headers=headers)
    assert finished.status_code == 200
    assert finished.json()["hasRefreshToken"] is True

