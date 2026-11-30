import { useEffect, useMemo, useState } from "react";
import { Check, RotateCcw, Search, Square, X } from "lucide-react";
import type { TaskDetail, TaskStatus, TaskSummary } from "@personal-agent/contracts";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  cancelTask,
  getTask,
  listTasks,
  resumeTask,
  subscribeChatEvents,
} from "@/lib/bridge";

type Filter = "all" | "active" | "failed" | "done";

const FILTERS: { id: Filter; label: string }[] = [
  { id: "all", label: "All" },
  { id: "active", label: "Active" },
  { id: "failed", label: "Failed" },
  { id: "done", label: "Done" },
];

const statusTone: Record<TaskStatus, "neutral" | "accent" | "success" | "warning" | "danger"> = {
  pending: "neutral",
  running: "warning",
  succeeded: "success",
  failed: "danger",
  cancelled: "neutral",
};

function shortDate(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const today = new Date();
  return date.toDateString() === today.toDateString()
    ? date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : date.toLocaleDateString([], { month: "short", day: "numeric" });
}

function statusMark(status: TaskStatus): string {
  if (status === "succeeded") return "✓";
  if (status === "failed") return "✕";
  if (status === "running" || status === "pending") return "●";
  return "–";
}

export function ActivityCenter() {
  const [tasks, setTasks] = useState<TaskSummary[]>([]);
  const [selected, setSelected] = useState<TaskDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const [query, setQuery] = useState("");
  const [runtimeFeed, setRuntimeFeed] = useState<string[]>([]);

  useEffect(() => {
    let disposed = false;
    const refresh = async () => {
      try {
        const list = await listTasks();
        if (!disposed) {
          setTasks(list);
          setError(null);
        }
      } catch (cause) {
        if (!disposed) setError(String(cause));
      }
    };
    void refresh();
    let unsubscribe: (() => void) | undefined;
    subscribeChatEvents((event) => {
      if (event.type === "runtime-fallback") {
        const line = `${event.from} → ${event.to} for this request: ${event.reason.slice(0, 90)}`;
        setRuntimeFeed((current) => [line, ...current].slice(0, 8));
      }
      if (
        event.type === "task-started" ||
        event.type === "task-step" ||
        event.type === "task-finished" ||
        event.type === "task-cancelled"
      ) {
        void refresh();
      }
    })
      .then((stop) => {
        if (disposed) stop();
        else unsubscribe = stop;
      })
      .catch(() => undefined);
    return () => {
      disposed = true;
      unsubscribe?.();
    };
  }, []);

  const selectedId = selected?.id;
  useEffect(() => {
    if (!selectedId) return;
    let disposed = false;
    const refresh = async () => {
      try {
        const detail = await getTask(selectedId);
        if (!disposed) setSelected(detail);
      } catch {
        // A transient bridge error is not worth flashing in the activity panel.
      }
    };
    void refresh();
    let unsubscribe: (() => void) | undefined;
    subscribeChatEvents((event) => {
      if (
        "taskId" in event &&
        event.taskId === selectedId &&
        (event.type === "task-step" || event.type === "task-finished")
      ) {
        void refresh();
      }
    })
      .then((stop) => {
        if (disposed) stop();
        else unsubscribe = stop;
      })
      .catch(() => undefined);
    return () => {
      disposed = true;
      unsubscribe?.();
    };
  }, [selectedId]);

  async function openTask(id: string) {
    try {
      setSelected(await getTask(id));
    } catch (cause) {
      setError(String(cause));
    }
  }

  async function stopTask(id: string) {
    try {
      await cancelTask(id);
      setSelected(await getTask(id));
      setTasks(await listTasks());
    } catch (cause) {
      setError(String(cause));
    }
  }

  async function restartTask(id: string) {
    try {
      await resumeTask(id);
      setSelected(await getTask(id));
      setTasks(await listTasks());
    } catch (cause) {
      setError(String(cause));
    }
  }

  const visibleTasks = useMemo(() => {
    const term = query.trim().toLowerCase();
    return tasks
      .filter((task) => {
        if (filter === "active") return task.status === "running" || task.status === "pending";
        if (filter === "failed") return task.status === "failed";
        if (filter === "done") return task.status === "succeeded" || task.status === "cancelled";
        return true;
      })
      .filter((task) => !term || task.description.toLowerCase().includes(term))
      .reverse();
  }, [tasks, filter, query]);

  return (
    <section className="flex min-h-0 flex-1 flex-col" aria-label="Activity Center">
      <div className="shrink-0 space-y-2 border-b border-line/60 p-3">
        <div className="relative">
          <Search size={13} className="absolute top-1/2 left-2.5 -translate-y-1/2 text-muted" />
          <input
            type="search"
            aria-label="Search tasks"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search tasks…"
            className="h-9 w-full rounded-lg border border-line bg-black/40 pr-2 pl-8 text-xs outline-none placeholder:text-muted/50 focus:border-white/30"
          />
        </div>
        <div className="flex gap-1" role="group" aria-label="Filter tasks">
          {FILTERS.map((item) => (
            <button
              key={item.id}
              type="button"
              aria-pressed={filter === item.id}
              onClick={() => setFilter(item.id)}
              className={`flex-1 rounded-md px-2 py-1.5 text-[11px] transition-colors ${
                filter === item.id
                  ? "bg-white/10 text-white"
                  : "text-muted hover:bg-white/5 hover:text-soft"
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>
        {runtimeFeed.length > 0 && (
          <div className="space-y-1 rounded-md border border-line/60 p-2">
            <p className="text-[10px] tracking-wide text-muted/60 uppercase">Runtime switches</p>
            {runtimeFeed.map((line, index) => (
              <p key={`${index}-${line}`} className="text-[10px] leading-snug text-white/60">
                {line}
              </p>
            ))}
          </div>
        )}
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto p-3">
        {visibleTasks.length === 0 && (
          <div className="mt-8 text-center text-xs leading-relaxed text-muted/60">
            <p>{query || filter !== "all" ? "No tasks match this view." : "No tasks yet."}</p>
            <p className="mt-1 text-muted/40">
              Tasks appear here when you ask the agent to do something.
            </p>
          </div>
        )}
        <ul className="space-y-2">
          {visibleTasks.map((task) => (
            <li key={task.id}>
              <button
                type="button"
                onClick={() => void openTask(task.id)}
                className={`w-full rounded-lg border px-3 py-2.5 text-left transition-colors ${
                  task.id === selectedId
                    ? "border-white/25 bg-white/[0.08]"
                    : "border-line/60 hover:border-white/20 hover:bg-white/[0.04]"
                }`}
              >
                <span className="block text-xs leading-snug text-white/85">
                  {task.description}
                </span>
                <span className="mt-1.5 flex items-center gap-2">
                  <Badge tone={statusTone[task.status]} className="text-[10px]">
                    {statusMark(task.status)} {task.status}
                  </Badge>
                  <span className="text-[10px] text-muted/50">{shortDate(task.updatedAt)}</span>
                  <span className="ml-auto text-[10px] text-muted/40">{task.mode}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>

        {selected && (
          <section className="mt-4 border-t border-line/60 pt-4" data-testid="task-steps">
            <div className="flex items-start gap-2">
              <div className="min-w-0 flex-1">
                <p className="text-[10px] tracking-wide text-muted/60 uppercase">Selected task</p>
                <h3 className="mt-1 text-sm leading-snug text-white">{selected.description}</h3>
              </div>
              <button
                type="button"
                aria-label="Close task details"
                onClick={() => setSelected(null)}
                className="rounded p-1 text-muted hover:text-white"
              >
                <X size={14} />
              </button>
            </div>
            <div className="mt-2 flex items-center gap-2">
              <Badge tone={statusTone[selected.status]} className="text-[10px]">
                {statusMark(selected.status)} {selected.status}
              </Badge>
              <span className="text-[10px] text-muted/50">Started {shortDate(selected.createdAt)}</span>
            </div>

            {selected.result && (
              <div className="mt-3 rounded-lg border border-line/60 bg-white/[0.02] p-2.5">
                <p className="text-[10px] tracking-wide text-muted/60 uppercase">Result</p>
                <p className="mt-1 text-xs leading-relaxed text-white/75">{selected.result}</p>
              </div>
            )}

            <div className="mt-4">
              <p className="text-[10px] tracking-wide text-muted/60 uppercase">
                Steps · {selected.steps.length}
              </p>
              {selected.steps.length === 0 ? (
                <p className="mt-2 text-xs text-muted/50">No steps recorded for this task.</p>
              ) : (
                <ol className="mt-2 space-y-3 border-l border-line/70 pl-3">
                  {selected.steps.map((step) => (
                    <li key={step.id} className="relative text-xs">
                      <span
                        className={`absolute -left-[19px] top-0.5 grid h-4 w-4 place-items-center rounded-full border border-line bg-black text-[9px] ${
                          step.status === "succeeded"
                            ? "text-success"
                            : step.status === "failed"
                              ? "text-danger"
                              : "text-muted"
                        }`}
                      >
                        {statusMark(step.status)}
                      </span>
                      <div className="flex items-baseline gap-2">
                        <span className="text-white/80">{step.title}</span>
                        <span className="text-[10px] text-muted/50">{step.status}</span>
                      </div>
                      {step.detail && (
                        <p className="mt-1 break-words text-[11px] leading-relaxed text-muted/60">
                          {step.detail}
                        </p>
                      )}
                    </li>
                  ))}
                </ol>
              )}
            </div>

            {(selected.status === "running" || selected.status === "pending") && (
              <Button size="sm" variant="outline" className="mt-4 w-full" onClick={() => void stopTask(selected.id)}>
                <Square size={12} /> Cancel task
              </Button>
            )}
            {selected.status === "failed" && (
              <div className="mt-4 space-y-2">
                <Button size="sm" className="w-full" onClick={() => void restartTask(selected.id)}>
                  <RotateCcw size={13} /> Resume from last checkpoint
                </Button>
                <p className="text-center text-[10px] text-muted/50">
                  Completed steps are skipped. Only unfinished work runs again.
                </p>
              </div>
            )}
            {selected.status === "succeeded" && (
              <p className="mt-4 flex items-center justify-center gap-1.5 text-[11px] text-success">
                <Check size={12} /> Verified complete
              </p>
            )}
          </section>
        )}

        {error && (
          <p role="alert" className="mt-3 text-xs break-words text-danger">
            {error}
          </p>
        )}
      </div>
    </section>
  );
}
