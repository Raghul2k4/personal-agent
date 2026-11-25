import { useEffect, useState } from "react";
import type { MonitoringSettings } from "@personal-agent/contracts";

import { getMonitoring, setMonitoring } from "@/lib/bridge";

const METRICS: Array<{
  key: keyof MonitoringSettings;
  label: string;
  note: string;
}> = [
  { key: "cpu", label: "CPU", note: "Processor utilisation" },
  { key: "memory", label: "Memory", note: "RAM usage" },
  { key: "disk", label: "Disk", note: "Storage usage" },
  { key: "battery", label: "Battery", note: "Charge level" },
  { key: "network", label: "Network", note: "Bytes sent / received" },
];

export function SystemPanel() {
  const [settings, setSettings] = useState<MonitoringSettings | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getMonitoring()
      .then(setSettings)
      .catch((cause: unknown) => setError(String(cause)));
  }, []);

  async function toggle(key: keyof MonitoringSettings, enabled: boolean) {
    try {
      setSettings(await setMonitoring(key, enabled));
    } catch (cause) {
      setError(String(cause));
    }
  }

  return (
    <div className="min-h-0 flex-1 overflow-y-auto p-3" data-testid="system-panel">
      <p className="mb-3 text-[11px] leading-relaxed text-white/40">
        Nothing is collected in the background. Metrics are read only when you ask
        the assistant about your system.
      </p>
      <ul className="space-y-2">
        {METRICS.map((metric) => (
          <li
            key={metric.key}
            className="flex items-center justify-between rounded-md border border-white/10 p-2"
          >
            <label htmlFor={`monitor-${metric.key}`} className="cursor-pointer">
              <span className="block text-xs text-white/80">{metric.label}</span>
              <span className="block text-[10px] text-white/40">{metric.note}</span>
            </label>
            <input
              id={`monitor-${metric.key}`}
              type="checkbox"
              checked={settings?.[metric.key] ?? false}
              onChange={(event) => void toggle(metric.key, event.target.checked)}
              className="h-4 w-4 accent-[var(--color-accent)]"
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
