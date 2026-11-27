import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import type {
  AgentSettings,
  AvailableModel,
  ModelRouting,
  Personality,
} from "@personal-agent/contracts";

import { Button } from "@/components/ui/button";
import {
  getModelRouting,
  getPersonality,
  getSettings,
  listAvailableModels,
  setKiloKey,
  setModelRouting,
  setPersonality,
} from "@/lib/bridge";

function Section({
  title,
  hint,
  children,
}: {
  title: string;
  hint: string;
  children: ReactNode;
}) {
  return (
    <section className="rounded-xl border border-line/70 bg-black p-3">
      <h3 className="text-xs font-medium text-white">{title}</h3>
      <p className="mb-3 mt-0.5 text-[10px] leading-relaxed text-muted/70">{hint}</p>
      {children}
    </section>
  );
}

function Field({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  return (
    <label className="block space-y-1.5">
      <span className="block text-[10px] text-white/50">{label}</span>
      {children}
    </label>
  );
}

const inputClass =
  "h-8 w-full rounded-md border border-line bg-black px-2.5 text-[11px] text-white outline-none placeholder:text-white/25 focus:border-white/40";

export function SettingsPanel() {
  const [settings, setSettings] = useState<AgentSettings | null>(null);
  const [keyDraft, setKeyDraft] = useState("");
  const [personality, setPersonalityState] = useState<Personality | null>(null);
  const [routing, setRouting] = useState<ModelRouting | null>(null);
  const [models, setModels] = useState<AvailableModel[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState("");

  useEffect(() => {
    getSettings().then(setSettings).catch((cause: unknown) => setError(String(cause)));
    getPersonality()
      .then(setPersonalityState)
      .catch((cause: unknown) => setError(String(cause)));
    getModelRouting()
      .then(setRouting)
      .catch((cause: unknown) => setError(String(cause)));
    listAvailableModels().then(setModels).catch(() => setModels([]));
  }, []);

  async function saveKey(event: FormEvent) {
    event.preventDefault();
    const key = keyDraft.trim();
    if (!key || busy) return;
    setBusy(true);
    setError(null);
    try {
      setSettings(await setKiloKey(key));
      setKeyDraft("");
      setSaved("Gateway key saved.");
    } catch (cause) {
      setError(String(cause));
    } finally {
      setBusy(false);
    }
  }

  async function savePersonality() {
    if (!personality || busy) return;
    setBusy(true);
    setError(null);
    try {
      setPersonalityState(await setPersonality(personality));
      setSaved("Personality saved.");
    } catch (cause) {
      setError(String(cause));
    } finally {
      setBusy(false);
    }
  }

  async function saveRouting() {
    if (!routing || busy) return;
    setBusy(true);
    setError(null);
    try {
      setRouting(await setModelRouting(routing));
      setSaved("Model routing saved.");
    } catch (cause) {
      setError(String(cause));
    } finally {
      setBusy(false);
    }
  }

  const visibleModels = models.filter((model) => !model.free || routing?.allowPaid);
  const modelOptions = (
    <optgroup label="Free models">
      {models.filter((m) => m.free).map((model) => (
        <option key={model.id} value={model.id}>
          {model.name}
        </option>
      ))}
    </optgroup>
  );

  return (
    <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3">
      <Section title="Gateway" hint="Model access for this machine. Keys never enter files or logs.">
        <dl className="space-y-1.5 text-[11px]">
          <div className="flex justify-between gap-2">
            <dt className="text-muted">Provider</dt>
            <dd className="text-soft">{settings?.provider ?? "…"}</dd>
          </div>
          <div className="flex justify-between gap-2">
            <dt className="text-muted">API key</dt>
            <dd className={settings?.hasApiKey ? "text-success" : "text-warning"}>
              {settings ? (settings.hasApiKey ? "configured" : "missing") : "…"}
            </dd>
          </div>
        </dl>
        <form onSubmit={saveKey} className="mt-3 space-y-2">
          <Field label="Gateway API key">
            <input
              type="password"
              autoComplete="off"
              spellCheck={false}
              value={keyDraft}
              onChange={(event) => setKeyDraft(event.target.value)}
              placeholder="sk-… or signed-in token"
              className={inputClass}
            />
          </Field>
          <Button type="submit" size="xs" disabled={busy || !keyDraft.trim()}>
            Save key
          </Button>
        </form>
      </Section>

      <Section
        title="Personality"
        hint="How your companion speaks and what boundaries it respects. Applied on the next message."
      >
        {personality ? (
          <div className="space-y-2">
            <Field label="Name">
              <input
                value={personality.name}
                onChange={(event) =>
                  setPersonalityState({ ...personality, name: event.target.value })
                }
                className={inputClass}
              />
            </Field>
            <Field label="Tone">
              <input
                value={personality.tone}
                onChange={(event) =>
                  setPersonalityState({ ...personality, tone: event.target.value })
                }
                className={inputClass}
              />
            </Field>
            <Field label="Verbosity">
              <select
                value={personality.verbosity}
                onChange={(event) =>
                  setPersonalityState({ ...personality, verbosity: event.target.value })
                }
                className={inputClass}
              >
                {["concise", "balanced", "detailed"].map((value) => (
                  <option key={value} value={value}>
                    {value}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Boundaries">
              <textarea
                rows={2}
                value={personality.boundaries}
                onChange={(event) =>
                  setPersonalityState({ ...personality, boundaries: event.target.value })
                }
                className={`${inputClass} h-auto resize-none py-1.5`}
              />
            </Field>
            <Field label="Custom instructions">
              <textarea
                rows={3}
                value={personality.instructions}
                onChange={(event) =>
                  setPersonalityState({ ...personality, instructions: event.target.value })
                }
                className={`${inputClass} h-auto resize-none py-1.5`}
              />
            </Field>
            <Button size="xs" onClick={() => void savePersonality()} disabled={busy}>
              Save personality
            </Button>
          </div>
        ) : (
          <p className="text-[11px] text-muted">Loading…</p>
        )}
      </Section>

      <Section
        title="Model routing"
        hint="Choose a model per workload. Free models are enforced by gateway pricing metadata."
      >
        {routing ? (
          <div className="space-y-2">
            {(
              [
                ["conversation", "Conversation"],
                ["planning", "Planning / summaries"],
                ["coding", "Coding"],
                ["vision", "Vision"],
              ] as const
            ).map(([key, label]) => (
              <Field key={key} label={label}>
                <select
                  value={routing[key]}
                  onChange={(event) =>
                    setRouting({ ...routing, [key]: event.target.value })
                  }
                  className={inputClass}
                >
                  <option value={routing[key]}>{routing[key]}</option>
                  {modelOptions}
                  {routing.allowPaid &&
                    visibleModels.map((model) => (
                      <option key={model.id} value={model.id}>
                        {model.name} (paid)
                      </option>
                    ))}
                </select>
              </Field>
            ))}
            <label className="flex items-center gap-2 text-[10px] text-white/50">
              <input
                type="checkbox"
                checked={routing.allowPaid}
                onChange={(event) =>
                  setRouting({ ...routing, allowPaid: event.target.checked })
                }
                className="accent-white"
              />
              Allow paid models (uses your gateway credits)
            </label>
            <Button size="xs" onClick={() => void saveRouting()} disabled={busy}>
              Save routing
            </Button>
          </div>
        ) : (
          <p className="text-[11px] text-muted">Loading…</p>
        )}
      </Section>

      {saved && (
        <p role="status" className="text-[11px] text-success">
          {saved}
        </p>
      )}
      {error && (
        <p role="alert" className="break-words text-[11px] text-danger">
          {error}
        </p>
      )}
    </div>
  );
}
