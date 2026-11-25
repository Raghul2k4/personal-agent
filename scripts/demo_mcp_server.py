"""Tiny stdio MCP server used by scripts/verify-mcp.ps1."""

from mcp.server.mcpserver import MCPServer

server = MCPServer("demo")


@server.tool()
def echo(text: str) -> str:
    """Echo the provided text back to the caller."""
    return f"echo:{text}"


if __name__ == "__main__":
    server.run()
