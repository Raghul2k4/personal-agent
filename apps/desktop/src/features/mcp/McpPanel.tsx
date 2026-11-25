import { useEffect, useState } from "react";
import type { MCPServerSummary, MCPToolSummary } from "@personal-agent/contracts";

import { Button } from "@/components/ui/button";
import {
  addMcpServer,
  listMcpServers,
  listMcpTools,
  removeMcpServer,
  setMcpTool,
  testMcpServer,
} from "@/lib/bridge";

export function McpPanel() {
  const [servers, setServers] = useState<MCPServerSummary[]>([]);
  const [tools, setTools] = useState<MCPToolSummary[]>([]);
  const [name, setName] = useState("");
  const [command, setCommand] = useState("");
  const [args, setArgs] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function refresh() {
    try {
      setServers(await listMcpServers());
      setTools(await listMcpTools());
    } catch (cause) {
      setError(String(cause));
    }
  }

  useEffect(() => {
    void refresh();
  }, []);

  async function add() {
    try {
      await addMcpServer(
        name.trim(),
        command.trim(),
        args.split(/\s+/).filter(Boolean),
      );
      setName("");
      setCommand("");
      setArgs("");
      await refresh();
    } catch (cause) {
      setError(String(cause));
    }
  }

  async function test(id: string) {
    try {
      await testMcpServer(id);
      await refresh();
    } catch (cause) {
      setError(String(cause));
    }
  }

  async function remove(id: string) {
    try {
      await removeMcpServer(id);
      await refresh();
    } catch (cause) {
      setError(String(cause));
    }
  }

  async function toggle(tool: MCPToolSummary, enabled: boolean) {
    try {
      await setMcpTool(tool.id, enabled);
      await refresh();
    } catch (cause) {
      setError(String(cause));
    }
  }

  return (
    <div className="min-h-0 flex-1 overflow-y-auto p-3" data-testid="mcp-panel">
      <div className="space-y-1">
        <input
          aria-label="Server name"
          value={name}
          onChange={(event) => setName(event.target.value)}
          placeholder="Server name"
          className="w-full rounded border border-white/15 bg-white/5 px-2 py-1 text-xs outline-none"
        />
        <input
          aria-label="Command"
          value={command}
          onChange={(event) => setCommand(event.target.value)}
          placeholder="python"
          className="w-full rounded border border-white/15 bg-white/5 px-2 py-1 text-xs outline-none"
        />
        <input
          aria-label="Arguments"
          value={args}
          onChange={(event) => setArgs(event.target.value)}
          placeholder="-m my_mcp_server"
          className="w-full rounded border border-white/15 bg-white/5 px-2 py-1 text-xs outline-none"
        />
        <Button
          size="sm"
          className="w-full"
          disabled={!name.trim() || !command.trim()}
          onClick={() => void add()}
        >
          Add server
        </Button>
      </div>

      <h3 className="mb-1 mt-4 text-[11px] uppercase tracking-wide text-white/40">
        Servers
      </h3>
      {servers.length === 0 && (
        <p className="text-xs text-white/40">No MCP servers configured.</p>
      )}
      <ul className="space-y-2">
        {servers.map((server) => (
          <li key={server.id} className="rounded-md border border-white/10 p-2 text-xs">
            <div className="flex items-center justify-between">
              <span className="text-white/80">{server.name}</span>
              <span className="text-[10px] text-white/40">{server.status}</span>
            </div>
            <p className="truncate text-[10px] text-white/40">
              {server.command} {server.args.join(" ")}
            </p>
            <div className="mt-1 flex gap-2">
              <button
                type="button"
                onClick={() => void test(server.id)}
                className="text-[10px] text-accent hover:underline"
              >
                Test
              </button>
              <button
                type="button"
                onClick={() => void remove(server.id)}
                className="text-[10px] text-red-300/70 hover:text-red-300"
              >
                Remove
              </button>
            </div>
            {server.lastError && (
              <p className="mt-1 truncate text-[10px] text-red-300" title={server.lastError}>
                {server.lastError}
              </p>
            )}
          </li>
        ))}
      </ul>

      <h3 className="mb-1 mt-4 text-[11px] uppercase tracking-wide text-white/40">Tools</h3>
      {tools.length === 0 && (
        <p className="text-xs text-white/40">Test a server to discover its tools.</p>
      )}
      <ul className="space-y-1">
        {tools.map((tool) => (
          <li key={tool.id} className="flex items-center justify-between text-xs">
            <span className="truncate text-white/70" title={tool.description}>
              {tool.name}
            </span>
            <input
              aria-label={`Enable ${tool.name}`}
              type="checkbox"
              checked={tool.enabled}
              onChange={(event) => void toggle(tool, event.target.checked)}
              className="h-3 w-3 accent-[var(--color-accent)]"
            />
          </li>
        ))}
      </ul>
      {error && (
        <p role="alert" className="mt-3 text-[10px] text-red-300">
          {error}
        </p>
      )}
    </div>
  );
}
