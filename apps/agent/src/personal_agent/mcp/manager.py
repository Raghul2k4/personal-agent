"""MCP server configuration, discovery, status, and tool execution.

Connections are opened per operation (stdio subprocess), so there is no always-on
network presence. Discovered tools are registered into the single tool registry
with a prefixed name to avoid collisions with built-in tools.
"""

from __future__ import annotations

import json
import re
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from personal_agent.storage.database import open_database
from personal_agent.tools.base import Tool, ToolDefinition, ToolResult


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_") or "server"


@dataclass(frozen=True)
class MCPServer:
    id: str
    name: str
    command: str
    args: list[str]
    cwd: str | None
    status: str
    last_error: str | None
    created_at: str
    transport: str = "stdio"
    url: str | None = None
    auth_key_id: str | None = None
    last_connected_at: str | None = None
    tool_count: int = 0
    auth_mode: str = "bearer"


TOOL_PERMISSIONS = ("read", "write", "execute", "delete", "admin")
PERMISSION_CLASSES: dict[str, tuple[str, str]] = {
    "read": ("read", "low"),
    "write": ("write", "sensitive"),
    "execute": ("execute", "sensitive"),
    "delete": ("delete", "destructive"),
    "admin": ("admin", "admin"),
}

_DELETE_WORDS = ("delete", "remove", "destroy", "purge", "drop", "truncate")
_ADMIN_WORDS = ("admin", "grant", "revoke", "permission", "policy", "user")
_WRITE_WORDS = ("write", "update", "edit", "save", "upload", "create", "send", "post", "put")
_READ_WORDS = ("read", "get", "list", "search", "fetch", "query", "describe", "find")


def infer_permission(name: str, description: str = "") -> str:
    """Best-effort default; the user can override it in the MCP panel."""
    text = f"{name} {description}".lower()
    if any(word in text for word in _DELETE_WORDS):
        return "delete"
    if any(word in text for word in _ADMIN_WORDS):
        return "admin"
    if any(word in text for word in _WRITE_WORDS):
        return "write"
    if any(word in text for word in _READ_WORDS):
        return "read"
    return "execute"


@dataclass(frozen=True)
class MCPToolRecord:
    id: str
    server_id: str
    name: str
    external_name: str
    description: str
    schema: dict[str, object]
    enabled: bool
    permission: str = "execute"


def _server(row: object) -> MCPServer:
    fields = row.keys()  # type: ignore[attr-defined]
    return MCPServer(
        row["id"],  # type: ignore[index]
        row["name"],  # type: ignore[index]
        row["command"],  # type: ignore[index]
        json.loads(row["args_json"]),  # type: ignore[index]
        row["cwd"],  # type: ignore[index]
        row["status"],  # type: ignore[index]
        row["last_error"],  # type: ignore[index]
        row["created_at"],  # type: ignore[index]
        str(row["transport"]) if "transport" in fields else "stdio",  # type: ignore[index]
        row["url"] if "url" in fields else None,  # type: ignore[index]
        row["auth_key_id"] if "auth_key_id" in fields else None,  # type: ignore[index]
        row["last_connected_at"] if "last_connected_at" in fields else None,  # type: ignore[index]
        int(row["tool_count"]) if "tool_count" in fields else 0,  # type: ignore[index]
        str(row["auth_mode"]) if "auth_mode" in fields else "bearer",  # type: ignore[index]
    )


def _tool(row: object) -> MCPToolRecord:
    fields = row.keys()  # type: ignore[attr-defined]
    permission = str(row["permission"]) if "permission" in fields else "execute"
    if permission not in PERMISSION_CLASSES:
        permission = "execute"
    return MCPToolRecord(
        row["id"],  # type: ignore[index]
        row["server_id"],  # type: ignore[index]
        row["name"],  # type: ignore[index]
        row["external_name"],  # type: ignore[index]
        row["description"] or "",  # type: ignore[index]
        json.loads(row["schema_json"]),  # type: ignore[index]
        bool(row["enabled"]),  # type: ignore[index]
        permission,
    )


class MCPToolAdapter(Tool):
    """Adapts a discovered MCP tool into the local tool contract."""

    def __init__(self, record: MCPToolRecord, manager: MCPManager) -> None:
        self.record = record
        self.manager = manager
        action_class, risk = PERMISSION_CLASSES.get(
            record.permission, PERMISSION_CLASSES["execute"]
        )
        self.definition = ToolDefinition(
            name=record.name,
            description=record.description or f"MCP tool {record.external_name}",
            parameters=record.schema,
            action_class=action_class,
        )
        self._risk = risk

    def scope_allowed(self, args: dict[str, object]) -> bool:
        return self.record.enabled

    def risk_for(self, args: dict[str, object]) -> str:
        return self._risk

    async def execute(
        self,
        args: dict[str, object],
        on_output: object | None = None,
        should_cancel: object | None = None,
    ) -> ToolResult:
        try:
            text = await self.manager.call_tool(self.record.id, args)
        except Exception as exc:
            return ToolResult(False, f"MCP tool failed: {exc}")
        return ToolResult(True, text)


class MCPManager:
    def add_server(
        self,
        name: str,
        command: str,
        args: list[str] | None = None,
        cwd: str | None = None,
        *,
        transport: str = "stdio",
        url: str | None = None,
        token: str | None = None,
        auth_mode: str = "bearer",
    ) -> MCPServer:
        if not name.strip():
            raise ValueError("name is required")
        if transport not in {"stdio", "http", "sse"}:
            raise ValueError("transport must be stdio, http or sse")
        if auth_mode not in {"bearer", "oauth"}:
            raise ValueError("auth_mode must be bearer or oauth")
        if transport != "stdio" and not url:
            raise ValueError("url is required for remote transports")
        command = command.strip() or ("mcp-remote" if transport != "stdio" else "")
        if not command:
            raise ValueError("command is required for stdio servers")
        auth_key_id = f"mcp:{uuid.uuid4().hex}" if token else None
        if token:
            from personal_agent.credentials import store_secret

            store_secret(auth_key_id, token)  # type: ignore[arg-type]
        server = MCPServer(
            uuid.uuid4().hex, name.strip(), command, list(args or []), cwd,
            "disconnected", None, _now(), transport, url, auth_key_id, None, 0,
            auth_mode,
        )
        with open_database() as connection:
            connection.execute(
                "INSERT INTO mcp_servers(id, name, command, args_json, cwd, status, "
                "last_error, created_at, transport, url, auth_key_id, "
                "last_connected_at, tool_count, auth_mode) VALUES "
                "(?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, NULL, 0, ?)",
                (
                    server.id, server.name, server.command, json.dumps(server.args),
                    server.cwd, server.status, server.created_at, server.transport,
                    server.url, server.auth_key_id, server.auth_mode,
                ),
            )
            connection.commit()
        return server

    def remove_server(self, server_id: str) -> bool:
        server = self.get_server(server_id)
        with open_database() as connection:
            cursor = connection.execute(
                "DELETE FROM mcp_servers WHERE id = ?", (server_id,)
            )
            connection.commit()
        if cursor.rowcount > 0 and server is not None:
            from personal_agent.credentials import delete_secret
            from personal_agent.mcp.oauth import cancel_oauth, client_key, token_key

            cancel_oauth(server.id)
            delete_secret(token_key(server.id))
            delete_secret(client_key(server.id))
            if server.auth_key_id:
                delete_secret(server.auth_key_id)
        return cursor.rowcount > 0

    def list_servers(self) -> list[MCPServer]:
        with open_database() as connection:
            rows = connection.execute(
                "SELECT * FROM mcp_servers ORDER BY created_at DESC"
            ).fetchall()
        return [_server(row) for row in rows]

    def get_server(self, server_id: str) -> MCPServer | None:
        with open_database() as connection:
            row = connection.execute(
                "SELECT * FROM mcp_servers WHERE id = ?", (server_id,)
            ).fetchone()
        return _server(row) if row else None

    def list_tools(self, server_id: str | None = None) -> list[MCPToolRecord]:
        with open_database() as connection:
            if server_id:
                rows = connection.execute(
                    "SELECT * FROM mcp_tools WHERE server_id = ? ORDER BY name",
                    (server_id,),
                ).fetchall()
            else:
                rows = connection.execute("SELECT * FROM mcp_tools ORDER BY name").fetchall()
        return [_tool(row) for row in rows]

    def set_tool_enabled(self, tool_id: str, enabled: bool) -> bool:
        with open_database() as connection:
            cursor = connection.execute(
                "UPDATE mcp_tools SET enabled = ? WHERE id = ?",
                (int(enabled), tool_id),
            )
            connection.commit()
        self.register_tools()
        return cursor.rowcount > 0

    def set_tool_permission(self, tool_id: str, permission: str) -> bool:
        if permission not in PERMISSION_CLASSES:
            raise ValueError(f"permission must be one of {', '.join(TOOL_PERMISSIONS)}")
        with open_database() as connection:
            cursor = connection.execute(
                "UPDATE mcp_tools SET permission = ? WHERE id = ?",
                (permission, tool_id),
            )
            connection.commit()
        self.register_tools()
        return cursor.rowcount > 0

    def set_auth_mode(self, server_id: str, mode: str) -> bool:
        if mode not in {"bearer", "oauth"}:
            raise ValueError("auth_mode must be bearer or oauth")
        with open_database() as connection:
            cursor = connection.execute(
                "UPDATE mcp_servers SET auth_mode = ? WHERE id = ?", (mode, server_id)
            )
            connection.commit()
        return cursor.rowcount > 0

    def start_oauth(self, server_id: str) -> dict[str, object]:
        from personal_agent.mcp.oauth import start_oauth

        server = self.get_server(server_id)
        if server is None or not server.url:
            raise ValueError("unknown server or missing URL")
        self.set_auth_mode(server_id, "oauth")
        return start_oauth(server_id, server.url)

    def finish_oauth(self, server_id: str, timeout: int = 180) -> dict[str, object]:
        from personal_agent.mcp.oauth import finish_oauth

        result = finish_oauth(server_id, timeout)
        self.set_auth_mode(server_id, "oauth")
        self._set_status(server_id, "disconnected", None)
        return result

    def cancel_oauth(self, server_id: str) -> bool:
        from personal_agent.mcp.oauth import cancel_oauth

        return cancel_oauth(server_id)

    @asynccontextmanager
    async def _session(self, server: MCPServer):
        if server.transport == "stdio":
            params = StdioServerParameters(
                command=server.command, args=server.args, cwd=server.cwd
            )
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    yield session
            return

        # Remote transports read the bearer token from the OS credential store
        # at connection time. The token is never copied into SQLite or logs.
        headers: dict[str, str] = {}
        if server.auth_mode == "oauth":
            from personal_agent.mcp.oauth import refresh_if_needed

            access = refresh_if_needed(server.id)
            if access:
                headers["Authorization"] = f"Bearer {access}"
        elif server.auth_key_id:
            from personal_agent.credentials import get_secret

            token = get_secret(server.auth_key_id)
            if token:
                headers["Authorization"] = f"Bearer {token}"
        url = server.url or ""
        if server.transport == "http":
            import httpx
            from mcp.client.streamable_http import streamable_http_client

            async with httpx.AsyncClient(headers=headers, timeout=30) as client:
                async with streamable_http_client(url, http_client=client) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        yield session
            return

        from mcp.client.sse import sse_client

        async with sse_client(url, headers=headers) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session

    def _set_status(self, server_id: str, status: str, error: str | None) -> None:
        with open_database() as connection:
            connection.execute(
                "UPDATE mcp_servers SET status = ?, last_error = ? WHERE id = ?",
                (status, error, server_id),
            )
            connection.commit()

    async def test_server(self, server_id: str) -> MCPServer:
        server = self.get_server(server_id)
        if server is None:
            raise ValueError("unknown MCP server")
        try:
            async with self._session(server) as session:
                listed = await session.list_tools()
            self._upsert_tools(server, listed.tools)
            self._set_status(server_id, "connected", None)
            with open_database() as connection:
                connection.execute(
                    "UPDATE mcp_servers SET last_connected_at = ?, tool_count = ? WHERE id = ?",
                    (_now(), len(list(getattr(listed, "tools", []))), server_id),
                )
                connection.commit()
        except Exception as exc:
            self._set_status(server_id, "error", str(exc)[:500])
        self.register_tools()
        updated = self.get_server(server_id)
        assert updated is not None
        return updated

    async def check_server(self, server_id: str) -> MCPServer:
        """Actively check reachability, without a full discovery where possible."""
        server = self.get_server(server_id)
        if server is None:
            raise ValueError("unknown MCP server")
        if server.transport == "stdio":
            return await self.test_server(server_id)
        headers: dict[str, str] = {}
        if server.auth_mode == "oauth":
            from personal_agent.mcp.oauth import refresh_if_needed

            access = refresh_if_needed(server.id)
            if access:
                headers["Authorization"] = f"Bearer {access}"
        elif server.auth_key_id:
            from personal_agent.credentials import get_secret

            token = get_secret(server.auth_key_id)
            if token:
                headers["Authorization"] = f"Bearer {token}"
        try:
            import httpx

            async with httpx.AsyncClient(headers=headers, timeout=5) as client:
                response = await client.get(server.url or "")
            if response.status_code >= 500:
                raise RuntimeError(f"server returned {response.status_code}")
            self._set_status(server_id, "connected", None)
            with open_database() as connection:
                connection.execute(
                    "UPDATE mcp_servers SET last_connected_at = ? WHERE id = ?",
                    (_now(), server_id),
                )
                connection.commit()
        except Exception as exc:
            self._set_status(server_id, "error", str(exc)[:500])
        updated = self.get_server(server_id)
        assert updated is not None
        return updated

    def disconnect(self, server_id: str) -> bool:
        """Mark a server as intentionally disconnected.

        Connections are opened per operation, so this records intent rather than
        tearing down a long-lived socket.
        """
        server = self.get_server(server_id)
        if server is None:
            return False
        self._set_status(server_id, "disconnected", None)
        return True

    async def reconnect(self, server_id: str) -> MCPServer:
        """Re-run discovery and update connection metadata."""
        return await self.test_server(server_id)

    def _upsert_tools(self, server: MCPServer, tools: object) -> None:
        prefix = _slug(server.name)
        with open_database() as connection:
            for tool in tools:  # type: ignore[union-attr]
                external = str(tool.name)
                name = f"mcp_{prefix}_{_slug(external)}"
                schema = dict(getattr(tool, "inputSchema", None) or {"type": "object"})
                connection.execute(
                    "INSERT INTO mcp_tools(id, server_id, name, external_name, description, "
                    "schema_json, enabled, permission) VALUES (?, ?, ?, ?, ?, ?, 1, ?) "
                    "ON CONFLICT(server_id, name) DO UPDATE SET "
                    "external_name = excluded.external_name, "
                    "description = excluded.description, schema_json = excluded.schema_json",
                    (uuid.uuid4().hex, server.id, name, external,
                     getattr(tool, "description", "") or "", json.dumps(schema),
                     infer_permission(external, getattr(tool, "description", "") or "")),
                )
            connection.commit()

    async def call_tool(self, tool_id: str, arguments: dict[str, object]) -> str:
        tools = {item.id: item for item in self.list_tools()}
        record = tools.get(tool_id)
        if record is None:
            raise ValueError("unknown MCP tool")
        if not record.enabled:
            raise ValueError("MCP tool is disabled")
        server = self.get_server(record.server_id)
        if server is None:
            raise ValueError("MCP server no longer exists")
        async with self._session(server) as session:
            result = await session.call_tool(record.external_name, arguments)
        if getattr(result, "isError", False):
            raise RuntimeError("MCP tool returned an error")
        parts = [
            getattr(item, "text", str(item))
            for item in getattr(result, "content", [])
        ]
        return "\n".join(parts)

    def register_tools(self) -> None:
        """Register all enabled discovered tools into the shared registry."""
        from personal_agent.runtime import registry

        for name in [name for name in registry.names() if name.startswith("mcp_")]:
            registry.unregister(name)
        for record in self.list_tools():
            if record.enabled:
                registry.register(MCPToolAdapter(record, self))


manager = MCPManager()
