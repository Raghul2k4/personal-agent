"""Slice 10 tests: MCP discovery, tool gating, routing, and endpoints."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from personal_agent.api.app import create_app
from personal_agent.mcp.manager import MCPManager
from personal_agent.mcp.router import select_tools
from personal_agent.runtime import registry
from personal_agent.storage.database import initialize


class FakeSession:
    async def initialize(self) -> None:
        return None

    async def list_tools(self) -> object:
        return SimpleNamespace(
            tools=[
                SimpleNamespace(
                    name="echo",
                    description="Echo the provided text back.",
                    inputSchema={
                        "type": "object",
                        "properties": {"text": {"type": "string"}},
                    },
                )
            ]
        )

    async def call_tool(self, name: str, arguments: dict[str, object]) -> object:
        return SimpleNamespace(
            isError=False,
            content=[SimpleNamespace(text=f"echo:{arguments.get('text', '')}")],
        )


@pytest.fixture()
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> MCPManager:
    path = tmp_path / "agent.db"
    monkeypatch.setenv("AGENT_DB_PATH", str(path))
    monkeypatch.setenv("PERSONAL_AGENT_SESSION_TOKEN", "mcp-token")
    monkeypatch.setenv("AGENT_PROVIDER", "mock")
    initialize(path)

    @asynccontextmanager
    async def fake_session(self: MCPManager, server: object):
        yield FakeSession()

    monkeypatch.setattr(MCPManager, "_session", fake_session)
    return MCPManager()


def test_discovery_registers_prefixed_tool(db: MCPManager) -> None:
    server = db.add_server("Demo", "python", ["-m", "demo"])
    updated = asyncio.run(db.test_server(server.id))

    assert updated.status == "connected"
    tools = db.list_tools()
    assert len(tools) == 1
    assert tools[0].name == "mcp_demo_echo"
    assert tools[0].external_name == "echo"
    assert "mcp_demo_echo" in registry.names()


def test_tool_can_be_disabled_and_still_reachable_directly(db: MCPManager) -> None:
    server = db.add_server("Demo", "python")
    asyncio.run(db.test_server(server.id))
    tool = db.list_tools()[0]

    assert asyncio.run(db.call_tool(tool.id, {"text": "hi"})) == "echo:hi"

    db.set_tool_enabled(tool.id, False)
    assert tool.name not in registry.names()
    with pytest.raises(ValueError, match="disabled"):
        asyncio.run(db.call_tool(tool.id, {"text": "hi"}))


def test_router_exposes_all_when_within_limit_and_ranks_on_overflow() -> None:
    definitions = [
        {"type": "function", "function": {"name": "search_files", "description": "Find files"}},
        {"type": "function", "function": {"name": "run_terminal", "description": "Run PowerShell"}},
        {"type": "function", "function": {"name": "mcp_demo_echo", "description": "Echo text"}},
    ]
    # Small catalogs are exposed in full so phrasing never hides tools.
    assert select_tools("hello", definitions) == definitions

    # When the catalog exceeds max_tools, relevance ranking trims it.
    chosen = select_tools("search for notes", definitions, max_tools=1)
    assert [item["function"]["name"] for item in chosen] == ["search_files"]

    fallback = select_tools("hello", definitions, max_tools=2)
    assert len(fallback) == 2
    assert fallback[0] is definitions[0]


def test_capability_question_exposes_every_tool() -> None:
    defs = [
        {
            "type": "function",
            "function": {"name": "system_status", "description": "Device status"},
        },
        {
            "type": "function",
            "function": {"name": "google_calendar_events", "description": "Google Calendar"},
        },
        {
            "type": "function",
            "function": {"name": "google_gmail_search", "description": "Gmail"},
        },
    ]
    chosen = select_tools("what tools do you have access to?", defs)
    assert [d["function"]["name"] for d in chosen] == [
        "system_status",
        "google_calendar_events",
        "google_gmail_search",
    ]


def test_schedule_wording_selects_calendar_tools() -> None:
    defs = [
        {
            "type": "function",
            "function": {"name": "system_status", "description": "Device status"},
        },
        {
            "type": "function",
            "function": {
                "name": "google_calendar_events",
                "description": "List Google Calendar events",
            },
        },
    ]
    chosen = select_tools("check my schedule tomorrow", defs, max_tools=1)
    assert [d["function"]["name"] for d in chosen] == ["google_calendar_events"]


def test_mcp_endpoints(db: MCPManager) -> None:
    client = TestClient(create_app())
    headers = {"Authorization": "Bearer mcp-token"}

    created = client.post(
        "/mcp/servers",
        headers=headers,
        json={"name": "Demo", "command": "python", "args": ["-m", "demo"]},
    )
    assert created.status_code == 200
    server_id = created.json()["id"]

    tested = client.post(f"/mcp/servers/{server_id}/test", headers=headers)
    assert tested.json()["status"] == "connected"

    tools = client.get("/mcp/tools", headers=headers).json()
    assert len(tools) == 1
    assert client.patch(
        f"/mcp/tools/{tools[0]['id']}", headers=headers, json={"enabled": False}
    ).status_code == 200

    assert client.delete(f"/mcp/servers/{server_id}", headers=headers).status_code == 200
    assert client.get("/mcp/servers", headers=headers).json() == []
