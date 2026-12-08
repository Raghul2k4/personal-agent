import { useCallback, useEffect, useRef, useState } from "react";
import { ChevronDown, Cloud, Cpu, Server } from "lucide-react";
import type {
  AvailableModel,
  LocalModelSettings,
  ModelRouting,
} from "@personal-agent/contracts";

import { Button } from "@/components/ui/button";
import {
  getLocalModel,
  getModelRouting,
  listAvailableModels,
  listInstalledLocalModels,
  setLocalModel,
  setModelRouting,
} from "@/lib/bridge";
import { useUI } from "@/store/ui";

type AccessMode = LocalModelSettings["mode"];

const SELECT_CLASS =
  "w-full rounded-lg border border-line bg-black/40 px-2.5 py-2 text-xs text-soft outline-none focus:border-white/40";
const LABEL_CLASS =
  "text-[10px] font-semibold tracking-[0.14em] text-muted/55 uppercase";

function modeIcon(mode: AccessMode) {
  if (mode === "local") return <Cpu size={13} />;
  if (mode === "hybrid") return <Server size={13} />;
  return <Cloud size={13} />;
}

function modeLabel(mode: AccessMode): string {
  return mode === "local" ? "Local" : mode === "hybrid" ? "Hybrid" : "Cloud";
}

/**
 * One-click model switching in the top bar: access mode, the conversation
 * model, and reasoning effort — applied immediately, no Settings spelunking
 * and no Save buttons. Full per-workload routing stays in Settings.
 */
export function ModelSwitcher() {
  const setPanel = useUI((state) => state.setPanel);
  const [routing, setRouting] = useState<ModelRouting | null>(null);
  const [local, setLocal] = useState<LocalModelSettings | null>(null);
  const [cloudModels, setCloudModels] = useState<AvailableModel[]>([]);
  const [installed, setInstalled] = useState<string[]>([]);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const rootRef = useRef<HTMLDivElement>(null);

  const load = useCallback(async () => {
    try {
      const [nextRouting, nextLocal] = await Promise.all([
        getModelRouting(),
        getLocalModel(),
      ]);
      setRouting(nextRouting);
      setLocal(nextLocal);
      setError(null);
    } catch (cause) {
      setError(String(cause));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!open) return;
    void load();
    void listAvailableModels()
      .then(setCloudModels)
      .catch(() => setCloudModels([]));
    void listInstalledLocalModels()
      .then(setInstalled)
      .catch(() => setInstalled([]));
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    const onPointer = (event: PointerEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPointer);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPointer);
    };
  }, [open, load]);

  const mode: AccessMode = local?.mode ?? "cloud";
  const conversationLocal =
    mode === "local" ||
    (mode === "hybrid" && local?.workloads.conversation === "local");
  const conversationModel = conversationLocal
    ? (local?.conversation ?? "…")
    : (routing?.conversation ?? "…");

  async function apply(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await action();
      await load();
    } catch (cause) {
      setError(String(cause));
    } finally {
      setBusy(false);
    }
  }

  function switchAccess(nextMode: AccessMode) {
    if (!local || nextMode === mode) return;
    void apply(async () => {
      const workloads =
        nextMode === "hybrid"
          ? local.workloads
          : (Object.fromEntries(
              Object.keys(local.workloads).map((key) => [key, nextMode]),
            ) as LocalModelSettings["workloads"]);
      await setLocalModel({
        ...local,
        mode: nextMode,
        enabled: nextMode !== "cloud",
        workloads,
      });
    });
  }

  function switchConversationModel(model: string) {
    void apply(async () => {
      if (conversationLocal && local) {
        await setLocalModel({ ...local, conversation: model });
      } else if (routing) {
        await setModelRouting({ ...routing, conversation: model });
      }
    });
  }

  function switchReasoning(effort: ModelRouting["reasoningEffort"]) {
    if (!routing) return;
    void apply(async () => {
      await setModelRouting({ ...routing, reasoningEffort: effort });
    });
  }

  const cloudOptions = cloudModels.filter(
    (model) => model.free || routing?.allowPaid,
  );

  return (
    <div className="relative" ref={rootRef}>
      <Button
        variant="outline"
        size="sm"
        className="max-w-56 text-xs"
        aria-haspopup="dialog"
        aria-expanded={open}
        title="Switch access mode, chat model and reasoning — applies immediately"
        onClick={() => setOpen((value) => !value)}
      >
        {modeIcon(mode)}
        <span className="truncate">
          {modeLabel(mode)} · {conversationModel}
        </span>
        <ChevronDown size={12} className="shrink-0 opacity-60" />
      </Button>

      {open && (
        <div
          role="dialog"
          aria-label="Quick model switcher"
          className="card glass absolute top-full right-0 z-50 mt-2 w-80 space-y-3 p-3"
        >
          <div className="space-y-1.5">
            <p className={LABEL_CLASS}>Access</p>
            <div className="flex gap-1" role="group" aria-label="Access mode">
              {(["cloud", "hybrid", "local"] as const).map((option) => (
                <button
                  key={option}
                  type="button"
                  aria-pressed={mode === option}
                  disabled={busy || !local}
                  onClick={() => switchAccess(option)}
                  className={`flex flex-1 items-center justify-center gap-1.5 rounded-md border px-2 py-1.5 text-[11px] font-medium transition-colors disabled:opacity-50 ${
                    mode === option
                      ? "border-white/40 bg-white/10 text-white"
                      : "border-line text-muted hover:text-soft"
                  }`}
                >
                  {modeIcon(option)} {modeLabel(option)}
                </button>
              ))}
            </div>
            {mode === "hybrid" && (
              <p className="text-[10px] leading-relaxed text-muted/70">
                Hybrid picks the runtime per workload — tune it in Settings.
              </p>
            )}
          </div>

          <div className="space-y-1.5">
            <p className={LABEL_CLASS}>
              Chat model {conversationLocal ? "(local)" : "(cloud)"}
            </p>
            <select
              aria-label="Chat model"
              className={SELECT_CLASS}
              value={conversationModel}
              disabled={busy}
              onChange={(event) => switchConversationModel(event.target.value)}
            >
              <option value={conversationModel}>{conversationModel}</option>
              {conversationLocal
                ? installed
                    .filter((name) => name !== conversationModel)
                    .map((name) => (
                      <option key={name} value={name}>
                        {name}
                      </option>
                    ))
                : cloudOptions
                    .filter((model) => model.id !== conversationModel)
                    .map((model) => (
                      <option key={model.id} value={model.id}>
                        {model.name}
                        {model.free ? "" : " (paid)"}
                      </option>
                    ))}
            </select>
          </div>

          <div className="space-y-1.5">
            <p className={LABEL_CLASS}>Reasoning (cloud models)</p>
            <select
              aria-label="Reasoning effort"
              className={SELECT_CLASS}
              value={routing?.reasoningEffort ?? "medium"}
              disabled={busy || !routing}
              onChange={(event) =>
                switchReasoning(
                  event.target.value as ModelRouting["reasoningEffort"],
                )
              }
            >
              <option value="off">Off — answer directly</option>
              <option value="low">Low</option>
              <option value="medium">Medium</option>
              <option value="high">High</option>
            </select>
          </div>

          {conversationLocal && local && (
            <p className="text-[10px] break-all text-muted/70">
              Local server: {local.baseUrl}
            </p>
          )}
          {error && (
            <p className="text-[11px] leading-relaxed text-danger">{error}</p>
          )}

          <Button
            variant="ghost"
            size="sm"
            className="w-full text-[11px]"
            onClick={() => {
              setOpen(false);
              setPanel("settings");
            }}
          >
            All model settings →
          </Button>
        </div>
      )}
    </div>
  );
}
