import { useEffect, useMemo, useState } from "react";
import { GitBranch, Pencil, Search, Trash2 } from "lucide-react";
import type {
  MemoryProposalRecord,
  MemoryRecord,
} from "@personal-agent/contracts";

import { Button } from "@/components/ui/button";
import {
  approveMemoryProposal,
  deleteMemory,
  listMemories,
  listMemoryProposals,
  manageSleep,
  rejectMemoryProposal,
  subscribeChatEvents,
  supersedeMemory,
  updateMemory,
} from "@/lib/bridge";

export function MemoryPanel() {
  const [memories, setMemories] = useState<MemoryRecord[]>([]);
  const [proposals, setProposals] = useState<MemoryProposalRecord[]>([]);
  const [status, setStatus] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("all");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingMode, setEditingMode] = useState<"edit" | "supersede">("edit");
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function refresh() {
    try {
      const [list, pending] = await Promise.all([
        listMemories(),
        listMemoryProposals(),
      ]);
      setMemories(list);
      setProposals(pending);
      setError(null);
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

  const categories = useMemo(
    () => ["all", ...Array.from(new Set(memories.map((item) => item.category)))],
    [memories],
  );
  const visible = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return memories.filter(
      (item) =>
        (category === "all" || item.category === category) &&
        (!needle || item.content.toLowerCase().includes(needle)),
    );
  }, [memories, query, category]);

  async function save(id: string) {
    try {
      if (editingMode === "supersede") {
        await supersedeMemory(id, draft);
      } else {
        await updateMemory(id, draft);
      }
      setEditingId(null);
      await refresh();
    } catch (cause) {
      setError(String(cause));
    }
  }

  async function runManage() {
    try {
      const report = await manageSleep();
      setStatus(
        `Checked: ${report.weightsSettled} weights, ${report.consolidationProposals} consolidation, ${report.expiryProposals} expiry proposals.`,
      );
      await refresh();
    } catch (cause) {
      setError(String(cause));
    }
  }

  async function decideProposal(id: string, approve: boolean) {
    try {
      if (approve) await approveMemoryProposal(id);
      else await rejectMemoryProposal(id);
      await refresh();
    } catch (cause) {
      setError(String(cause));
    }
  }

  async function remove(id: string) {
    try {
      await deleteMemory(id);
      setConfirmId(null);
      await refresh();
    } catch (cause) {
      setError(String(cause));
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col" data-testid="memory-panel">
      <div className="shrink-0 space-y-2 border-b border-line/60 p-3">
        <div className="relative">
          <Search
            size={12}
            className="pointer-events-none absolute left-2.5 top-2.5 text-muted/60"
          />
          <input
            aria-label="Search memories"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search what it remembers…"
            className="h-8 w-full rounded-md border border-line bg-black pl-8 pr-2 text-[11px] outline-none placeholder:text-muted/40 focus:border-white/30"
          />
        </div>
        <div className="flex flex-wrap gap-1">
          {categories.map((item) => (
            <button
              key={item}
              type="button"
              onClick={() => setCategory(item)}
              className={`rounded-full border px-2 py-0.5 text-[10px] capitalize ${
                category === item
                  ? "border-white/30 bg-white/10 text-white"
                  : "border-line text-muted hover:text-white"
              }`}
            >
              {item}
            </button>
          ))}
        </div>
        <div className="flex items-center gap-2 rounded-md border border-line/60 bg-white/[0.02] p-1.5">
          <button
            type="button"
            aria-label="Run memory check"
            onClick={() => void runManage()}
            className="rounded border border-line px-2 py-1 text-[10px] text-muted hover:border-white/30 hover:text-white"
          >
            Run check
          </button>
          <span className="text-[10px] text-muted/60">
            {proposals.length} awaiting approval · nothing removed unattended
          </span>
        </div>
        {status && <p className="text-[10px] text-muted/60">{status}</p>}
        {proposals.length > 0 && (
          <div className="space-y-1.5 rounded-md border border-line/60 p-2">
            {proposals.map((proposal) => (
              <div key={proposal.id} className="flex items-start gap-2">
                <div className="min-w-0 flex-1">
                  <p className="text-[10px] capitalize text-white/80">
                    {proposal.kind} · {proposal.reason}
                  </p>
                  <p className="truncate text-[9px] text-muted/50">
                    keep {proposal.keepId.slice(0, 10)} · {proposal.duplicateIds.length} duplicate(s)
                  </p>
                </div>
                <button
                  type="button"
                  aria-label="Approve proposal"
                  onClick={() => void decideProposal(proposal.id, true)}
                  className="rounded border border-line px-1.5 py-0.5 text-[10px] text-white hover:border-white/30"
                >
                  Approve
                </button>
                <button
                  type="button"
                  aria-label="Reject proposal"
                  onClick={() => void decideProposal(proposal.id, false)}
                  className="rounded px-1.5 py-0.5 text-[10px] text-muted hover:text-white"
                >
                  Reject
                </button>
              </div>
            ))}
          </div>
        )}
        <p className="text-[10px] text-muted/50">
          {visible.length} of {memories.length} memories · stored locally, editable
        </p>
      </div>

      <div className="min-h-0 flex-1 space-y-2 overflow-y-auto p-3">
        {memories.length === 0 && (
          <p className="mt-8 text-center text-xs text-muted">
            No memories yet. Tell the assistant what you prefer.
          </p>
        )}
        {memories.length > 0 && visible.length === 0 && (
          <p className="mt-8 text-center text-xs text-muted">No matching memories.</p>
        )}
        {visible.map((memory) => (
          <div key={memory.id} className="rounded-lg border border-line/60 p-2.5">
            <div className="mb-1.5 flex items-center gap-2">
              <span className="rounded border border-line px-1.5 py-0.5 text-[9px] uppercase tracking-wide text-accent/80">
                {memory.category}
              </span>
              <span className="truncate text-[9px] text-muted/50">
                from {memory.source}
              </span>
              <span className="ml-auto text-[9px] text-muted/40">
                {memory.updatedAt.slice(0, 10)}
              </span>
            </div>
            {editingId === memory.id ? (
              <div className="space-y-1.5">
                <textarea
                  aria-label="Memory content"
                  rows={3}
                  value={draft}
                  onChange={(event) => setDraft(event.target.value)}
                  className="w-full resize-none rounded border border-line bg-black px-2 py-1.5 text-xs outline-none focus:border-white/30"
                />
                <div className="flex gap-1.5">
                  <Button size="xs" onClick={() => void save(memory.id)}>
                    {editingMode === "supersede" ? "Replace" : "Save"}
                  </Button>
                  <Button
                    size="xs"
                    variant="ghost"
                    onClick={() => setEditingId(null)}
                  >
                    Cancel
                  </Button>
                </div>
              </div>
            ) : (
              <>
                <p className="break-words text-xs leading-relaxed text-soft">
                  {memory.content}
                </p>
                <div className="mt-2 flex justify-end gap-1">
                  <button
                    type="button"
                    aria-label="Edit memory"
                    onClick={() => {
                      setEditingId(memory.id);
                      setEditingMode("edit");
                      setDraft(memory.content);
                    }}
                    className="rounded p-1 text-muted hover:bg-white/5 hover:text-white"
                  >
                    <Pencil size={12} />
                  </button>
                  <button
                    type="button"
                    aria-label="Replace with a reviewed memory"
                    title="Create a successor and archive this one"
                    onClick={() => {
                      setEditingId(memory.id);
                      setEditingMode("supersede");
                      setDraft(memory.content);
                    }}
                    className="rounded p-1 text-muted hover:bg-white/5 hover:text-white"
                  >
                    <GitBranch size={12} />
                  </button>
                  <button
                    type="button"
                    aria-label="Delete memory"
                    onClick={() => setConfirmId(memory.id)}
                    className="rounded p-1 text-muted hover:bg-danger/10 hover:text-danger"
                  >
                    <Trash2 size={12} />
                  </button>
                </div>
                {confirmId === memory.id && (
                  <div className="mt-2 flex items-center gap-2 rounded border border-danger/30 bg-danger/5 p-1.5">
                    <span className="text-[10px] text-danger">Delete this memory?</span>
                    <Button size="xs" variant="danger" onClick={() => void remove(memory.id)}>
                      Yes
                    </Button>
                    <Button size="xs" variant="ghost" onClick={() => setConfirmId(null)}>
                      No
                    </Button>
                  </div>
                )}
              </>
            )}
          </div>
        ))}
        {error && (
          <p role="alert" className="mt-3 break-words text-[10px] text-danger">
            {error}
          </p>
        )}
      </div>
    </div>
  );
}
