import { useEffect, useState } from "react";
import type { MobileDeviceSummary } from "@personal-agent/contracts";

import { Button } from "@/components/ui/button";
import { getPairCode, listMobileDevices } from "@/lib/bridge";

export function MobilePanel() {
  const [code, setCode] = useState<string | null>(null);
  const [devices, setDevices] = useState<MobileDeviceSummary[]>([]);
  const [error, setError] = useState<string | null>(null);

  async function refresh() {
    try {
      const pairing = await getPairCode();
      setCode(pairing.code);
      setDevices(await listMobileDevices());
    } catch (cause) {
      setError(String(cause));
    }
  }

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 4000);
    return () => window.clearInterval(timer);
  }, []);

  return (
    <div className="min-h-0 flex-1 overflow-y-auto p-3" data-testid="mobile-panel">
      <h3 className="mb-2 text-[11px] uppercase tracking-wide text-white/40">
        Pairing code
      </h3>
      <div className="rounded-md border border-accent/30 bg-accent/10 p-3 text-center">
        <p className="font-mono text-xl tracking-[0.3em] text-white">
          {code ?? "···"}
        </p>
        <Button size="sm" variant="ghost" className="mt-2" onClick={() => void refresh()}>
          Refresh
        </Button>
      </div>
      <p className="mt-2 text-[10px] leading-relaxed text-white/40">
        Enter this code in the Flutter mobile app. Codes rotate after each successful
        pairing and expire after 15 minutes. The relay is local-only — no port forwarding.
      </p>

      <h3 className="mb-1 mt-4 text-[11px] uppercase tracking-wide text-white/40">
        Paired devices
      </h3>
      {devices.length === 0 && (
        <p className="text-xs text-white/40">No devices paired yet.</p>
      )}
      <ul className="space-y-1">
        {devices.map((device) => (
          <li key={device.id} className="rounded-md border border-white/10 p-2 text-xs">
            <span className="text-white/80">{device.name}</span>
            <span className="block text-[10px] text-white/40">
              paired {device.pairedAt.slice(0, 16).replace("T", " ")}
            </span>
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
