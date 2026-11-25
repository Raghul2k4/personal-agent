import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { ShellStatus } from "@personal-agent/contracts";

import { Button } from "@/components/ui/button";

export default function App() {
  const [status, setStatus] = useState<ShellStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    invoke<ShellStatus>("get_status")
      .then(setStatus)
      .catch((cause: unknown) => setError(String(cause)));
  }, []);

  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-6 p-8">
      <section className="w-full max-w-md rounded-xl border border-white/10 bg-panel p-8 text-center shadow-2xl">
        <h1 className="text-2xl font-semibold tracking-tight">Companion</h1>
        <p className="mt-2 text-sm text-white/60">Companion starting…</p>

        {status && (
          <p className="mt-4 text-xs text-white/40" data-testid="shell-status">
            Native shell v{status.version} · mode: {status.mode} · bridge:{" "}
            {status.bridge}
          </p>
        )}
        {error && (
          <p role="alert" className="mt-4 text-xs text-red-400">
            {error}
          </p>
        )}

        <Button className="mt-6 w-full" type="button" disabled={!status}>
          Ready
        </Button>
      </section>
    </main>
  );
}
