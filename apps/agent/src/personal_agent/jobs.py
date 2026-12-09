"""Cowork-lite Job Runner: durable, resumable, budgeted long tasks.

A job turns a goal into an approved plan, then executes step by step through
the same registry permission gate as chat. Money is the scarce resource, so
intelligence is spent where errors are expensive: a reasoning-capable model
plans, cheaper/free models execute steps, and deterministic code owns state,
verification bookkeeping, budgets, and resume. Every step transition is
persisted before the next step starts, so a crash or restart resumes at the
first unfinished step instead of starting over (or pretending it finished).

Approvals for write/execute tools inside the workspace are granted for the job
when the plan is approved. The hard floor is untouched: delete/send/share/
admin and destructive risk still wait on the approval broker, and the job sits
in `needs_approval` until the user decides.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from personal_agent.capabilities import action_classes, capability_manifest
from personal_agent.mcp.router import select_tools
from personal_agent.preferences import active_toolset, get_models, system_prompt
from personal_agent.providers.base import Message, ToolCall
from personal_agent.providers.factory import get_provider
from personal_agent.runtime import broker, registry
from personal_agent.seamless import new_grant, task_grants
from personal_agent.security.scopes import allowed_roots, is_allowed
from personal_agent.storage.jobs import (
    Job,
    JobStep,
    create_job_record,
    get_job,
    list_jobs,
    update_job,
)

MAX_PLAN_STEPS = 25
STEP_ATTEMPTS = 2
MAX_STEP_ROUNDS = 6

# Step titles implying a file/system effect. Used by the completion gate in
# _run_step: such steps must show a successful write/execute-class tool, not
# just prose claiming the work happened (Golden Jobs, 2026-12-09: two local
# jobs reported `succeeded` while writing nothing at all).
_MUTATING_TITLE_HINTS = (
    "write",
    "create",
    "move",
    "copy",
    "rename",
    "delete",
    "save",
    "generate",
    "append",
    "export",
)


def _missing_tool_requirement(
    title: str, successful: list[tuple[str, str]]
) -> str:
    """Why a step that produced only text (or reads) must not count as done."""
    if not successful:
        return "no successful tool call happened in this step"
    lowered = title.lower()
    if any(hint in lowered for hint in _MUTATING_TITLE_HINTS) and not any(
        action_class in {"write", "execute", "delete", "send", "share", "admin"}
        for _name, action_class in successful
    ):
        return (
            "the step implies writing/creating/moving, but no "
            "write/execute tool succeeded"
        )
    return ""

TEMPLATES: dict[str, dict[str, str]] = {
    "morning_briefing": {
        "label": "Morning briefing + plan",
        "goal": (
            "Prepare today's briefing and plan. Check today's calendar events "
            "(local and Google) and any deadlines in memory, then write a "
            "concise briefing file in the workspace with today's schedule, "
            "conflicts, top priorities, and a time-blocked plan for today."
        ),
    },
    "inbox_triage": {
        "label": "Inbox triage (drafts only)",
        "goal": (
            "Search Gmail for unread and important recent emails. Summarize "
            "each one (sender, subject, what it needs). For emails that need a "
            "reply, create a draft reply only — never send. Write a triage "
            "summary file in the workspace noting which drafts await approval."
        ),
    },
    "evening_review": {
        "label": "Evening review",
        "goal": (
            "Review today: list today's calendar events, check memory and "
            "tasks for unfinished items or deadlines, then write an evening "
            "review file in the workspace covering what happened, what is "
            "still open, and tomorrow's likely priorities."
        ),
    },
}

_running: dict[str, asyncio.Task[None]] = {}


def list_templates() -> list[dict[str, str]]:
    return [
        {"name": name, "label": spec["label"], "goal": spec["goal"]}
        for name, spec in TEMPLATES.items()
    ]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _resolve_workspace(workspace: str) -> str:
    roots = allowed_roots()
    if not roots:
        raise ValueError("no allowed file roots are configured")
    if workspace.strip():
        path = Path(workspace.strip()).resolve()
        if not is_allowed(path):
            raise ValueError(f"workspace is outside the allowed roots: {path}")
        return str(path)
    return str(roots[0])


def _provider(workload: str):
    routing = get_models()
    model = getattr(routing, workload)
    return get_provider(
        model=model,
        allow_paid=routing.allow_paid,
        workload=workload,
        reasoning_effort=routing.reasoning_for(workload),
    )


async def _collect(provider, messages, tools=None) -> tuple[str, list[ToolCall]]:
    parts: list[str] = []
    calls: list[ToolCall] = []
    async for chunk in provider.stream(messages, tools):
        if chunk.text:
            parts.append(chunk.text)
        calls.extend(chunk.tool_calls)
    return "".join(parts), calls


def _parse_plan(text: str, goal: str, max_steps: int) -> list[str]:
    """Extract a JSON step list; fall back to the goal as a single step."""
    start, end = text.find("["), text.rfind("]")
    if 0 <= start < end:
        try:
            raw = json.loads(text[start : end + 1])
        except ValueError:
            raw = None
        if isinstance(raw, list):
            steps: list[str] = []
            for item in raw:
                if isinstance(item, str) and item.strip():
                    steps.append(item.strip())
                elif isinstance(item, dict):
                    title = str(item.get("title") or item.get("step") or "").strip()
                    if title:
                        steps.append(title)
            if steps:
                return steps[:max_steps]
    return [goal]


async def create_job(
    goal: str,
    workspace: str = "",
    *,
    max_steps: int = 12,
    deadline_minutes: int = 60,
    template: str = "",
) -> Job:
    """Create a planned job: resolve the workspace and ask for a plan."""
    goal = goal.strip()
    if not goal:
        raise ValueError("job goal is required")
    max_steps = max(1, min(int(max_steps), MAX_PLAN_STEPS))
    deadline_minutes = max(1, min(int(deadline_minutes), 24 * 60))
    root = _resolve_workspace(workspace)

    system = (
        "You plan desktop jobs for an AI operator that executes one step at a "
        "time with tools and verifies each result. Break the goal into concrete, "
        "ordered steps a tool-using agent can carry out. Prefer 2 to 6 steps. "
        "Combine discovery with reading into one step, but keep "
        "writing/creating/moving in its own step, separate from reading or "
        "analyzing, so every step has one clear tool-verifiable outcome. Never "
        "spend a step on a single fact or item. Every step must use tools and "
        f"produce a concrete result. Use at most {max_steps} steps. Respond "
        "with ONLY a JSON array of "
        'step-title strings, e.g. ["List the files in the folder", '
        '"Summarize the reports"]. No prose, no numbering.'
    )
    try:
        text, _ = await _collect(
            _provider("planning"),
            [Message(role="system", content=system), Message(role="user", content=goal)],
        )
        steps = _parse_plan(text, goal, max_steps)
    except Exception:
        # A planning failure must not lose the job: one honest step, run by the
        # normal step loop, beats no job at all.
        steps = [goal]
    return create_job_record(
        goal,
        root,
        steps,
        template=template,
        max_steps=max_steps,
        deadline_minutes=deadline_minutes,
    )


def _tool_definitions():
    definitions = registry.definitions()
    allowlist = active_toolset()
    if allowlist is None:
        return definitions
    names = {str(d.get("function", {}).get("name")) for d in definitions}
    chosen = [name for name in allowlist if name in names]
    if not chosen:
        return []
    return [
        d
        for d in definitions
        if str(d.get("function", {}).get("name")) in set(chosen)
    ]


def _grant_job_tools(job: Job) -> None:
    ttl = job.deadline_minutes * 60 + 900
    for name in registry.names():
        action_class = registry.get(name).definition.action_class
        if action_class in {"write", "execute"}:
            task_grants.grant(
                new_grant(job.id, name, action_class, job.workspace, ttl_seconds=ttl)
            )


def start_job(job_id: str) -> Job:
    """Approve-and-run (or resume): reset failed steps, grant, schedule."""
    job = get_job(job_id)
    if job is None:
        raise ValueError(f"unknown job: {job_id}")
    if job.status in {"succeeded", "cancelled"}:
        raise ValueError(f"job is already {job.status}")
    if job_id in _running and not _running[job_id].done():
        return job
    steps = [
        JobStep(
            step.title,
            "pending"
            if step.status in {"failed", "blocked", "running"}
            else step.status,
            step.detail,
        )
        for step in job.steps
    ]
    _grant_job_tools(job)
    update_job(
        job_id,
        status="running",
        steps=steps,
        started_at=job.started_at or _now_iso(),
        detail="",
    )
    task = asyncio.get_running_loop().create_task(_run(job_id))
    _running[job_id] = task
    return get_job(job_id) or job


async def run_template(name: str, workspace: str = "") -> Job:
    spec = TEMPLATES.get(name)
    if spec is None:
        raise ValueError(f"unknown job template: {name}")
    job = await create_job(
        spec["goal"], workspace, max_steps=12, deadline_minutes=90, template=name
    )
    return start_job(job.id)


def pause_job(job_id: str) -> Job:
    job = get_job(job_id)
    if job is None:
        raise ValueError(f"unknown job: {job_id}")
    if job.status in {"running", "needs_approval", "planned"}:
        update_job(job_id, status="paused", detail="paused by user")
        job = get_job(job_id) or job
    return job


def cancel_job(job_id: str) -> Job:
    job = get_job(job_id)
    if job is None:
        raise ValueError(f"unknown job: {job_id}")
    if job.status not in {"succeeded", "cancelled"}:
        update_job(job_id, status="cancelled", detail="cancelled by user", finished_at=_now_iso())
        job = get_job(job_id) or job
    return job


def recover_interrupted() -> int:
    """Jobs left running by a previous process become paused, never lost."""
    from personal_agent.storage.jobs import jobs_with_status

    recovered = 0
    for status in ("running", "needs_approval"):
        for job in jobs_with_status(status):
            update_job(
                job.id,
                status="paused",
                detail=(
                    "interrupted by an app restart; resume to continue "
                    "from the first unfinished step"
                ),
            )
            recovered += 1
    return recovered


@dataclass
class _StepOutcome:
    ok: bool
    detail: str
    blocked: str = ""


async def _wait_approval(prepared, job_id: str, timeout: float) -> tuple[bool, str] | None:
    """Wait on the shared broker like automations do; None means no decision."""
    from personal_agent.automation.store import add_notification

    approval = prepared.approval
    if approval is None:
        return None
    broker.register(approval.id)
    add_notification(
        "approval-required",
        "Job approval needed",
        f"Job {job_id[:8]} wants {approval.tool} ({approval.action_class}).",
    )

    def stopped() -> bool:
        current = get_job(job_id)
        return current is None or current.status in {"cancelled", "paused"}

    try:
        return await asyncio.wait_for(
            broker.wait_until(approval.id, stopped), timeout=max(timeout, 1.0)
        )
    except asyncio.TimeoutError:
        broker.decide(approval.id, False, "once")
        return None


def _attempt_guidance(last_error: str) -> str:
    """Retry prompt addendum, explicit about mandatory tool use when gated."""
    if not last_error:
        return ""
    guidance = f"Previous attempt failed: {last_error}. Try a different approach.\n"
    if "without required tool use" in last_error:
        guidance += (
            "IMPORTANT: this attempt MUST call a tool. For a step that "
            "creates or changes a file, call the file write tool and verify "
            "the result; a text-only answer will be rejected again.\n"
        )
    return guidance


async def _run_step(job: Job, step: JobStep, observations: list[str]) -> _StepOutcome:
    definitions = _tool_definitions()
    offered_defs = select_tools(f"{job.goal} {step.title}", definitions)
    offered = {
        str(d.get("function", {}).get("name", ""))
        for d in offered_defs
        if isinstance(d.get("function"), dict)
    }
    classes = action_classes(
        definitions,
        {name: registry.get(name).definition.action_class for name in registry.names()},
    )
    system = system_prompt() + "\n\n" + capability_manifest(definitions, offered, classes)
    provider = _provider("conversation")
    notes = "\n".join(observations[-6:])
    last_error = ""
    successful_tools: list[tuple[str, str]] = []
    for _attempt in range(STEP_ATTEMPTS):
        prompt = (
            f"Job goal: {job.goal}\n"
            f"Workspace: {job.workspace}\n"
            f"Current step: {step.title}\n"
            + (f"Completed so far:\n{notes}\n" if notes else "")
            + _attempt_guidance(last_error)
            + "Carry out THIS step now with tools. Do not hand it back."
        )
        messages: list[Message] = [
            Message(role="system", content=system),
            Message(role="user", content=prompt),
        ]
        details: list[str] = []
        failures: list[str] = []
        # A step is a mini chat loop, not one model round: the model may list a
        # folder first and write the file next round. The step is done only
        # when a round returns no tool calls (the model has nothing left to
        # do), the same convention as the chat streaming loop.
        for _round in range(MAX_STEP_ROUNDS):
            try:
                text, calls = await _collect(
                    provider, messages, offered_defs or None
                )
            except Exception as exc:
                last_error = str(exc)[:300]
                failures.append(last_error)
                break
            if text.strip():
                details.append(text.strip()[:200])
            if not calls:
                break
            # Only the latest round's failures count: a tool error the model
            # recovers from next round (error fed back as a tool message) is
            # not a failed step.
            round_failures: list[str] = []
            messages.append(
                Message(role="assistant", content=text, tool_calls=tuple(calls))
            )
            for call in calls:
                try:
                    prepared = registry.prepare(
                        call.name, call.arguments, task_id=job.id
                    )
                except Exception as exc:
                    round_failures.append(f"{call.name}: {exc}")
                    messages.append(
                        Message(
                            role="tool",
                            content=f"error: {exc}",
                            tool_call_id=call.id,
                        )
                    )
                    continue
                if not prepared.decision.allowed:
                    round_failures.append(f"{call.name}: {prepared.decision.reason}")
                    messages.append(
                        Message(
                            role="tool",
                            content=f"error: {prepared.decision.reason}",
                            tool_call_id=call.id,
                        )
                    )
                    continue
                approval_result = None
                if prepared.approval is not None:
                    update_job(
                        job.id,
                        status="needs_approval",
                        detail=f"waiting for approval: {call.name}",
                    )
                    remaining = _deadline_remaining(job)
                    approval_result = await _wait_approval(
                        prepared, job.id, remaining
                    )
                    if approval_result is None:
                        return _StepOutcome(
                            False,
                            "",
                            blocked=(
                                f"step needs approval for {call.name} "
                                f"({prepared.definition.action_class}): "
                                f"{prepared.decision.reason}"
                            ),
                        )
                    update_job(job.id, status="running", detail="")
                result = await registry.finish(
                    prepared, approval_result, task_id=job.id
                )
                if result.ok:
                    details.append(f"{call.name}: {result.message[:200]}")
                    successful_tools.append(
                        (call.name, prepared.definition.action_class)
                    )
                else:
                    round_failures.append(f"{call.name}: {result.message[:300]}")
                messages.append(
                    Message(
                        role="tool",
                        content=result.message[:2000],
                        tool_call_id=call.id,
                    )
                )
            failures = round_failures
        else:
            failures.append(f"step exceeded {MAX_STEP_ROUNDS} tool rounds")

        if failures:
            last_error = "; ".join(failures)
            if "rate-limited" in last_error and _attempt + 1 < STEP_ATTEMPTS:
                # The provider already backed off hard and still hit the free
                # router's window; give the window time to reset before the
                # step's second attempt instead of burning it immediately.
                await asyncio.sleep(15)
            continue
        if details:
            missing = _missing_tool_requirement(step.title, successful_tools)
            if missing:
                last_error = (
                    f"step ended without required tool use ({missing}); "
                    "carry it out with tools and verify the result"
                )
                continue
            return _StepOutcome(True, " | ".join(details)[:1000] or "completed")
        last_error = "model produced no output and called no tool"
    return _StepOutcome(False, last_error or "step failed")


def _deadline_remaining(job: Job) -> float:
    if not job.started_at:
        return job.deadline_minutes * 60.0
    try:
        started = datetime.fromisoformat(job.started_at)
    except ValueError:
        return job.deadline_minutes * 60.0
    elapsed = (datetime.now(timezone.utc) - started).total_seconds()
    return job.deadline_minutes * 60.0 - elapsed


def _write_report(job: Job) -> str:
    lines = [
        f"# Job report: {job.goal}",
        "",
        f"- Job: {job.id}",
        f"- Template: {job.template or '(custom)'}",
        f"- Workspace: {job.workspace}",
        f"- Started: {job.started_at or ''}",
        f"- Finished: {job.finished_at or ''}",
        "",
        "## Steps",
        "",
    ]
    for index, step in enumerate(job.steps, 1):
        lines.append(f"{index}. **{step.status}** — {step.title}")
        if step.detail:
            lines.append(f"   - {step.detail}")
    report = Path(job.workspace) / f"job-report-{job.id[:8]}.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(report)


async def _run(job_id: str) -> None:
    try:
        await _run_inner(job_id)
    finally:
        _running.pop(job_id, None)


async def _run_inner(job_id: str) -> None:
    job = get_job(job_id)
    if job is None:
        return
    observations: list[str] = [
        f"Step {index}: {step.title} — {step.detail}"
        for index, step in enumerate(job.steps, 1)
        if step.status == "succeeded"
    ]
    while True:
        job = get_job(job_id)
        if job is None or job.status != "running":
            return
        index = next(
            (i for i, step in enumerate(job.steps) if step.status == "pending"),
            None,
        )
        if index is None:
            break
        if _deadline_remaining(job) <= 0:
            update_job(
                job_id,
                status="paused",
                detail=f"deadline reached ({job.deadline_minutes} min); resume to continue",
            )
            return

        job.steps[index].status = "running"
        update_job(job_id, steps=job.steps)
        outcome = await _run_step(job, job.steps[index], observations)

        if outcome.blocked:
            job.steps[index].status = "blocked"
            job.steps[index].detail = outcome.blocked
            update_job(
                job_id,
                status="paused",
                steps=job.steps,
                detail=f"{outcome.blocked}; resume after deciding",
            )
            return
        if not outcome.ok:
            job.steps[index].status = "failed"
            job.steps[index].detail = outcome.detail
            update_job(
                job_id,
                status="paused",
                steps=job.steps,
                detail=f"step failed: {job.steps[index].title} — {outcome.detail}; resume to retry",
            )
            return

        job.steps[index].status = "succeeded"
        job.steps[index].detail = outcome.detail
        update_job(job_id, steps=job.steps)
        observations.append(
            f"Step {index + 1}: {job.steps[index].title} — {outcome.detail}"
        )

    finished = get_job(job_id)
    if finished is None or finished.status != "running":
        return
    if all(step.status == "succeeded" for step in finished.steps):
        finished.finished_at = _now_iso()
        try:
            report_path = _write_report(finished)
        except OSError:
            report_path = None
        update_job(
            job_id,
            status="succeeded",
            report_path=report_path,
            finished_at=finished.finished_at,
            detail=f"completed {len(finished.steps)} steps",
        )
    else:
        update_job(
            job_id,
            status="paused",
            detail="no pending steps remain; resume to retry failed steps",
        )


__all__ = [
    "TEMPLATES",
    "cancel_job",
    "create_job",
    "get_job",
    "list_jobs",
    "list_templates",
    "pause_job",
    "recover_interrupted",
    "run_template",
    "start_job",
]
