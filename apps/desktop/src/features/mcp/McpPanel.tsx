import { useEffect, useState, type ReactNode } from "react";
import type { MCPServerSummary, MCPToolSummary } from "@personal-agent/contracts";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  addMcpServer,
  listMcpServers,
  listMcpTools,
  removeMcpServer,
  setMcpTool,
  testMcpServer,
} from "@/lib/bridge";

const inputClass =
  "h-9 w-full rounded-lg border border-line bg-black/40 px-3 text-xs text-soft outline-none placeholder:text-muted/50 focus:border-white/40";

function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="block space-y-1">
      <span className="block text-[11px] text-white/60">{label}</span>
      {children}
      {hint && <span className="block text-[11px] text-muted/60">{hint}</span>}
    </label>
  );
}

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
      await addMcpServer(name.trim(), command.trim(), args.split(/\s+/).filter(Boolean));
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
      <details open className="group rounded-xl border border-line/70 bg-white/[0.02] p-3">
        <summary className="cursor-pointer list-none text-xs font-medium text-white [&::-webkit-details-marker]:hidden">
          Add a local MCP server
        </summary>
        <p className="mt-2 text-[11px] leading-relaxed text-muted/70">
          The server runs as a child process on this computer. Test it to discover its tools.
        </p>
        <div className="mt-3 space-y-3">
          <Field label="Server name" hint="A short name you will recognize, e.g. filesystem">
            <input
              aria-label="Server name"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="filesystem"
              className={inputClass}
            />
          </Field>
          <Field label="Command" hint="The executable to launch, e.g. python or npx">
            <input
              aria-label="Command"
              value={command}
              onChange={(event) => setCommand(event.target.value)}
              placeholder="python"
              className={inputClass}
            />
          </Field>
          <Field label="Arguments" hint="Space-separated arguments, e.g. -m my_mcp_server">
            <input
              aria-label="Arguments"
              value={args}
              onChange={(event) => setArgs(event.target.value)}
              placeholder="-m my_mcp_server"
              className={inputClass}
            />
          </Field>
          <Button
            size="sm"
            className="w-full"
            disabled={!name.trim() || !command.trim()}
            onClick={() => void add()}
          >
            Add server
          </Button>
        </div>
      </details>

      <h3 className="mb-2 mt-5 text-[10px] font-semibold tracking-[0.12em] text-muted/60 uppercase">
        Servers
      </h3>
      {servers.length === 0 && (
        <p className="rounded-lg border border-dashed border-line/70 p-3 text-xs leading-relaxed text-muted/60">
          No MCP servers configured. Add one above to give the agent more tools.
        </p>
      )}
      <ul className="space-y-2">
        {servers.map((server) => (
          <li key={server.id} className="rounded-lg border border-line/70 p-3">
            <div className="flex items-center gap-2">
              <span className="min-w-0 flex-1 truncate text-xs text-white/85">{server.name}</span>
              <Badge tone={server.status === "connected" ? "success" : "neutral"} className="text-[10px]">
                {server.status}
              </Badge>
            </div>
            <p className="mt-1 truncate font-mono text-[11px] text-muted/60">
              {server.command} {server.args.join(" ")}
            </p>
            <div className="mt-2 flex gap-2">
              <Button size="xs" variant="outline" onClick={() => void test(server.id)}>
                Test & discover
              </Button>
              <Button size="xs" variant="ghost" onClick={() => void remove(server.id)}>
                Remove
              </Button>
            </div>
            {server.lastError && (
              <p className="mt-2 break-words text-[11px] text-danger" title={server.lastError}>
                {server.lastError}
              </p>
            )}
          </li>
        ))}
      </ul>

      <h3 className="mb-2 mt-5 text-[10px] font-semibold tracking-[0.12em] text-muted/60 uppercase">
        Tools · {tools.length}
      </h3>
      {tools.length === 0 && (
        <p className="rounded-lg border border-dashed border-line/70 p-3 text-xs leading-relaxed text-muted/60">
          Test a server to discover its tools. You can enable or disable each one here.
        </p>
      )}
      <ul className="space-y-1">
        {tools.map((tool) => (
          <li key={tool.id} className="flex items-center gap-2 rounded-md px-2 py-1.5 text-xs hover:bg-white/[0.04]">
            <span className="min-w-0 flex-1 truncate text-white/75" title={tool.description}>
              {tool.name}
            </span>
            <input
              aria-label={`Enable ${tool.name}`}
              type="checkbox"
              checked={tool.enabled}
              onChange={(event) => void toggle(tool, event.target.checked)}
              className="h-3.5 w-3.5 accent-white"
            />
          </li>
        ))}
      </ul>
      {error && (
        <p role="alert" className="mt-3 break-words text-xs text-danger">
          {error}
        </p>
      )}
    </div>
  );
}
