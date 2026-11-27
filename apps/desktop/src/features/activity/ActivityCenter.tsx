import { useEffect, useState } from "react";
import type { TaskDetail, TaskStatus, TaskSummary } from "@personal-agent/contracts";

import { Button } from "@/components/ui/button";
import {
  cancelTask,
  getTask,
  listTasks,
  resumeTask,
  subscribeChatEvents,
} from "@/lib/bridge";

const statusColor: Record<TaskStatus, string> = {
  pending: "text-muted",
  running: "text-warning",
  succeeded: "text-success",
  failed: "text-danger",
  cancelled: "text-muted",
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

  return (
    <section className="flex min-h-0 flex-1 flex-col" aria-label="Activity Center">
      <div className="min-h-0 flex-1 overflow-y-auto p-3">
        {tasks.length === 0 && (
          <p className="mt-8 text-center text-xs text-muted">No tasks yet.</p>
        )}
        <ul className="space-y-1">
          {tasks.map((task) => (
            <li key={task.id}>
              <button
                type="button"
                onClick={() => void openTask(task.id)}
                className={`w-full rounded-md px-2 py-2 text-left text-xs ${
                  task.id === selectedId ? "bg-white/10" : "hover:bg-white/[0.06]"
                }`}
              >
                <span className="block truncate text-soft">{task.description}</span>
                <span className={`block text-[10px] ${statusColor[task.status]}`}>
                  {task.status}
                </span>
              </button>
            </li>
          ))}
        </ul>

        {selected && (
          <section className="mt-4 border-t border-line/60 pt-3" data-testid="task-steps">
            <h3 className="mb-2 text-xs font-medium text-soft">Steps</h3>
            <ol className="space-y-2">
              {selected.steps.map((step) => (
                <li key={step.id} className="text-xs">
                  <span className={statusColor[step.status]}>●</span>{" "}
                  <span className="text-soft">{step.title}</span>
                  <span className={`ml-1 text-[10px] ${statusColor[step.status]}`}>
                    {step.status}
                  </span>
                  {step.detail && (
                    <p className="ml-4 truncate text-[10px] text-muted">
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
            {selected.status === "failed" && (
              <Button
                size="sm"
                variant="outline"
                className="mt-2 w-full"
                onClick={() => void resumeTask(selected.id)}
              >
                Resume task
              </Button>
            )}
          </section>
        )}
        {error && (
          <p role="alert" className="mt-3 text-[10px] text-danger">
            {error}
          </p>
        )}
      </div>
    </section>
  );
}
