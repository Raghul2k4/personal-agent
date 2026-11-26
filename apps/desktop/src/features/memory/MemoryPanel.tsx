import { useEffect, useState } from "react";
import type { MemoryRecord } from "@personal-agent/contracts";

import { Button } from "@/components/ui/button";
import {
  deleteMemory,
  listMemories,
  subscribeChatEvents,
  updateMemory,
} from "@/lib/bridge";

export function MemoryPanel() {
  const [memories, setMemories] = useState<MemoryRecord[]>([]);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function refresh() {
    try {
      setMemories(await listMemories());
    } catch (cause) {
      setError(String(cause));
    }
  }

  useEffect(() => {
    let disposed = false;
    void refresh();
    let unsubscribe: (() => void) | undefined;
    subscribeChatEvents((event) => {
      if (event.type === "memory-saved" && !disposed) void refresh();
    })
      .then((stop) => {
        if (disposed) stop();
        else unsubscribe = stop;
      })
      .catch(() => {
        // Browser preview without Tauri: refreshed manually or on next mount.
      });
    return () => {
      disposed = true;
      unsubscribe?.();
    };
  }, []);

  async function save(id: string) {
    try {
      await updateMemory(id, draft);
      setEditingId(null);
      await refresh();
    } catch (cause) {
      setError(String(cause));
    }
  }

  async function remove(id: string) {
    try {
      await deleteMemory(id);
      await refresh();
    } catch (cause) {
      setError(String(cause));
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col" data-testid="memory-panel">
      <div className="min-h-0 flex-1 overflow-y-auto p-3">
        {memories.length === 0 && (
          <p className="mt-8 text-center text-xs text-muted">
            No memories yet. Tell the assistant what you prefer.
          </p>
        )}
        <ul className="space-y-2">
          {memories.map((memory) => (
            <li
              key={memory.id}
              className="rounded-md border border-line/60 p-2 text-xs"
            >
              <div className="mb-1 flex items-center justify-between">
                <span className="text-[10px] uppercase tracking-wide text-accent/80">
                  {memory.category}
                </span>
                <div className="flex gap-1">
                  <button
                    type="button"
                    onClick={() => {
                      setEditingId(memory.id);
                      setDraft(memory.content);
                    }}
                    className="text-[10px] text-muted hover:text-white"
                  >
                    Edit
                  </button>
                  <button
                    type="button"
                    onClick={() => void remove(memory.id)}
                    className="text-[10px] text-danger/70 hover:text-danger"
                  >
                    Delete
                  </button>
                </div>
              </div>
              {editingId === memory.id ? (
                <div className="space-y-1">
                  <input
                    aria-label="Memory content"
                    value={draft}
                    onChange={(event) => setDraft(event.target.value)}
                    className="w-full rounded border border-white/15 bg-white/[0.04] px-2 py-1 text-xs outline-none"
                  />
                  <Button size="sm" onClick={() => void save(memory.id)}>
                    Save
                  </Button>
                </div>
              ) : (
                <p className="break-words text-soft">{memory.content}</p>
              )}
            </li>
          ))}
        </ul>
        {error && (
          <p role="alert" className="mt-3 text-[10px] text-danger">
            {error}
          </p>
        )}
      </div>
    </div>
  );
}
