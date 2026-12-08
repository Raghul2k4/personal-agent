import { useCallback, useEffect, useState } from "react";
import {
  Check,
  CircleAlert,
  Clock3,
  ListChecks,
  Pause,
  Play,
  RotateCcw,
  Square,
} from "lucide-react";
import type { Job, JobTemplate } from "@personal-agent/contracts";

import { Button } from "@/components/ui/button";
import {
  approveJob,
  cancelJob,
  createJob,
  listJobs,
  listJobTemplates,
  pauseJob,
  resumeJob,
} from "@/lib/bridge";

const FIELD_CLASS =
  "w-full resize-y rounded-lg border border-line bg-black/40 px-3 py-2 text-xs leading-relaxed text-soft outline-none placeholder:text-muted/50 focus:border-white/40";
const LABEL_CLASS =
  "text-[10px] font-semibold tracking-[0.14em] text-muted/55 uppercase";

const ACTIVE_STATUSES = new Set(["running", "needs_approval", "planned"]);

function statusClasses(status: string): string {
  if (status === "succeeded") return "border-success/25 bg-success/5 text-success";
  if (status === "failed" || status === "cancelled")
    return "border-danger/25 bg-danger/5 text-danger";
  if (status === "running" || status === "needs_approval")
    return "border-white/25 bg-white/5 text-white";
  return "border-line bg-white/[0.03] text-muted";
}

function StepIcon({ status }: { status: string }) {
  if (status === "succeeded") return <Check size={12} className="mt-0.5 shrink-0 text-success" />;
  if (status === "failed" || status === "blocked")
    return <CircleAlert size={12} className="mt-0.5 shrink-0 text-danger" />;
  if (status === "running") return <Clock3 size={12} className="mt-0.5 shrink-0 text-white" />;
  return <span className="mt-1.5 h-2 w-2 shrink-0 rounded-full border border-white/30" />;
}

export function JobsPanel() {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [templates, setTemplates] = useState<JobTemplate[]>([]);
  const [goal, setGoal] = useState("");
  const [workspace, setWorkspace] = useState("");
  const [maxSteps, setMaxSteps] = useState("12");
  const [deadline, setDeadline] = useState("60");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setJobs(await listJobs());
    } catch (cause) {
      setError(String(cause));
    }
  }, []);

  useEffect(() => {
    void refresh();
    void listJobTemplates()
      .then(setTemplates)
      .catch(() => undefined);
    const timer = window.setInterval(() => void refresh(), 4000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  async function act(key: string, action: () => Promise<Job>) {
    if (busy) return;
    setBusy(key);
    setError(null);
    try {
      await action();
      await refresh();
    } catch (cause) {
      setError(String(cause));
    } finally {
      setBusy(null);
    }
  }

  async function submitCreate() {
    if (!goal.trim() || busy) return;
    await act("create", () =>
      createJob({
        goal: goal.trim(),
        workspace: workspace.trim(),
        maxSteps: Number(maxSteps) || 12,
        deadlineMinutes: Number(deadline) || 60,
        template: "",
      }),
    );
    setGoal("");
  }

  async function runTemplate(template: JobTemplate) {
    if (busy) return;
    setBusy(`template:${template.name}`);
    setError(null);
    try {
      const created = await createJob({
        goal: template.goal,
        workspace: workspace.trim(),
        maxSteps: 12,
        deadlineMinutes: 90,
        template: template.name,
      });
      await approveJob(created.id);
      await refresh();
    } catch (cause) {
      setError(String(cause));
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
      <div>
        <p className="text-sm font-medium text-white">Jobs</p>
        <p className="mt-1 text-[11px] leading-relaxed text-muted">
          Cowork-style long tasks: approve a plan once, then the job runs step by
          step, survives restarts, and reports back. Write/execute inside the
          workspace are covered by the job approval; delete, send, share and
          admin actions still always ask.
        </p>
      </div>

      <div className="space-y-2">
        <p className={LABEL_CLASS}>New job</p>
        <textarea
          value={goal}
          onChange={(event) => setGoal(event.target.value)}
          rows={3}
          placeholder="Describe the outcome, e.g. Organize my Downloads reports into folders by month and write a summary"
          className={FIELD_CLASS}
        />
        <input
          value={workspace}
          onChange={(event) => setWorkspace(event.target.value)}
          placeholder="Workspace folder (blank = first allowed root)"
          className={FIELD_CLASS}
        />
        <div className="flex items-end gap-3">
          <label className="space-y-1">
            <span className={LABEL_CLASS}>Max steps</span>
            <input
              value={maxSteps}
              onChange={(event) => setMaxSteps(event.target.value)}
              inputMode="numeric"
              className={`${FIELD_CLASS} w-20`}
            />
          </label>
          <label className="space-y-1">
            <span className={LABEL_CLASS}>Deadline (min)</span>
            <input
              value={deadline}
              onChange={(event) => setDeadline(event.target.value)}
              inputMode="numeric"
              className={`${FIELD_CLASS} w-24`}
            />
          </label>
          <Button size="sm" onClick={() => void submitCreate()} disabled={busy !== null || !goal.trim()}>
            <ListChecks size={13} /> Plan job
          </Button>
        </div>
      </div>

      {templates.length > 0 && (
        <div className="space-y-2">
          <p className={LABEL_CLASS}>Templates</p>
          <div className="flex flex-wrap gap-2">
            {templates.map((template) => (
              <Button
                key={template.name}
                size="sm"
                variant="outline"
                disabled={busy !== null}
                onClick={() => void runTemplate(template)}
              >
                <Play size={12} /> {template.label}
              </Button>
            ))}
          </div>
        </div>
      )}

      {error && (
        <p className="rounded-lg border border-danger/25 bg-danger/5 px-3 py-2 text-[11px] leading-relaxed text-danger">
          {error}
        </p>
      )}

      <div className="space-y-3">
        <p className={LABEL_CLASS}>Your jobs</p>
        {jobs.length === 0 ? (
          <p className="text-[11px] text-muted">No jobs yet. Plan one above.</p>
        ) : (
          jobs.map((job) => (
            <article
              key={job.id}
              className="space-y-2 rounded-xl border border-line/70 bg-white/[0.02] px-3 py-3"
            >
              <div className="flex items-start justify-between gap-2">
                <p className="min-w-0 text-xs font-medium break-words text-white">
                  {job.goal}
                </p>
                <span
                  className={`shrink-0 rounded border px-1.5 py-0.5 text-[10px] uppercase ${statusClasses(job.status)}`}
                >
                  {job.status.replace("_", " ")}
                </span>
              </div>
              <p className="text-[10px] break-all text-muted/70">
                {job.workspace}
                {job.template ? ` · template: ${job.template}` : ""}
                {` · max ${job.maxSteps} steps · ${job.deadlineMinutes} min`}
              </p>

              <ol className="space-y-1">
                {job.steps.map((step, index) => (
                  <li key={index} className="flex gap-2 text-[11px]">
                    <StepIcon status={step.status} />
                    <span className="min-w-0">
                      <span className="text-soft/90">{step.title}</span>
                      {step.detail && (
                        <span className="block break-words text-muted/70">
                          {step.detail}
                        </span>
                      )}
                    </span>
                  </li>
                ))}
              </ol>

              {job.detail && (
                <p className="text-[11px] leading-relaxed text-muted">{job.detail}</p>
              )}
              {job.reportPath && (
                <p className="text-[10px] break-all text-muted/70">
                  Report: {job.reportPath}
                </p>
              )}

              <div className="flex flex-wrap gap-2 pt-1">
                {job.status === "planned" && (
                  <Button
                    size="sm"
                    disabled={busy !== null}
                    onClick={() => void act(job.id, () => approveJob(job.id))}
                  >
                    <Play size={12} /> Approve & run
                  </Button>
                )}
                {(job.status === "running" || job.status === "needs_approval") && (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={busy !== null}
                    onClick={() => void act(job.id, () => pauseJob(job.id))}
                  >
                    <Pause size={12} /> Pause
                  </Button>
                )}
                {(job.status === "paused" || job.status === "needs_approval") && (
                  <Button
                    size="sm"
                    disabled={busy !== null}
                    onClick={() => void act(job.id, () => resumeJob(job.id))}
                  >
                    <RotateCcw size={12} /> Resume
                  </Button>
                )}
                {ACTIVE_STATUSES.has(job.status) && job.status !== "planned" && (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={busy !== null}
                    onClick={() => void act(job.id, () => cancelJob(job.id))}
                  >
                    <Square size={12} /> Cancel
                  </Button>
                )}
              </div>
            </article>
          ))
        )}
      </div>
    </div>
  );
}
