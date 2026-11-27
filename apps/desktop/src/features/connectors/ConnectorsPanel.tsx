import { useEffect, useState, type FormEvent } from "react";
import { openUrl } from "@tauri-apps/plugin-opener";
import { Check, ExternalLink, Link2, Loader2, PlugZap, ShieldCheck } from "lucide-react";
import type { GoogleConnectorStatus } from "@personal-agent/contracts";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  beginGoogleConnect,
  disconnectGoogle,
  finishGoogleConnect,
  getGoogleStatus,
  setGoogleClientId,
  setGoogleClientSecret,
} from "@/lib/bridge";

const GOOGLE_SCOPES = [
  "Calendar read + events",
  "Gmail read",
  "Drive read",
  "Account email",
];

export function ConnectorsPanel() {
  const [status, setStatus] = useState<GoogleConnectorStatus | null>(null);
  const [clientId, setClientId] = useState("");
  const [clientSecret, setClientSecret] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showAdvanced, setShowAdvanced] = useState(false);

  useEffect(() => {
    getGoogleStatus()
      .then(setStatus)
      .catch((cause: unknown) => setError(String(cause)));
  }, []);

  async function saveClientId(event: FormEvent) {
    event.preventDefault();
    if (!clientId.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      setStatus(await setGoogleClientId(clientId.trim()));
      setClientId("");
      setShowAdvanced(false);
    } catch (cause) {
      setError(String(cause));
    } finally {
      setBusy(false);
    }
  }

  async function saveClientSecret(event: FormEvent) {
    event.preventDefault();
    if (!clientSecret.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      setStatus(await setGoogleClientSecret(clientSecret.trim()));
      setClientSecret("");
    } catch (cause) {
      setError(String(cause));
    } finally {
      setBusy(false);
    }
  }

  async function connect() {
    if (!status?.clientIdConfigured || !status?.clientSecretConfigured) {
      setShowAdvanced(true);
      setError(
        "One-time administrator setup is required before users can connect. Add the Google Desktop OAuth client ID and secret below.",
      );
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const flow = await beginGoogleConnect();
      if ("__TAURI_INTERNALS__" in window) {
        await openUrl(flow.authUrl);
      } else {
        window.open(flow.authUrl, "_blank", "noopener,noreferrer");
      }
      setStatus(await finishGoogleConnect(flow.state));
    } catch (cause) {
      setError(String(cause));
      try {
        setStatus(await getGoogleStatus());
      } catch {
        // Keep the previous status if the refresh also fails.
      }
    } finally {
      setBusy(false);
    }
  }

  async function disconnect() {
    setBusy(true);
    setError(null);
    try {
      setStatus(await disconnectGoogle());
    } catch (cause) {
      setError(String(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="flex min-h-0 flex-1 flex-col" aria-label="Connectors">
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-3">
        <div className="rounded-xl border border-line/60 bg-white/[0.02] p-3">
          <p className="text-[11px] leading-relaxed text-white/55">
            Connect an account once, then your agent can use its tools. Tokens stay
            in Windows Credential Manager; the agent only gets scoped access.
          </p>
        </div>

        <article className="rounded-xl border border-line/70 bg-black p-3">
          <div className="flex items-start gap-3">
            <div className="grid h-9 w-9 shrink-0 place-items-center rounded-lg border border-white/15 text-sm font-semibold text-white">
              G
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                <h3 className="text-xs font-medium text-white">Google</h3>
                {status?.connected ? (
                  <Badge tone="success">
                    <Check size={9} /> Connected
                  </Badge>
                ) : (
                  <Badge tone="neutral">Not connected</Badge>
                )}
              </div>
              <p className="mt-0.5 text-[10px] leading-relaxed text-white/45">
                Calendar, Gmail and Drive — read-only plus calendar events.
              </p>
            </div>
            <Link2 size={14} className="shrink-0 text-white/30" />
          </div>

          {status?.connected && (
            <div className="mt-3 space-y-1.5 rounded-lg border border-line/60 bg-white/[0.02] p-2.5 text-[10px]">
              <div className="flex justify-between gap-2">
                <span className="text-white/40">Account</span>
                <span className="truncate text-white/80">
                  {status.email || "Google account"}
                </span>
              </div>
              <div className="flex justify-between gap-2">
                <span className="text-white/40">Access</span>
                <span className="text-white/80">{GOOGLE_SCOPES.length} scopes</span>
              </div>
            </div>
          )}

          {status?.connected &&
            !status.scopes.some((scope) => scope.includes("gmail.compose")) && (
              <p className="mt-2 text-[10px] text-white/50">
                Reconnect Google once to enable Gmail drafts and Docs creation.
              </p>
            )}
          <div className="mt-3 flex gap-2">
            {status?.connected ? (
              <Button
                size="sm"
                variant="outline"
                className="flex-1"
                onClick={() => void disconnect()}
                disabled={busy}
              >
                Disconnect Google
              </Button>
            ) : (
              <Button size="sm" className="flex-1" onClick={() => void connect()} disabled={busy}>
                {busy ? (
                  <Loader2 size={13} className="animate-spin" />
                ) : (
                  <PlugZap size={13} />
                )}
                {busy ? "Waiting for Google…" : "Connect"}
              </Button>
            )}
          </div>

          {busy && !status?.connected && (
            <p className="mt-2 text-[10px] text-white/45">
              Approve access in the Google window that opened. This panel finishes
              automatically.
            </p>
          )}

          <div className="mt-3 space-y-1">
            <p className="text-[10px] font-medium tracking-wide text-white/40 uppercase">
              Agent tools unlocked
            </p>
            {GOOGLE_SCOPES.map((scope) => (
              <div key={scope} className="flex items-center gap-2 text-[10px] text-white/60">
                <ShieldCheck size={10} className="text-white/35" />
                {scope}
              </div>
            ))}
          </div>

          <details
            className="mt-3 border-t border-line/60 pt-2"
            open={showAdvanced}
            onToggle={(event) => setShowAdvanced(event.currentTarget.open)}
          >
            <summary className="cursor-pointer text-[10px] text-white/35 hover:text-white/60">
              Administrator setup
            </summary>
            <form onSubmit={saveClientId} className="mt-2 space-y-2">
              <p className="text-[10px] leading-relaxed text-white/40">
                Register one Google Desktop app OAuth client for your organization,
                then paste its client ID here once. Your users only ever see the
                Connect button.
              </p>
              <label htmlFor="google-client-id" className="block text-[10px] text-white/50">
                OAuth Client ID
              </label>
              <input
                id="google-client-id"
                type="text"
                autoComplete="off"
                spellCheck={false}
                value={clientId}
                onChange={(event) => setClientId(event.target.value)}
                placeholder="xxxxxxxx.apps.googleusercontent.com"
                className="h-8 w-full rounded-md border border-line bg-black px-2.5 text-[11px] outline-none placeholder:text-white/25 focus:border-white/40"
              />
              <div className="flex items-center gap-2">
                <Button
                  type="submit"
                  size="xs"
                  variant="outline"
                  disabled={busy || !clientId.trim()}
                >
                  Save
                </Button>
                <a
                  href="https://console.cloud.google.com/apis/credentials"
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-[10px] text-white/35 hover:text-white"
                >
                  Google Cloud Console <ExternalLink size={10} />
                </a>
              </div>
            </form>
            {status?.clientIdConfigured && !status?.clientSecretConfigured && (
              <form onSubmit={saveClientSecret} className="mt-3 space-y-2 border-t border-line/60 pt-3">
                <label htmlFor="google-client-secret" className="block text-[10px] text-white/50">
                  OAuth Client Secret
                </label>
                <input
                  id="google-client-secret"
                  type="password"
                  autoComplete="off"
                  spellCheck={false}
                  value={clientSecret}
                  onChange={(event) => setClientSecret(event.target.value)}
                  placeholder="GOCSPX-…"
                  className="h-8 w-full rounded-md border border-line bg-black px-2.5 text-[11px] outline-none placeholder:text-white/25 focus:border-white/40"
                />
                <Button
                  type="submit"
                  size="xs"
                  variant="outline"
                  disabled={busy || !clientSecret.trim()}
                >
                  Save secret
                </Button>
                <p className="text-[10px] text-white/30">
                  Stored in Windows Credential Manager. Google requires it for token exchange.
                </p>
              </form>
            )}
          </details>

          {error && (
            <p role="alert" className="mt-3 break-words text-[10px] text-white">
              {error}
            </p>
          )}
        </article>

        <div className="rounded-xl border border-dashed border-line/70 p-3 text-[10px] text-white/35">
          More connectors (GitHub, Notion, Slack) are not implemented yet. MCP servers
          remain available under the MCP tab.
        </div>
      </div>
    </section>
  );
}
