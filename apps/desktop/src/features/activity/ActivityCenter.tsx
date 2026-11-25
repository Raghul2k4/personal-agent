import { useEffect, useState } from "react";
import type { TaskDetail, TaskStatus, TaskSummary } from "@personal-agent/contracts";

import { Button } from "@/components/ui/button";
import { cancelTask, getTask, listTasks } from "@/lib/bridge";

const statusColor: Record<TaskStatus, string> = {
  pending: "text-white/40",
  running: "text-amber-300",
  succeeded: "text-emerald-300",
  failed: "text-red-300",
  cancelled: "text-white/40",
};

export function ActivityCenter() {
  const [tasks, setTasks] = useState<TaskSummary[]>([]);
  const [selected, setSelected] = useState<TaskDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let disposed = false;
    const refresh = async () => {
      try {
        const list = await listTasks();
        if (!disposed) setTasks(list);
      } catch (cause) {
        if (!disposed) setError(String(cause));
      }
    };
    void refresh();
    const timer = window.setInterval(() => void refresh(), 2000);
    return () => {
      disposed = true;
      window.clearInterval(timer);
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
    const timer = window.setInterval(() => void refresh(), 1000);
    return () => {
      disposed = true;
      window.clearInterval(timer);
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

  return (
    <aside className="flex w-64 shrink-0 flex-col border-l border-white/10" aria-label="Activity Center">
      <header className="border-b border-white/10 px-3 py-3">
        <h2 className="text-xs font-semibold tracking-wide">Activity</h2>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto p-3">
        {tasks.length === 0 && (
          <p className="mt-8 text-center text-xs text-white/40">No tasks yet.</p>
        )}
        <ul className="space-y-1">
          {tasks.map((task) => (
            <li key={task.id}>
              <button
                type="button"
                onClick={() => void openTask(task.id)}
                className={`w-full rounded-md px-2 py-2 text-left text-xs ${
                  task.id === selectedId ? "bg-white/10" : "hover:bg-white/5"
                }`}
              >
                <span className="block truncate text-white/80">{task.description}</span>
                <span className={`block text-[10px] ${statusColor[task.status]}`}>
                  {task.status}
                </span>
              </button>
            </li>
          ))}
        </ul>

        {selected && (
          <section className="mt-4 border-t border-white/10 pt-3" data-testid="task-steps">
            <h3 className="mb-2 text-xs font-medium text-white/70">Steps</h3>
            <ol className="space-y-2">
              {selected.steps.map((step) => (
                <li key={step.id} className="text-xs">
                  <span className={statusColor[step.status]}>●</span>{" "}
                  <span className="text-white/70">{step.title}</span>
                  <span className={`ml-1 text-[10px] ${statusColor[step.status]}`}>
                    {step.status}
                  </span>
                  {step.detail && (
                    <p className="ml-4 truncate text-[10px] text-white/40">
                      {step.detail}
                    </p>
                  )}
                </li>
              ))}
            </ol>
            {(selected.status === "running" || selected.status === "pending") && (
              <Button
                size="sm"
                variant="outline"
                className="mt-3 w-full"
                onClick={() => void stopTask(selected.id)}
              >
                Cancel task
              </Button>
            )}
          </section>
        )}
        {error && (
          <p role="alert" className="mt-3 text-[10px] text-red-300">
            {error}
          </p>
        )}
      </div>
    </aside>
  );
}
