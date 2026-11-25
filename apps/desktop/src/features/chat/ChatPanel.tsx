import { useState, type FormEvent } from "react";
import type { ChatResponse } from "@personal-agent/contracts";

import { Button } from "@/components/ui/button";
import { sendMessage } from "@/lib/bridge";

interface Entry {
  id: number;
  role: "user" | "assistant";
  text: string;
}

let nextEntryId = 0;

export function ChatPanel() {
  const [draft, setDraft] = useState("");
  const [entries, setEntries] = useState<Entry[]>([]);
  const [conversationId, setConversationId] = useState<string | undefined>();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const message = draft.trim();
    if (!message || busy) return;

    setDraft("");
    setError(null);
    setBusy(true);
    setEntries((current) => [
      ...current,
      { id: nextEntryId++, role: "user", text: message },
    ]);

    try {
      const response: ChatResponse = await sendMessage({ message, conversationId });
      setConversationId(response.conversationId);
      setEntries((current) => [
        ...current,
        { id: nextEntryId++, role: "assistant", text: response.reply },
      ]);
    } catch (cause) {
      setError(String(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="flex min-h-0 flex-1 flex-col" aria-label="Chat">
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-6 py-4">
        {entries.length === 0 && (
          <p className="mt-16 text-center text-sm text-white/40">
            Send a message to start a conversation.
          </p>
        )}
        {entries.map((entry) => (
          <article
            key={entry.id}
            data-testid={`chat-${entry.role}`}
            className={`max-w-[80%] rounded-lg px-4 py-2 text-sm ${
              entry.role === "user"
                ? "ml-auto bg-accent/20 text-white"
                : "bg-white/5 text-white/90"
            }`}
          >
            {entry.text}
          </article>
        ))}
        {error && (
          <p role="alert" className="rounded-lg bg-red-500/10 px-4 py-2 text-sm text-red-300">
            {error}
          </p>
        )}
      </div>

      <form onSubmit={submit} className="flex gap-2 border-t border-white/10 p-4">
        <input
          id="message"
          name="message"
          aria-label="Message"
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          placeholder="Type a message…"
          className="h-9 flex-1 rounded-md border border-white/15 bg-white/5 px-3 text-sm outline-none placeholder:text-white/30 focus:border-accent"
        />
        <Button type="submit" disabled={busy || draft.trim().length === 0}>
          {busy ? "Sending…" : "Send"}
        </Button>
      </form>
    </section>
  );
}
