import { useEffect, useState } from "react";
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

export function AutomationPanel() {
  const [automations, setAutomations] = useState<AutomationRecord[]>([]);
  const [notifications, setNotifications] = useState<NotificationRecord[]>([]);
  const [name, setName] = useState("");
  const [triggerValue, setTriggerValue] = useState("60");
  const [actionValue, setActionValue] = useState("hello");
  const [error, setError] = useState<string | null>(null);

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

  async function add() {
    try {
      await createAutomation({
        name: name.trim() || "Automation",
        triggerKind: "interval",
        triggerValue,
        actionKind: "notify",
        actionValue,
      });
      setName("");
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

  return (
    <div className="min-h-0 flex-1 overflow-y-auto p-3" data-testid="automation-panel">
      <div className="space-y-1">
        <input
          aria-label="Automation name"
          value={name}
          onChange={(event) => setName(event.target.value)}
          placeholder="Name"
          className="w-full rounded border border-white/15 bg-white/5 px-2 py-1 text-xs outline-none"
        />
        <input
          aria-label="Interval seconds"
          value={triggerValue}
          onChange={(event) => setTriggerValue(event.target.value)}
          placeholder="Seconds"
          className="w-full rounded border border-white/15 bg-white/5 px-2 py-1 text-xs outline-none"
        />
        <input
          aria-label="Notification text"
          value={actionValue}
          onChange={(event) => setActionValue(event.target.value)}
          placeholder="Notification text"
          className="w-full rounded border border-white/15 bg-white/5 px-2 py-1 text-xs outline-none"
        />
        <Button size="sm" className="w-full" onClick={() => void add()}>
          Add interval automation
        </Button>
      </div>

      <h3 className="mb-1 mt-4 text-[11px] uppercase tracking-wide text-white/40">
        Automations
      </h3>
      {automations.length === 0 && (
        <p className="text-xs text-white/40">No automations configured.</p>
      )}
      <ul className="space-y-2">
        {automations.map((item) => (
          <li key={item.id} className="rounded-md border border-white/10 p-2 text-xs">
            <div className="flex items-center justify-between">
              <span className="text-white/80">{item.name}</span>
              <span className="text-[10px] text-white/40">
                {item.enabled ? item.status : "paused"}
              </span>
            </div>
            <div className="mt-1 flex gap-2">
              <button
                type="button"
                onClick={() => void toggle(item)}
                className="text-[10px] text-accent hover:underline"
              >
                {item.enabled ? "Pause" : "Resume"}
              </button>
              <button
                type="button"
                onClick={() => void runNow(item)}
                className="text-[10px] text-white/60 hover:underline"
              >
                Run now
              </button>
              <button
                type="button"
                onClick={() => void remove(item)}
                className="text-[10px] text-red-300/70 hover:text-red-300"
              >
                Delete
              </button>
            </div>
          </li>
        ))}
      </ul>

      <h3 className="mb-1 mt-4 text-[11px] uppercase tracking-wide text-white/40">
        Notifications
      </h3>
      {notifications.length === 0 && (
        <p className="text-xs text-white/40">No notifications yet.</p>
      )}
      <ul className="space-y-1">
        {notifications.map((notification) => (
          <li
            key={notification.id}
            className="flex items-start justify-between rounded-md border border-white/10 p-2 text-xs"
          >
            <div className="min-w-0">
              <span className="block text-[10px] text-accent/80">
                {notification.kind}
              </span>
              <span className="block truncate text-white/70">{notification.title}</span>
              <span className="block truncate text-[10px] text-white/40">
                {notification.body}
              </span>
            </div>
            <button
              type="button"
              aria-label="Dismiss notification"
              onClick={() => void deleteNotification(notification.id).then(refresh)}
              className="ml-2 text-[10px] text-white/40 hover:text-white"
            >
              ✕
            </button>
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
