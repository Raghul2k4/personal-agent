import { useEffect, useState } from "react";
import type { ShellStatus } from "@personal-agent/contracts";

import { ChatPanel } from "@/features/chat/ChatPanel";
import { getShellStatus } from "@/lib/bridge";

export default function App() {
  const [status, setStatus] = useState<ShellStatus | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);

  useEffect(() => {
    getShellStatus()
      .then(setStatus)
      .catch((cause: unknown) => setStatusError(String(cause)));
  }, []);

  return (
    <main className="flex h-screen flex-col">
      <header className="flex items-center justify-between border-b border-white/10 px-6 py-3">
        <h1 className="text-sm font-semibold tracking-wide">Companion</h1>
        <p className="text-xs text-white/40" data-testid="shell-status">
          {status
            ? `native v${status.version} · bridge: ${status.bridge}`
            : (statusError ?? "starting…")}
        </p>
      </header>
      <ChatPanel />
    </main>
  );
}
