import { useEffect, useState } from "react";
import { Plus } from "lucide-react";
import type { AutomationRecord, NotificationRecord } from "@personal-agent/contracts";
import { Button } from "@/components/ui/button";
import {
  createAutomation,
  deleteAutomation,
  deleteNotification,
  listAutomations,
  listNotifications,
  runAutomation,
  updateAutomation,
} from "@/lib/bridge";

// ── types ────────────────────────────────────────────────────────────────────

type TriggerKind = AutomationRecord["triggerKind"];
type ActionKind = AutomationRecord["actionKind"];

interface FormState {
  name: string;
  triggerKind: TriggerKind;
  triggerValue: string;
  actionKind: ActionKind;
  actionValue: string;
  toolName: string;
  toolArgs: string;
}

// ── helpers ──────────────────────────────────────────────────────────────────

const TRIGGER_LABELS: Record<TriggerKind, string> = {
  interval: "Every N seconds",
  once:     "Run once (after N seconds)",
  cron:     "Cron schedule",
  file:     "File changes",
  app:      "App launches",
};

const ACTION_LABELS: Record<ActionKind, string> = {
  notify:    "In-app + toast notification",
  os_notify: "Windows toast only",
  tool:      "Run a tool (open URL, app, command…)",
  prompt:    "Ask the AI",
};

const fieldClass =
  "w-full rounded-lg border border-line bg-black/40 px-3 py-2 text-xs text-soft outline-none placeholder:text-muted/50 focus:border-white/40";

const TOOL_PRESETS: { label: string; tool: string; args: Record<string, string> }[] = [
  { label: "Open YouTube",     tool: "open_url",           args: { target: "youtube" } },
  { label: "Open Gmail",       tool: "open_url",           args: { target: "gmail" } },
  { label: "Open GitHub",      tool: "open_url",           args: { target: "github" } },
  { label: "Open Reddit",      tool: "open_url",           args: { target: "reddit" } },
  { label: "Open Notepad",     tool: "launch_application", args: { app: "notepad" } },
  { label: "Open VS Code",     tool: "launch_application", args: { app: "vscode" } },
  { label: "Open Spotify",     tool: "launch_application", args: { app: "spotify" } },
  { label: "System status",    tool: "system_status",      args: {} },
];

function buildActionValue(actionKind: ActionKind, state: FormState): string {
  if (actionKind === "tool") {
    let args: Record<string, string> = {};
    try { args = JSON.parse(state.toolArgs || "{}"); } catch { args = {}; }
    return JSON.stringify({ tool: state.toolName, args });
  }
  return state.actionValue;
}

function triggerHint(kind: TriggerKind): string {
  switch (kind) {
    case "interval": return "Seconds between runs (e.g. 3600 = 1 hour)";
    case "once":     return "Seconds from now (e.g. 300 = 5 minutes)";
    case "cron":     return "Cron expression (e.g. 0 9 * * * = 9 AM daily)";
    case "file":     return "Glob pattern (e.g. C:\\Users\\me\\Downloads\\*.pdf)";
    case "app":      return "Process name (e.g. chrome.exe)";
  }
}

function triggerDefault(kind: TriggerKind): string {
  switch (kind) {
    case "interval": return "3600";
    case "once":     return "10";
    case "cron":     return "0 9 * * *";
    case "file":     return "C:\\Users\\me\\Downloads\\*";
    case "app":      return "chrome.exe";
  }
}

function describeTrigger(item: AutomationRecord): string {
  switch (item.triggerKind) {
    case "interval": return `every ${item.triggerValue}s`;
    case "once":     return "once";
    case "cron":     return item.triggerValue;
    case "file":     return `file: ${item.triggerValue}`;
    case "app":      return `app: ${item.triggerValue}`;
    default:         return item.triggerValue;
  }
}

function describeAction(item: AutomationRecord): string {
  if (item.actionKind === "tool") {
    try {
      const p = JSON.parse(item.actionValue);
      return `tool:${p.tool}`;
    } catch { return "tool"; }
  }
  if (item.actionKind === "prompt") return `AI: ${item.actionValue.slice(0, 40)}…`;
  return item.actionValue.slice(0, 50);
}

// ── component ────────────────────────────────────────────────────────────────

const EMPTY: FormState = {
  name: "",
  triggerKind: "interval",
  triggerValue: "3600",
  actionKind: "notify",
  actionValue: "",
  toolName: "open_url",
  toolArgs: '{"target":"youtube"}',
};

export function AutomationPanel() {
  const [automations, setAutomations]   = useState<AutomationRecord[]>([]);
  const [notifications, setNotifications] = useState<NotificationRecord[]>([]);
  const [form, setForm]                 = useState<FormState>(EMPTY);
  const [error, setError]               = useState<string | null>(null);
  const [adding, setAdding]             = useState(false);

  async function refresh() {
    try {
      setAutomations(await listAutomations());
      setNotifications(await listNotifications());
    } catch (cause) {
      setError(String(cause));
    }
  }

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 3000);
    return () => window.clearInterval(timer);
  }, []);

  function set<K extends keyof FormState>(key: K, value: FormState[K]) {
    setForm((prev) => ({ ...prev, [key]: value }));
  }

  function onTriggerKindChange(kind: TriggerKind) {
    setForm((prev) => ({
      ...prev,
      triggerKind: kind,
      triggerValue: triggerDefault(kind),
    }));
  }

  function applyPreset(idx: number) {
    const p = TOOL_PRESETS[idx];
    if (!p) return;
    setForm((prev) => ({
      ...prev,
      toolName: p.tool,
      toolArgs: JSON.stringify(p.args, null, 0),
    }));
  }

  async function add() {
    setError(null);
    try {
      await createAutomation({
        name:         form.name.trim() || "Automation",
        triggerKind:  form.triggerKind,
        triggerValue: form.triggerValue,
        actionKind:   form.actionKind,
        actionValue:  buildActionValue(form.actionKind, form),
      });
      setForm(EMPTY);
      await refresh();
    } catch (cause) {
      setError(String(cause));
    }
  }

  async function toggle(item: AutomationRecord) {
    try {
      await updateAutomation(item.id, { enabled: !item.enabled });
      await refresh();
    } catch (cause) {
      setError(String(cause));
    }
  }

  async function runNow(item: AutomationRecord) {
    try {
      await runAutomation(item.id);
      await refresh();
    } catch (cause) {
      setError(String(cause));
    }
  }

  async function remove(item: AutomationRecord) {
    try {
      await deleteAutomation(item.id);
      await refresh();
    } catch (cause) {
      setError(String(cause));
    }
  }

  // ── render ────────────────────────────────────────────────────────────────

  return (
    <div className="min-h-0 flex-1 overflow-y-auto p-3" data-testid="automation-panel">

      {/* ── Add automation ── */}
      <Button
        type="button"
        variant={adding ? "subtle" : "outline"}
        size="sm"
        className="mb-3 w-full text-xs"
        onClick={() => setAdding((v) => !v)}
      >
        {adding ? "Cancel" : <><Plus size={14} /> New automation</>}
      </Button>
      {!adding && (
        <p className="mb-4 text-[11px] leading-relaxed text-muted/60">
          Automations run a task on a schedule or when something changes. Everything
          stays on this computer and can be paused at any time.
        </p>
      )}

      {adding && (
        <div className="mb-4 space-y-2 rounded-md border border-line/60 p-3">

          {/* name */}
          <input
            aria-label="Automation name"
            value={form.name}
            onChange={(e) => set("name", e.target.value)}
            placeholder="Name (e.g. Morning brief)"
            className={fieldClass}
          />

          {/* ── trigger ── */}
          <p className="text-[11px] font-semibold tracking-wide text-white/70">When should it run?</p>
          <select
            aria-label="Trigger kind"
            value={form.triggerKind}
            onChange={(e) => onTriggerKindChange(e.target.value as TriggerKind)}
            className={fieldClass}
          >
            {(Object.keys(TRIGGER_LABELS) as TriggerKind[]).map((k) => (
              <option key={k} value={k}>{TRIGGER_LABELS[k]}</option>
            ))}
          </select>
          <input
            aria-label="Trigger value"
            value={form.triggerValue}
            onChange={(e) => set("triggerValue", e.target.value)}
            placeholder={triggerHint(form.triggerKind)}
            className={fieldClass}
          />
          <p className="text-[11px] text-muted/70">{triggerHint(form.triggerKind)}</p>

          {/* ── action ── */}
          <p className="text-[11px] font-semibold tracking-wide text-white/70">What should it do?</p>
          <select
            aria-label="Action kind"
            value={form.actionKind}
            onChange={(e) => set("actionKind", e.target.value as ActionKind)}
            className={fieldClass}
          >
            {(Object.keys(ACTION_LABELS) as ActionKind[]).map((k) => (
              <option key={k} value={k}>{ACTION_LABELS[k]}</option>
            ))}
          </select>

          {/* action-specific inputs */}
          {(form.actionKind === "notify" || form.actionKind === "os_notify") && (
            <input
              aria-label="Notification text"
              value={form.actionValue}
              onChange={(e) => set("actionValue", e.target.value)}
              placeholder="Notification message…"
              className={fieldClass}
            />
          )}

          {form.actionKind === "prompt" && (
            <textarea
              aria-label="AI prompt"
              value={form.actionValue}
              onChange={(e) => set("actionValue", e.target.value)}
              placeholder="What should the AI do? (e.g. Summarise my emails)"
              rows={3}
              className={fieldClass}
            />
          )}

          {form.actionKind === "tool" && (
            <div className="space-y-1">
              {/* quick presets */}
              <p className="text-[11px] text-muted">Quick presets</p>
              <div className="flex flex-wrap gap-1">
                {TOOL_PRESETS.map((p, i) => (
                  <button
                    key={i}
                    type="button"
                    onClick={() => applyPreset(i)}
                    className="rounded bg-white/[0.06] px-2 py-0.5 text-[11px] text-soft hover:bg-white/10"
                  >
                    {p.label}
                  </button>
                ))}
              </div>
              {/* tool name */}
              <input
                aria-label="Tool name"
                value={form.toolName}
                onChange={(e) => set("toolName", e.target.value)}
                placeholder="Tool name (e.g. open_url)"
                className={fieldClass}
              />
              {/* tool args */}
              <textarea
                aria-label="Tool arguments JSON"
                value={form.toolArgs}
                onChange={(e) => set("toolArgs", e.target.value)}
                placeholder={'{"target":"youtube"}'}
                rows={2}
                className={`${fieldClass} font-mono`}
              />
              <p className="text-[11px] text-muted">
                Available tools: open_url, launch_application, run_terminal, system_status, search_files
              </p>
            </div>
          )}

          <Button size="sm" className="w-full" onClick={() => void add()}>
            Save automation
          </Button>
        </div>
      )}

      {/* ── Automations list ── */}
      <h3 className="mb-1 text-[11px] uppercase tracking-wide text-muted">
        Automations
      </h3>
      {automations.length === 0 && (
        <p className="rounded-lg border border-dashed border-line/70 p-3 text-xs leading-relaxed text-muted/60">
          No automations yet. Use “New automation” above to create one.
        </p>
      )}
      <ul className="space-y-2">
        {automations.map((item) => (
          <li key={item.id} className="rounded-md border border-line/60 p-2 text-xs">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <span className="block truncate font-medium text-soft">{item.name}</span>
                <span className="block text-[11px] text-muted">
                  {describeTrigger(item)} → {describeAction(item)}
                </span>
              </div>
              <span className={`shrink-0 text-[11px] ${
                item.enabled ? "text-green-400/70" : "text-muted"
              }`}>
                {item.enabled ? item.status : "paused"}
              </span>
            </div>
            <div className="mt-1.5 flex gap-2">
              <button
                type="button"
                onClick={() => void toggle(item)}
                className="text-[11px] text-accent hover:underline"
              >
                {item.enabled ? "Pause" : "Resume"}
              </button>
              <button
                type="button"
                onClick={() => void runNow(item)}
                className="text-[11px] text-muted hover:underline"
              >
                Run now
              </button>
              <button
                type="button"
                onClick={() => void remove(item)}
                className="text-[11px] text-danger/70 hover:text-danger"
              >
                Delete
              </button>
            </div>
          </li>
        ))}
      </ul>

      {/* ── Notifications ── */}
      <h3 className="mb-1 mt-4 text-[11px] uppercase tracking-wide text-muted">
        Recent notifications
      </h3>
      {notifications.length === 0 && (
        <p className="text-xs text-muted">No notifications yet.</p>
      )}
      <ul className="space-y-1">
        {notifications.map((n) => (
          <li
            key={n.id}
            className="flex items-start justify-between rounded-md border border-line/60 p-2 text-xs"
          >
            <div className="min-w-0">
              <span className="block text-[11px] text-accent/80">{n.kind}</span>
              <span className="block truncate text-soft">{n.title}</span>
              <span className="block truncate text-[11px] text-muted">{n.body}</span>
            </div>
            <button
              type="button"
              aria-label="Dismiss"
              onClick={() => void deleteNotification(n.id).then(refresh)}
              className="ml-2 shrink-0 text-[11px] text-muted hover:text-white"
            >
              ✕
            </button>
          </li>
        ))}
      </ul>

      {error && (
        <p role="alert" className="mt-3 text-[11px] text-danger">{error}</p>
      )}
    </div>
  );
}
