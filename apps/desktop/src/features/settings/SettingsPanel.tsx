import { useEffect, useState, type FormEvent } from "react";
import type { AgentSettings } from "@personal-agent/contracts";

import { Button } from "@/components/ui/button";
import { getSettings, setKiloKey } from "@/lib/bridge";

export function SettingsPanel() {
  const [settings, setSettings] = useState<AgentSettings | null>(null);
  const [draft, setDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    getSettings()
      .then(setSettings)
      .catch((cause: unknown) => setError(String(cause)));
  }, []);

  async function save(event: FormEvent) {
    event.preventDefault();
    const key = draft.trim();
    if (!key || saving) return;
    setSaving(true);
    setError(null);
    setSaved(false);
    try {
      setSettings(await setKiloKey(key));
      setDraft("");
      setSaved(true);
    } catch (cause) {
      setError(String(cause));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="flex min-h-0 flex-1 flex-col" aria-label="Settings">
      <header className="border-b border-white/10 px-3 py-3">
        <h2 className="text-xs font-semibold tracking-wide">Settings</h2>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto p-3">
        <dl className="space-y-2 text-xs">
          <div className="flex items-center justify-between gap-2">
            <dt className="text-white/40">Provider</dt>
            <dd className="truncate text-white/80">{settings?.provider ?? "…"}</dd>
          </div>
          <div className="flex items-center justify-between gap-2">
            <dt className="text-white/40">Model</dt>
            <dd className="truncate text-white/80">{settings?.model ?? "…"}</dd>
          </div>
          <div className="flex items-center justify-between gap-2">
            <dt className="text-white/40">API key</dt>
            <dd
              className={
                settings?.hasApiKey ? "text-emerald-300" : "text-amber-300"
              }
            >
              {settings ? (settings.hasApiKey ? "configured" : "missing") : "…"}
            </dd>
          </div>
        </dl>

        <form onSubmit={save} className="mt-5 space-y-2">
          <label
            htmlFor="kilo-key"
            className="block text-xs font-medium text-white/70"
          >
            Gateway API key
          </label>
          <input
            id="kilo-key"
            name="kilo-key"
            type="password"
            autoComplete="off"
            spellCheck={false}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            placeholder="sk-… or signed-in token"
            className="h-9 w-full rounded-md border border-white/15 bg-white/5 px-3 text-sm outline-none placeholder:text-white/30 focus:border-accent"
          />
          <Button
            type="submit"
            size="sm"
            className="w-full"
            disabled={saving || draft.trim().length === 0}
          >
            {saving ? "Saving…" : "Save key"}
          </Button>
          <p className="text-[10px] leading-relaxed text-white/35">
            Stored in Windows Credential Manager, never in files or logs. Takes
            effect on the next message; no restart needed.
          </p>
        </form>

        {saved && (
          <p role="status" className="mt-2 text-xs text-emerald-300">
            Key saved.
          </p>
        )}
        {error && (
          <p role="alert" className="mt-2 break-words text-xs text-red-300">
            {error}
          </p>
        )}
      </div>
    </section>
  );
}
