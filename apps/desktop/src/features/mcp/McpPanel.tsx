import { useEffect, useState, type ReactNode } from "react";
import type { MCPServerSummary, MCPToolSummary } from "@personal-agent/contracts";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  addMcpServer,
  cancelMcpOAuth,
  checkMcpServer,
  disconnectMcpServer,
  finishMcpOAuth,
  listMcpServers,
  listMcpTools,
  reconnectMcpServer,
  removeMcpServer,
  setMcpTool,
  startMcpOAuth,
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
  const [transport, setTransport] = useState<"stdio" | "http" | "sse">("stdio");
  const [url, setUrl] = useState("");
  const [token, setToken] = useState("");
  const [oauth, setOauth] = useState<{ serverId: string; url: string } | null>(null);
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
      await addMcpServer(name.trim(), command.trim(), args.split(/\s+/).filter(Boolean), {
        transport,
        url: transport === "stdio" ? undefined : url.trim(),
        token: token.trim() || undefined,
      });
      setName("");
      setCommand("");
      setArgs("");
      setUrl("");
      setToken("");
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

  async function connectOAuth(serverId: string) {
    try {
      const result = await startMcpOAuth(serverId);
      setOauth({ serverId, url: result.authorizationUrl });
      await refresh();
    } catch (cause) {
      setError(String(cause));
    }
  }

  async function finishOAuth() {
    if (!oauth) return;
    try {
      await finishMcpOAuth(oauth.serverId);
      setOauth(null);
      await refresh();
    } catch (cause) {
      setError(String(cause));
    }
  }

  async function cancelOAuthFlow() {
    if (!oauth) return;
    try {
      await cancelMcpOAuth(oauth.serverId);
    } finally {
      setOauth(null);
    }
  }

  async function check(id: string) {
    try {
      await checkMcpServer(id);
      await refresh();
    } catch (cause) {
      setError(String(cause));
    }
  }

  async function reconnect(id: string) {
    try {
      await reconnectMcpServer(id);
      await refresh();
    } catch (cause) {
      setError(String(cause));
    }
  }

  async function disconnect(id: string) {
    try {
      await disconnectMcpServer(id);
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

  async function toggle(tool: MCPToolSummary, changes: {
    enabled?: boolean;
    permission?: MCPToolSummary["permission"];
  }) {
    try {
      await setMcpTool(tool.id, changes);
      await refresh();
    } catch (cause) {
      setError(String(cause));
    }
  }

  return (
    <div className="min-h-0 flex-1 overflow-y-auto p-3" data-testid="mcp-panel">
      {oauth && (
        <div className="mb-3 rounded-lg border border-white/25 bg-white/[0.04] p-3">
          <p className="text-[11px] text-white/80">
            Open this URL, approve access, then press Finish. Tokens stay in your
            OS credential store.
          </p>
          <a
            href={oauth.url}
            target="_blank"
            rel="noreferrer"
            className="mt-2 block break-all text-[10px] text-white underline"
          >
            {oauth.url}
          </a>
          <div className="mt-2 flex gap-2">
            <Button size="xs" onClick={() => void finishOAuth()}>Finish</Button>
            <Button size="xs" variant="ghost" onClick={() => void cancelOAuthFlow()}>
              Cancel
            </Button>
          </div>
        </div>
      )}
      <details open className="group rounded-xl border border-line/70 bg-white/[0.02] p-3">
        <summary className="cursor-pointer list-none text-xs font-medium text-white [&::-webkit-details-marker]:hidden">
          Add a local MCP server
        </summary>
        <p className="mt-2 text-[11px] leading-relaxed text-muted/70">
          The server runs as a child process on this computer. Test it to discover its tools.
        </p>
        <div className="mt-3 space-y-3">
          <Field label="Transport" hint="Local child process, Streamable HTTP, or SSE">
            <select
              aria-label="MCP transport"
              value={transport}
              onChange={(event) =>
                setTransport(event.target.value as "stdio" | "http" | "sse")
              }
              className={inputClass}
            >
              <option value="stdio">stdio (local)</option>
              <option value="http">Streamable HTTP</option>
              <option value="sse">SSE</option>
            </select>
          </Field>
          {transport !== "stdio" && (
            <>
              <Field label="Endpoint URL" hint="The remote MCP endpoint">
                <input
                  aria-label="Endpoint URL"
                  value={url}
                  onChange={(event) => setUrl(event.target.value)}
                  placeholder="https://mcp.example.com/mcp"
                  className={inputClass}
                />
              </Field>
              <Field label="Bearer token (optional)" hint="Stored in the OS credential store, never in SQLite">
                <input
                  aria-label="Bearer token"
                  type="password"
                  value={token}
                  onChange={(event) => setToken(event.target.value)}
                  placeholder="••••••••"
                  className={inputClass}
                />
              </Field>
            </>
          )}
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
            disabled={
              !name.trim() ||
              (transport === "stdio"
                ? !command.trim()
                : !url.trim())
            }
            onClick={() => void add()}
          >
            Add server
          </Button>
        </div>
      </details>

      <h3 className="mb-2 mt-5 text-[10px] font-semibold tracking-[0.12em] text-muted/60 uppercase">
        Servers · {servers.filter((item) => item.status === "connected").length}/{servers.length} reachable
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
              {server.transport === "stdio"
                ? `${server.command} ${server.args.join(" ")}`
                : `${server.transport.toUpperCase()} ${server.url ?? ""}`}
            </p>
            <p className="mt-1 text-[10px] text-muted/50">
              {server.toolCount} tool(s)
              {server.hasToken ? " · token stored in OS keyring" : ""}
              {server.lastConnectedAt ? ` · last connected ${server.lastConnectedAt.slice(0, 10)}` : ""}
            </p>
            <div className="mt-2 flex flex-wrap gap-2">
              <Button size="xs" variant="outline" onClick={() => void test(server.id)}>
                Test & discover
              </Button>
              <Button size="xs" variant="outline" onClick={() => void check(server.id)}>
                Check
              </Button>
              {server.transport !== "stdio" && (
                <Button
                  size="xs"
                  variant="outline"
                  onClick={() => void connectOAuth(server.id)}
                >
                  {server.authMode === "oauth" ? "Re-authorize" : "Connect OAuth"}
                </Button>
              )}
              <Button size="xs" variant="ghost" onClick={() => void reconnect(server.id)}>
                Reconnect
              </Button>
              <Button size="xs" variant="ghost" onClick={() => void disconnect(server.id)}>
                Disconnect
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
            <select
              aria-label={`Permission for ${tool.name}`}
              value={tool.permission}
              onChange={(event) =>
                void toggle(tool, {
                  permission: event.target.value as MCPToolSummary["permission"],
                })
              }
              className="h-6 rounded border border-line bg-black/40 px-1 text-[10px] text-soft outline-none"
            >
              <option value="read">read</option>
              <option value="write">write</option>
              <option value="execute">execute</option>
              <option value="delete">delete</option>
              <option value="admin">admin</option>
            </select>
            <input
              aria-label={`Enable ${tool.name}`}
              type="checkbox"
              checked={tool.enabled}
              onChange={(event) => void toggle(tool, { enabled: event.target.checked })}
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
