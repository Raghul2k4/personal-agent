import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { ChevronRight } from "lucide-react";
import type {
  AgentSettings,
  AvailableModel,
  AutonomyRule,
  CompanionSettings,
  LocalModelSettings,
  ModelCatalogItem,
  ModelPullStatus,
  ModelRouting,
  Personality,
  RootsSettings,
  SchedulingSettings,
} from "@personal-agent/contracts";

import { Button } from "@/components/ui/button";
import { PRESETS } from "@/features/companion/presets";
import {
  applyCompanionPreset,
  getAutonomyRules,
  getLocalModel,
  getCompanion,
  getModelPullStatus,
  getModelRouting,
  getPersonality,
  getRoots,
  getScheduling,
  getSettings,
  listAvailableModels,
  listInstalledLocalModels,
  listModelCatalog,
  removeModel,
  setKiloKey,
  setCompanion,
  setCompanionVisible,
  setAutonomyRules,
  setLocalModel,
  setModelRouting,
  startModelPull,
  setPersonality,
  setRoots,
  setScheduling,
} from "@/lib/bridge";

function Section({
  title,
  hint,
  children,
  defaultOpen = false,
  badge,
}: {
  title: string;
  hint: string;
  children: ReactNode;
  defaultOpen?: boolean;
  badge?: ReactNode;
}) {
  return (
    <details
      open={defaultOpen}
      className="group rounded-xl border border-line/70 bg-black [&::-webkit-details-marker]:hidden"
    >
      <summary className="flex cursor-pointer list-none items-start gap-2.5 px-3.5 py-3 [&::-webkit-details-marker]:hidden">
        <ChevronRight
          size={15}
          className="mt-0.5 shrink-0 text-muted/60 transition-transform group-open:rotate-90"
        />
        <div className="min-w-0 flex-1">
          <h3 className="text-[13px] font-medium text-white">{title}</h3>
          <p className="mt-0.5 text-[11px] leading-relaxed text-muted/70">{hint}</p>
        </div>
        {badge}
      </summary>
      <div className="border-t border-line/60 px-3.5 py-3.5">{children}</div>
    </details>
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
      <span className="block text-[11px] text-white/60">{label}</span>
      {children}
    </label>
  );
}

const inputClass =
  "h-9 w-full rounded-md border border-line bg-black px-3 text-xs text-white outline-none placeholder:text-white/25 focus:border-white/40";

function formatRate(bytesPerSecond?: number): string {
  if (!bytesPerSecond || bytesPerSecond <= 0) return "";
  if (bytesPerSecond >= 1024 * 1024) {
    return `${(bytesPerSecond / 1024 / 1024).toFixed(1)} MB/s`;
  }
  return `${(bytesPerSecond / 1024).toFixed(0)} KB/s`;
}

export function SettingsPanel() {
  const [settings, setSettings] = useState<AgentSettings | null>(null);
  const [keyDraft, setKeyDraft] = useState("");
  const [personality, setPersonalityState] = useState<Personality | null>(null);
  const [routing, setRouting] = useState<ModelRouting | null>(null);
  const [models, setModels] = useState<AvailableModel[]>([]);
  const [scheduling, setSchedulingState] = useState<SchedulingSettings | null>(null);
  const [roots, setRootsState] = useState<RootsSettings | null>(null);
  const [localModel, setLocalModelState] = useState<LocalModelSettings | null>(null);
  const [installedLocal, setInstalledLocal] = useState<string[]>([]);
  const [progress, setProgress] = useState<ModelPullStatus | null>(null);
  const [rules, setRules] = useState<AutonomyRule[]>([]);
  const [ruleTool, setRuleTool] = useState("*");
  const [ruleClass, setRuleClass] = useState("*");
  const [ruleEffect, setRuleEffect] = useState<AutonomyRule["effect"]>("ask");
  const [ruleNote, setRuleNote] = useState("");
  const [companion, setCompanionState] = useState<CompanionSettings | null>(null);
  const [catalog, setCatalog] = useState<ModelCatalogItem[]>([]);
  const [catalogKind, setCatalogKind] = useState("all");
  const [catalogBusy, setCatalogBusy] = useState<string[]>([]);
  const activeJob = useRef<string | null>(null);
  const [rootsDraft, setRootsDraft] = useState("");
  const [excludedDraft, setExcludedDraft] = useState("");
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
    getScheduling()
      .then(setSchedulingState)
      .catch((cause: unknown) => setError(String(cause)));
    getLocalModel()
      .then(setLocalModelState)
      .catch((cause: unknown) => setError(String(cause)));
    listInstalledLocalModels().then(setInstalledLocal).catch(() => setInstalledLocal([]));
    getCompanion()
      .then(setCompanionState)
      .catch((cause: unknown) => setError(String(cause)));
    getAutonomyRules().then(setRules).catch(() => setRules([]));
    listModelCatalog().then(setCatalog).catch(() => setCatalog([]));
    getRoots()
      .then((value) => {
        setRootsState(value);
        setRootsDraft(value.allowedRoots.join("\n"));
        setExcludedDraft(value.excludedPaths.join("\n"));
      })
      .catch((cause: unknown) => setError(String(cause)));
  }, []);

  async function switchAccess(mode: "cloud" | "local" | "hybrid") {
    if (!localModel || busy) return;
    setBusy(true);
    setError(null);
    try {
      const workloads = (
        mode === "hybrid"
          ? localModel.workloads
          : Object.fromEntries(
              Object.entries(localModel.workloads).map(([key]) => [key, mode]),
            )
      ) as LocalModelSettings["workloads"];
      const next = await setLocalModel({
        ...localModel,
        mode,
        enabled: mode !== "cloud",
        workloads,
      });
      setLocalModelState(next);
      setSaved(
        mode === "hybrid"
          ? "Hybrid on — choose local or cloud per workload below."
          : mode === "local"
            ? "Switched to local models (offline capable)."
            : "Switched to the cloud gateway.",
      );
    } catch (cause) {
      setError(String(cause));
    } finally {
      setBusy(false);
    }
  }

  async function switchServer(baseUrl: string) {
    if (!localModel) return;
    const next = { ...localModel, baseUrl };
    setLocalModelState(next);
    void setLocalModel(next).catch(() => undefined);
    const available = await listInstalledLocalModels().catch(() => []);
    setInstalledLocal(available);
    if (available.length) {
      const withModels = {
        ...next,
        conversation: available[0],
        planning: available[0],
        coding: available[0],
        vision: available[0],
      };
      setLocalModelState(withModels);
      void setLocalModel(withModels).catch(() => undefined);
    }
  }

  async function saveCompanionSettings() {
    if (!companion || busy) return;
    setBusy(true);
    setError(null);
    try {
      setCompanionState(await setCompanion(companion));
      setSaved("Companion behaviour saved.");
    } catch (cause) {
      setError(String(cause));
    } finally {
      setBusy(false);
    }
  }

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

  async function saveLocalSettings() {
    if (!localModel || busy) return;
    setBusy(true);
    setError(null);
    try {
      setLocalModelState(await setLocalModel(localModel));
      setSaved("Local model settings saved.");
    } catch (cause) {
      setError(String(cause));
    } finally {
      setBusy(false);
    }
  }

  async function refreshCatalog() {
    setCatalog(await listModelCatalog());
  }

  async function downloadModel(name: string) {
    setCatalogBusy((current) => [...new Set([...current, name])]);
    setError(null);
    try {
      const job = await startModelPull(name);
      if (!job.ok || !job.jobId) {
        setError(job.message);
        return;
      }
      const ownsBar = activeJob.current === null;
      if (ownsBar) {
        activeJob.current = job.jobId;
        setProgress({
          ok: true,
          state: "running",
          name,
          status: job.message,
          percent: 0,
          rateBps: 0,
          message: job.message,
        });
      }
      for (;;) {
        await new Promise((resolve) => window.setTimeout(resolve, 500));
        const status = await getModelPullStatus(job.jobId);
        if (activeJob.current === job.jobId) setProgress(status);
        if (status.state !== "running" && status.state !== "queued") {
          if (status.state === "done") {
            const updatedCatalog = await listModelCatalog();
            setCatalog(updatedCatalog);
            const available = await listInstalledLocalModels().catch(() => []);
            setInstalledLocal(available);
            const entry = updatedCatalog.find((item) => item.name === name);
            if (entry && localModel) {
              const patch: Partial<LocalModelSettings> =
                entry.kind === "chat"
                  ? { conversation: name, planning: name }
                  : entry.kind === "coding"
                    ? { coding: name }
                    : entry.kind === "vision"
                      ? { vision: name }
                      : entry.kind === "stt"
                        ? { stt: name }
                        : { tts: name };
              const next = { ...localModel, ...patch };
              setLocalModelState(next);
              void setLocalModel(next).catch(() => undefined);
              setSaved(`${status.message} Selected for ${entry.kind}.`);
            } else {
              setSaved(status.message);
            }
          } else {
            setError(status.message);
          }
          if (activeJob.current === job.jobId) activeJob.current = null;
          break;
        }
      }
    } catch (cause) {
      setError(String(cause));
      if (activeJob.current) activeJob.current = null;
    } finally {
      setCatalogBusy((current) => current.filter((item) => item !== name));
    }
  }

  async function deleteModelFile(name: string) {
    setCatalogBusy((current) => [...new Set([...current, name])]);
    try {
      const result = await removeModel(name);
      if (!result.ok) setError(result.message);
      else setSaved(result.message);
      await refreshCatalog();
      listInstalledLocalModels().then(setInstalledLocal).catch(() => setInstalledLocal([]));
    } catch (cause) {
      setError(String(cause));
    } finally {
      setCatalogBusy((current) => current.filter((item) => item !== name));
    }
  }

  function setWorkloadRuntime(
    key: keyof LocalModelSettings["workloads"],
    value: "local" | "cloud",
  ) {
    if (!localModel) return;
    const next = {
      ...localModel,
      mode: "hybrid" as const,
      enabled: true,
      workloads: { ...localModel.workloads, [key]: value },
    };
    setLocalModelState(next);
    void setLocalModel(next).catch(() => undefined);
  }

  async function saveSchedulingSettings() {
    if (!scheduling || busy) return;
    setBusy(true);
    setError(null);
    try {
      setSchedulingState(await setScheduling(scheduling));
      setSaved("Scheduling rules saved.");
    } catch (cause) {
      setError(String(cause));
    } finally {
      setBusy(false);
    }
  }

  async function saveRoots() {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const value = await setRoots({
        allowedRoots: rootsDraft
          .split(/[\n,]/)
          .map((item) => item.trim())
          .filter(Boolean),
        excludedPaths: excludedDraft
          .split(/[\n,]/)
          .map((item) => item.trim())
          .filter(Boolean),
      });
      setRootsState(value);
      setSaved("File access updated.");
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

  function persistRules(next: AutonomyRule[]) {
    setRules(next);
    void setAutonomyRules(next)
      .then(setRules)
      .catch((cause: unknown) => setError(String(cause)));
  }

  function addRule() {
    const next = [
      ...rules,
      {
        id: `rule-${Date.now()}`,
        tool: ruleTool.trim() || "*",
        actionClass: ruleClass.trim() || "*",
        effect: ruleEffect,
        note: ruleNote.trim(),
      },
    ];
    persistRules(next);
    setRuleNote("");
  }

  function removeRule(id: string) {
    persistRules(rules.filter((rule) => rule.id !== id));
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
      <div className="rounded-xl border border-white/20 bg-white/[0.04] p-3.5">
        <div className="flex items-center justify-between gap-2">
          <div>
            <p className="text-[13px] font-medium text-white">Where your AI runs</p>
            <p className="mt-0.5 text-[11px] leading-relaxed text-muted/70">
              Cloud needs an API key. Local runs offline through Ollama or LM Studio.
            </p>
          </div>
          <span className="shrink-0 rounded-full border border-line px-2 py-0.5 text-[10px] text-muted">
            {localModel?.mode === "hybrid"
              ? "Hybrid"
              : localModel?.mode === "local"
                ? "Offline ready"
                : "Online"}
          </span>
        </div>
        <div className="mt-3 grid grid-cols-3 gap-2">
          <button
            type="button"
            aria-label="Use cloud gateway"
            aria-pressed={localModel?.mode === "cloud"}
            disabled={busy || !localModel}
            onClick={() => void switchAccess("cloud")}
            className={`rounded-lg border px-3 py-2.5 text-left transition-colors ${
              localModel?.mode === "cloud"
                ? "border-white/60 bg-white/15 text-white"
                : "border-line text-muted hover:border-white/30 hover:text-white"
            }`}
          >
            <span className="block text-xs font-medium">Cloud</span>
            <span className="mt-0.5 block text-[10px] opacity-70">
              {settings?.hasApiKey ? "Key ready" : "Needs a key"}
            </span>
          </button>
          <button
            type="button"
            aria-label="Use hybrid routing"
            aria-pressed={localModel?.mode === "hybrid"}
            disabled={busy || !localModel}
            onClick={() => void switchAccess("hybrid")}
            className={`rounded-lg border px-3 py-2.5 text-left transition-colors ${
              localModel?.mode === "hybrid"
                ? "border-white/60 bg-white/15 text-white"
                : "border-line text-muted hover:border-white/30 hover:text-white"
            }`}
          >
            <span className="block text-xs font-medium">Hybrid</span>
            <span className="mt-0.5 block text-[10px] opacity-70">Pick per workload</span>
          </button>
          <button
            type="button"
            aria-label="Use local models"
            aria-pressed={localModel?.mode === "local"}
            disabled={busy || !localModel}
            onClick={() => void switchAccess("local")}
            className={`rounded-lg border px-3 py-2.5 text-left transition-colors ${
              localModel?.mode === "local"
                ? "border-white/60 bg-white/15 text-white"
                : "border-line text-muted hover:border-white/30 hover:text-white"
            }`}
          >
            <span className="block text-xs font-medium">Local</span>
            <span className="mt-0.5 block text-[10px] opacity-70">Ollama / LM Studio</span>
          </button>
        </div>
        {localModel?.mode === "hybrid" && (
          <div className="mt-3 grid grid-cols-2 gap-2 border-t border-line/60 pt-3">
            {(
              [
                ["conversation", "Chat"],
                ["planning", "Planning"],
                ["coding", "Coding"],
                ["vision", "Vision"],
              ] as const
            ).map(([key, label]) => (
              <label key={key} className="flex items-center justify-between gap-2 text-[11px] text-white/70">
                <span>{label}</span>
                <select
                  aria-label={`${label} runtime`}
                  value={localModel.workloads[key] ?? "cloud"}
                  onChange={(event) =>
                    setWorkloadRuntime(key, event.target.value as "local" | "cloud")
                  }
                  className="rounded border border-line bg-black/60 px-1.5 py-1 text-[10px] text-white"
                >
                  <option value="cloud">Cloud</option>
                  <option value="local">Local</option>
                </select>
              </label>
            ))}
          </div>
        )}
        {saved && <p className="mt-2 text-[10px] text-success">{saved}</p>}
      </div>
      <div className="grid grid-cols-2 gap-2">
        <div className="rounded-lg border border-line/70 bg-white/[0.02] p-2.5">
          <p className="text-[11px] tracking-wide text-muted/60 uppercase">Personality</p>
          <p className="mt-1 truncate text-xs text-white">{personality?.name ?? "…"}</p>
          <p className="mt-0.5 truncate text-[11px] text-muted/70">
            {personality?.verbosity ?? "…"} responses
          </p>
        </div>
        <div className="rounded-lg border border-line/70 bg-white/[0.02] p-2.5">
          <p className="text-[11px] tracking-wide text-muted/60 uppercase">Check-ins</p>
          <p className="mt-1 text-xs text-white">
            {companion?.checkinsEnabled ? "On" : "Off"}
          </p>
          <p className="mt-0.5 text-[11px] text-muted/70">
            {companion?.checkinMinutes ?? 120} min interval
          </p>
        </div>
      </div>
      <p className="px-1 text-[11px] leading-relaxed text-muted/60">
        The switch above takes effect immediately. Open a section below to change details.
      </p>

      <Section
        title="Gateway"
        hint="Model access for this machine. Keys never enter files or logs."
        defaultOpen
        badge={
          <span className="shrink-0 rounded-full border border-line px-2 py-0.5 text-[11px] text-muted">
            {settings?.hasApiKey ? "Ready" : "Needs key"}
          </span>
        }
      >
        <dl className="space-y-1.5 text-xs">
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
          <Button type="submit" size="sm" disabled={busy || !keyDraft.trim()}>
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
            <Button size="sm" onClick={() => void savePersonality()} disabled={busy}>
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
            <label className="flex items-center gap-2 text-[11px] text-white/50">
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
            <Field label="Reasoning effort (cloud models)">
              <select
                value={routing.reasoningEffort}
                onChange={(event) =>
                  setRouting({
                    ...routing,
                    reasoningEffort: event.target
                      .value as ModelRouting["reasoningEffort"],
                  })
                }
                className={inputClass}
              >
                <option value="off">Off — answer directly</option>
                <option value="low">Low</option>
                <option value="medium">Medium</option>
                <option value="high">High</option>
              </select>
            </Field>
            <div className="space-y-1">
              <p className="text-[11px] text-white/50">Request reasoning for</p>
              <div className="flex flex-wrap gap-3">
                {(
                  [
                    ["conversation", "Conversation"],
                    ["planning", "Planning / summaries"],
                    ["coding", "Coding"],
                  ] as const
                ).map(([workload, label]) => (
                  <label
                    key={workload}
                    className="flex items-center gap-1.5 text-[11px] text-white/50"
                  >
                    <input
                      type="checkbox"
                      className="accent-white"
                      disabled={routing.reasoningEffort === "off"}
                      checked={routing.reasoningWorkloads.includes(workload)}
                      onChange={(event) =>
                        setRouting({
                          ...routing,
                          reasoningWorkloads: event.target.checked
                            ? [...routing.reasoningWorkloads, workload]
                            : routing.reasoningWorkloads.filter(
                                (item) => item !== workload,
                              ),
                        })
                      }
                    />
                    {label}
                  </label>
                ))}
              </div>
              <p className="text-[10px] leading-relaxed text-muted/60">
                Reasoning streams live into chat and is never saved. Models
                decide whether to emit it — some free models send none, and
                local endpoints ignore the hint.
              </p>
            </div>
            <Button size="sm" onClick={() => void saveRouting()} disabled={busy}>
              Save routing
            </Button>
          </div>
        ) : (
          <p className="text-[11px] text-muted">Loading…</p>
        )}
      </Section>

      <Section
        title="File access"
        hint="Folders the agent may read from. Downloads, Documents and Desktop are included by default."
      >
        <div className="space-y-2">
          <Field label="Allowed roots (one per line)">
            <textarea
              rows={3}
              value={rootsDraft}
              onChange={(event) => setRootsDraft(event.target.value)}
              className={`${inputClass} h-auto resize-none py-1.5 font-mono`}
            />
          </Field>
          <Field label="Excluded paths (optional)">
            <textarea
              rows={2}
              value={excludedDraft}
              onChange={(event) => setExcludedDraft(event.target.value)}
              className={`${inputClass} h-auto resize-none py-1.5 font-mono`}
            />
          </Field>
          <Button size="sm" onClick={() => void saveRoots()} disabled={busy}>
            Save file access
          </Button>
          {roots && (
            <p className="text-[11px] text-white/40">
              {roots.allowedRoots.length} allowed · {roots.excludedPaths.length} excluded
            </p>
          )}
        </div>
      </Section>

      <Section
        title="Scheduling"
        hint="Rules the planner follows. Suggest never writes; Controlled creates events after approval."
      >
        {scheduling ? (
          <div className="space-y-2">
            <Field label="Mode">
              <select
                value={scheduling.mode}
                onChange={(event) =>
                  setSchedulingState({
                    ...scheduling,
                    mode: event.target.value as SchedulingSettings["mode"],
                  })
                }
                className={inputClass}
              >
                <option value="suggest">Suggest (no writes)</option>
                <option value="controlled">Controlled (approval to write)</option>
                <option value="read_only">Read only</option>
              </select>
            </Field>
            <div className="grid grid-cols-2 gap-2">
              <Field label="Work starts">
                <input
                  value={scheduling.workStart}
                  onChange={(event) =>
                    setSchedulingState({ ...scheduling, workStart: event.target.value })
                  }
                  className={inputClass}
                />
              </Field>
              <Field label="Work ends">
                <input
                  value={scheduling.workEnd}
                  onChange={(event) =>
                    setSchedulingState({ ...scheduling, workEnd: event.target.value })
                  }
                  className={inputClass}
                />
              </Field>
            </div>
            <Field label="Max work hours per day">
              <input
                type="number"
                min={1}
                max={16}
                step={0.5}
                value={scheduling.maxDailyHours}
                onChange={(event) =>
                  setSchedulingState({
                    ...scheduling,
                    maxDailyHours: Number(event.target.value),
                  })
                }
                className={inputClass}
              />
            </Field>
            <Field label="Protected blocks (HH:MM-HH:MM, comma separated)">
              <input
                value={scheduling.protectedBlocks}
                onChange={(event) =>
                  setSchedulingState({
                    ...scheduling,
                    protectedBlocks: event.target.value,
                  })
                }
                className={inputClass}
              />
            </Field>
            <label className="flex items-center gap-2 text-[11px] text-white/50">
              <input
                type="checkbox"
                checked={scheduling.allowMovingMeetings}
                onChange={(event) =>
                  setSchedulingState({
                    ...scheduling,
                    allowMovingMeetings: event.target.checked,
                  })
                }
                className="accent-white"
              />
              Allow scheduling over existing meetings
            </label>
            <Button size="sm" onClick={() => void saveSchedulingSettings()} disabled={busy}>
              Save scheduling
            </Button>
          </div>
        ) : (
          <p className="text-[11px] text-muted">Loading…</p>
        )}
      </Section>

      <Section
        title="Autonomy rules"
        hint="Deterministic rules that tighten or relax tool approvals before the Open Dot-style review. '*' matches everything; deny always wins; rules cannot allow delete/send/share/admin."
      >
        <div className="space-y-2">
          {rules.length === 0 ? (
            <p className="text-[11px] text-white/40">No rules yet. The built-in policy still applies.</p>
          ) : (
            rules.map((rule) => (
              <div key={rule.id} className="flex items-center justify-between gap-2 rounded-md border border-line/60 px-2 py-1.5">
                <span className="truncate text-[11px] text-white/70">
                  {rule.tool} · {rule.actionClass} → {rule.effect}
                  {rule.note ? ` (${rule.note})` : ""}
                </span>
                <button
                  type="button"
                  aria-label={`Remove rule ${rule.id}`}
                  onClick={() => removeRule(rule.id)}
                  className="text-[11px] text-white/40 hover:text-white"
                >
                  Remove
                </button>
              </div>
            ))
          )}
          <div className="grid grid-cols-4 gap-1.5">
            <input
              aria-label="Rule tool"
              value={ruleTool}
              onChange={(event) => setRuleTool(event.target.value)}
              placeholder="Tool or *"
              className={inputClass}
            />
            <select
              aria-label="Rule action class"
              value={ruleClass}
              onChange={(event) => setRuleClass(event.target.value)}
              className={inputClass}
            >
              <option value="*">Any class</option>
              <option value="read">read</option>
              <option value="write">write</option>
              <option value="execute">execute</option>
              <option value="delete">delete</option>
              <option value="send">send</option>
              <option value="share">share</option>
              <option value="admin">admin</option>
            </select>
            <select
              aria-label="Rule effect"
              value={ruleEffect}
              onChange={(event) => setRuleEffect(event.target.value as AutonomyRule["effect"])}
              className={inputClass}
            >
              <option value="ask">Ask</option>
              <option value="deny">Deny</option>
              <option value="allow">Allow</option>
            </select>
            <input
              aria-label="Rule note"
              value={ruleNote}
              onChange={(event) => setRuleNote(event.target.value)}
              placeholder="Note"
              className={inputClass}
            />
          </div>
          <Button size="sm" onClick={addRule} disabled={!ruleTool.trim()}>
            Add rule
          </Button>
        </div>
      </Section>

      <Section
        title="Companion"
        hint="Personality, proactive check-ins and notifications. The switch above controls local vs cloud."
      >
        {companion ? (
          <div className="space-y-3">
            <label className="flex items-center gap-2 text-[11px] text-white/70">
              <input
                type="checkbox"
                checked={companion.presenceEnabled}
                onChange={(event) => {
                  const next = {
                    ...companion,
                    presenceEnabled: event.target.checked,
                  };
                  setCompanionState(next);
                  void setCompanionVisible(next.presenceEnabled);
                }}
                className="accent-white"
              />
              Show animated companion on desktop (Alt+Shift+P)
            </label>
            <Field label="Design">
              <div className="grid grid-cols-4 gap-1.5">
                {PRESETS.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    title={item.blurb}
                    onClick={() => {
                      const next = { ...companion, presencePreset: item.id };
                      setCompanionState(next);
                      void setCompanion(next).catch(() => undefined);
                      void applyCompanionPreset(item.id);
                    }}
                    className={`rounded-md border px-2 py-1.5 text-[11px] transition ${
                      companion.presencePreset === item.id
                        ? "border-white/60 bg-white/10 text-white"
                        : "border-line text-white/50 hover:border-white/30"
                    }`}
                  >
                    {item.label}
                  </button>
                ))}
              </div>
            </Field>
            <p className="text-[11px] text-white/40">
              Alt+Shift+P shows or hides the companion. Alt+Shift+O swaps the design.
            </p>
            <Field label="How it talks">
              <select
                value={companion.sass}
                onChange={(event) =>
                  setCompanionState({
                    ...companion,
                    sass: event.target.value as CompanionSettings["sass"],
                  })
                }
                className={inputClass}
              >
                <option value="off">Neutral — just the facts</option>
                <option value="playful">Playful — light teasing</option>
                <option value="spicy">Spicy — full of itself</option>
              </select>
            </Field>
            <label className="flex items-center gap-2 text-[11px] text-white/70">
              <input
                type="checkbox"
                checked={companion.checkinsEnabled}
                onChange={(event) =>
                  setCompanionState({ ...companion, checkinsEnabled: event.target.checked })
                }
                className="accent-white"
              />
              Periodic check-ins
            </label>
            <Field label="Check-in interval (minutes)">
              <input
                type="number"
                min={15}
                max={1440}
                value={companion.checkinMinutes}
                onChange={(event) =>
                  setCompanionState({ ...companion, checkinMinutes: Number(event.target.value) })
                }
                className={inputClass}
              />
            </Field>
            <Field label="What the check-in should ask">
              <input
                value={companion.checkinPrompt}
                onChange={(event) =>
                  setCompanionState({ ...companion, checkinPrompt: event.target.value })
                }
                className={inputClass}
              />
            </Field>
            <label className="flex items-center gap-2 text-[11px] text-white/70">
              <input
                type="checkbox"
                checked={companion.proactiveNotifications}
                onChange={(event) =>
                  setCompanionState({
                    ...companion,
                    proactiveNotifications: event.target.checked,
                  })
                }
                className="accent-white"
              />
              Notify me about task results and check-ins
            </label>
            <Button size="sm" onClick={() => void saveCompanionSettings()} disabled={busy}>
              Save companion
            </Button>
          </div>
        ) : (
          <p className="text-[11px] text-muted">Loading…</p>
        )}
      </Section>

      <Section
        title="Local models"
        hint="Local mode uses the six models below; cloud routing IDs are ignored while it is on. Pick installed tags from the dropdowns, then download more from the library. Sub-2B models are marked mobile-friendly."
      >
        {localModel ? (
          <div className="space-y-2">
            <p className="text-[11px] text-white/50">
              Mode: {localModel.mode === "hybrid" ? "Hybrid (per workload)" : localModel.mode === "local" ? "Local" : "Cloud"}.
              Change it at the top of Settings.
            </p>
            <Field label="Server">
              <div className="grid grid-cols-2 gap-1.5">
                {(
                  [
                    ["Ollama", "http://127.0.0.1:11434/v1"],
                    ["Colibri", "http://127.0.0.1:8000/v1"],
                  ] as const
                ).map(([label, url]) => (
                  <button
                    key={label}
                    type="button"
                    onClick={() => void switchServer(url)}
                    className={`rounded-md border px-2 py-1.5 text-[11px] transition ${
                      localModel.baseUrl === url
                        ? "border-white/60 bg-white/10 text-white"
                        : "border-line text-white/50 hover:border-white/30"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </Field>
            <Field label="Endpoint (Ollama default)">
              <input
                value={localModel.baseUrl}
                onChange={(event) =>
                  setLocalModelState({ ...localModel, baseUrl: event.target.value })
                }
                className={inputClass}
              />
            </Field>
            <div className="grid grid-cols-2 gap-2">
              {(
                [
                  ["conversation", "Chat"],
                  ["planning", "Planning"],
                  ["coding", "Coding"],
                  ["vision", "Vision"],
                  ["stt", "Speech to text"],
                  ["tts", "Text to speech"],
                ] as const
              ).map(([key, label]) => {
                const audio = key === "stt" || key === "tts";
                const options = Array.from(
                  new Set([
                    ...installedLocal.filter((name) =>
                      audio
                        ? /^(faster-whisper|piper)/i.test(name)
                        : !/^(faster-whisper|piper)/i.test(name),
                    ),
                    localModel[key],
                  ]),
                );
                return (
                  <Field key={key} label={label}>
                    <select
                      value={localModel[key]}
                      onChange={(event) =>
                        setLocalModelState({ ...localModel, [key]: event.target.value })
                      }
                      className={inputClass}
                    >
                      {options.map((name) => (
                        <option key={name} value={name}>
                          {installedLocal.includes(name) ? name : `${name} (not installed)`}
                        </option>
                      ))}
                    </select>
                  </Field>
                );
              })}
            </div>
            <Button size="sm" onClick={() => void saveLocalSettings()} disabled={busy}>
              Save local models
            </Button>

            {progress && (
              <div className="space-y-1 rounded-md border border-line/60 p-2">
                <div className="flex items-center justify-between gap-2 text-[10px] text-white/60">
                  <span className="truncate">
                    {progress.name}: {progress.status ?? progress.state}
                  </span>
                  <span className="shrink-0 tabular-nums">
                    {progress.state === "running"
                      ? `${Math.round(progress.percent ?? 0)}% ${formatRate(progress.rateBps)}`
                      : progress.state}
                  </span>
                </div>
                <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/10">
                  <div
                    className="h-full bg-white/80 transition-all duration-300"
                    style={{
                      width: `${Math.min(100, progress.percent ?? (progress.state === "done" ? 100 : 0))}%`,
                    }}
                  />
                </div>
              </div>
            )}

            <div className="border-t border-line/60 pt-2">
              <div className="mb-2 flex items-center gap-1.5">
                <span className="text-[11px] text-white/50">Library</span>
                <button
                  type="button"
                  title="Refresh the installed model dropdowns"
                  onClick={() =>
                    listInstalledLocalModels()
                      .then(setInstalledLocal)
                      .catch(() => setInstalledLocal([]))
                  }
                  className="rounded-full border border-line px-1.5 py-0.5 text-[11px] text-white/50 hover:border-white/30"
                >
                  Refresh
                </button>
                {["all", "chat", "coding", "vision", "stt", "tts"].map((kind) => (
                  <button
                    key={kind}
                    type="button"
                    onClick={() => setCatalogKind(kind)}
                    className={`rounded-full border px-1.5 py-0.5 text-[11px] ${
                      catalogKind === kind
                        ? "border-white/30 bg-white/10 text-white"
                        : "border-line text-white/40"
                    }`}
                  >
                    {kind}
                  </button>
                ))}
              </div>
              <div className="max-h-56 space-y-1.5 overflow-y-auto">
                {catalog
                  .filter((item) => catalogKind === "all" || item.kind === catalogKind)
                  .map((item) => (
                    <div
                      key={item.name}
                      className="flex items-center gap-2 rounded-md border border-line/60 p-1.5"
                    >
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-[11px] text-white/80">
                          {item.label}
                          {item.mobileOk && (
                            <span className="ml-1 text-[11px] text-success">mobile</span>
                          )}
                        </p>
                        <p className="truncate text-[11px] text-white/35">
                          {item.description} · {item.sizeB}B
                        </p>
                      </div>
                      {item.installed ? (
                        <button
                          type="button"
                          onClick={() => void deleteModelFile(item.name)}
                          disabled={catalogBusy.includes(item.name)}
                          className="text-[11px] text-white/40 hover:text-danger"
                        >
                          remove
                        </button>
                      ) : (
                        <button
                          type="button"
                          onClick={() => void downloadModel(item.name)}
                          disabled={catalogBusy.includes(item.name)}
                          className="text-[11px] text-accent hover:text-white"
                        >
                          {catalogBusy.includes(item.name) ? "..." : "download"}
                        </button>
                      )}
                    </div>
                  ))}
              </div>
            </div>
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
