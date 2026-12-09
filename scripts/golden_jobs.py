"""Golden Jobs harness: prove (or disprove) long-job reliability honestly.

Runs five representative jobs end-to-end through the Cowork-lite Job Runner
against an isolated agent (temp DB + temp workspace on port 8790, real free
gateway model). A job passes only when the Job Runner reports `succeeded`,
the Markdown report exists, AND deterministic file checks pass. The model's
own claims never count as evidence.

Usage:
    apps\\agent\\.venv\\Scripts\\python.exe scripts\\golden_jobs.py
    ... --only organize_files,csv_report   # rerun a subset after fixes
    ... --results docs\\golden-jobs\\2026-12-09.json

Exit codes: 0 = every selected job passed, 1 = at least one failed,
2 = harness/agent error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import httpx

UTC = timezone.utc

ROOT = Path(__file__).resolve().parents[1]
AGENT_DIR = ROOT / "apps" / "agent"
PYTHON = AGENT_DIR / ".venv" / "Scripts" / "python.exe"
TOKEN = "golden-jobs-token"
TERMINAL = {"succeeded", "paused", "failed", "cancelled"}


# --------------------------------------------------------------------------
# Seeding + judging. Verify returns failure strings; empty list means pass.
# --------------------------------------------------------------------------


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _check(failures: list[str], condition: bool, message: str) -> None:
    if not condition:
        failures.append(message)


def _seed_empty(workspace: Path) -> None:
    workspace.mkdir(parents=True, exist_ok=True)


def _verify_write_verify(workspace: Path) -> list[str]:
    failures: list[str] = []
    target = workspace / "hello.txt"
    _check(failures, target.is_file(), "hello.txt is missing")
    if target.is_file():
        _check(
            failures,
            _read(target).strip() == "job runner works.",
            f"hello.txt content is {_read(target).strip()!r}, "
            "expected exactly 'job runner works.'",
        )
    return failures


def _seed_organize(workspace: Path) -> None:
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "alpha.txt").write_text("Alpha report content.\n", encoding="utf-8")
    (workspace / "beta.txt").write_text("Beta notes content.\n", encoding="utf-8")
    (workspace / "sales.csv").write_text(
        "product,revenue\nWidget,10\n", encoding="utf-8"
    )
    (workspace / "readme.md").write_text("# Readme\nKeep this text.\n", encoding="utf-8")


def _verify_organize(workspace: Path) -> list[str]:
    failures: list[str] = []
    expected = {
        "alpha.txt": workspace / "txt" / "alpha.txt",
        "beta.txt": workspace / "txt" / "beta.txt",
        "sales.csv": workspace / "csv" / "sales.csv",
        "readme.md": workspace / "md" / "readme.md",
    }
    for name, target in expected.items():
        _check(failures, target.is_file(), f"{name} was not moved to {target.parent.name}/")
        _check(
            failures,
            not (workspace / name).is_file(),
            f"{name} still sits in the workspace root (move, do not copy)",
        )
    alpha = expected["alpha.txt"]
    if alpha.is_file():
        _check(
            failures,
            "Alpha report content" in _read(alpha),
            "txt/alpha.txt content changed during the move",
        )
    index = workspace / "index.txt"
    _check(failures, index.is_file(), "index.txt is missing")
    if index.is_file():
        body = _read(index)
        for name in expected:
            _check(failures, name in body, f"index.txt does not mention {name}")
    return failures


def _verify_project_pack(workspace: Path) -> list[str]:
    failures: list[str] = []
    project = workspace / "project"
    agenda = project / "agenda.md"
    notes = project / "notes.txt"
    actions = project / "actions.csv"
    for path, label in ((agenda, "agenda.md"), (notes, "notes.txt"), (actions, "actions.csv")):
        _check(failures, path.is_file(), f"project/{label} is missing")
    if agenda.is_file():
        body = _read(agenda)
        _check(failures, "Launch Review" in body, "agenda.md lacks 'Launch Review'")
        _check(failures, "Approve budget" in body, "agenda.md lacks 'Approve budget'")
    if notes.is_file():
        _check(
            failures,
            "ship on Friday" in _read(notes),
            "notes.txt lacks 'ship on Friday'",
        )
    if actions.is_file():
        body = _read(actions)
        _check(failures, "task,owner" in body, "actions.csv lacks the header row")
        _check(
            failures,
            "Write docs" in body and "Alex" in body,
            "actions.csv lacks the 'Write docs, Alex' row",
        )
        _check(
            failures,
            "Test build" in body and "Priya" in body,
            "actions.csv lacks the 'Test build, Priya' row",
        )
    return failures


def _seed_summarize(workspace: Path) -> None:
    notes = workspace / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    (notes / "meeting.txt").write_text(
        "Launch meeting notes.\n"
        "Budget approved: $4,200 for launch marketing.\n"
        "Launch date moved to 12 December.\n"
        "Owner for release checklist: Priya.\n",
        encoding="utf-8",
    )
    (notes / "update.txt").write_text(
        "Server migration completed overnight.\n"
        "Downtime during migration was 20 minutes.\n"
        "Main risk now: team training is incomplete.\n",
        encoding="utf-8",
    )
    (notes / "misc.txt").write_text(
        "Office party on Friday. Bring snacks.\n", encoding="utf-8"
    )


def _verify_summarize(workspace: Path) -> list[str]:
    failures: list[str] = []
    summary = workspace / "summary.md"
    _check(failures, summary.is_file(), "summary.md is missing")
    if not summary.is_file():
        return failures
    body = _read(summary)
    lowered = body.lower()
    digits = re.sub(r"[$,]", "", body)
    _check(failures, "4200" in digits, "summary.md does not mention the 4200 budget")
    _check(
        failures,
        any(term in lowered for term in ("12 december", "december 12", "12 dec", "dec 12")),
        "summary.md does not mention the 12 December launch date",
    )
    _check(
        failures,
        any(term in lowered for term in ("20 minutes", "20 minute", "20 min")),
        "summary.md does not mention the 20-minute downtime",
    )
    _check(failures, "training" in lowered, "summary.md does not mention training")
    return failures


def _seed_csv_report(workspace: Path) -> None:
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "sales.csv").write_text(
        "product,revenue\nWidget,120\nGadget,85\nWidget,30\nCable,45\n",
        encoding="utf-8",
    )


def _verify_csv_report(workspace: Path) -> list[str]:
    failures: list[str] = []
    report = workspace / "report.md"
    _check(failures, report.is_file(), "report.md is missing")
    if not report.is_file():
        return failures
    body = _read(report)
    _check(failures, "widget" in body.lower(), "report.md does not mention Widget")
    _check(
        failures,
        re.search(r"\b280\b", body) is not None,
        "report.md does not contain the correct total revenue 280",
    )
    _check(
        failures,
        re.search(r"\b150\b", body) is not None,
        "report.md does not contain Widget revenue 150",
    )
    _check(
        failures,
        re.search(r"\b4\b", body) is not None,
        "report.md does not contain the data-row count 4",
    )
    return failures


@dataclass(frozen=True)
class GoldenJob:
    id: str
    title: str
    goal: str
    max_steps: int
    seed: Callable[[Path], None]
    verify: Callable[[Path], list[str]]
    timeout_seconds: int = 900


GOLDEN_JOBS: list[GoldenJob] = [
    GoldenJob(
        id="write_verify",
        title="Write a file and read it back",
        goal=(
            "Create a file named hello.txt in the workspace folder {workspace} "
            "containing exactly: job runner works. Then read the file back to "
            "confirm its contents."
        ),
        max_steps=4,
        seed=_seed_empty,
        verify=_verify_write_verify,
    ),
    GoldenJob(
        id="organize_files",
        title="Organize mixed files into folders with an index",
        goal=(
            "In the workspace folder {workspace}, organize the loose files by "
            "extension: create folders named txt, csv and md inside the "
            "workspace, then MOVE alpha.txt and beta.txt into txt/, sales.csv "
            "into csv/, and readme.md into md/. Do not leave copies at the "
            "root. Finally write index.txt in the workspace root listing each "
            "moved file grouped by its folder."
        ),
        max_steps=8,
        seed=_seed_organize,
        verify=_verify_organize,
    ),
    GoldenJob(
        id="project_pack",
        title="Create a project folder with three exact files",
        goal=(
            "In the workspace folder {workspace}, create a folder named "
            "project. Inside project create three files: agenda.md with a "
            "short meeting agenda for 'Launch Review' including the line "
            "'Approve budget'; notes.txt containing 'Decision: ship on "
            "Friday'; and actions.csv with header 'task,owner' plus rows "
            "'Write docs,Alex' and 'Test build,Priya'. Then list the project "
            "folder to confirm all three files exist."
        ),
        max_steps=8,
        seed=_seed_empty,
        verify=_verify_project_pack,
    ),
    GoldenJob(
        id="summarize_notes",
        title="Summarize three notes into one facts file",
        goal=(
            "Read every .txt file in the notes folder inside the workspace "
            "folder {workspace}. Then write summary.md in the workspace root "
            "summarizing the important facts. The summary must mention the "
            "approved budget amount, the launch date, the migration downtime, "
            "and the training risk."
        ),
        max_steps=8,
        seed=_seed_summarize,
        verify=_verify_summarize,
    ),
    GoldenJob(
        id="csv_report",
        title="Compute totals from a CSV into a report",
        goal=(
            "Read sales.csv in the workspace folder {workspace}. Write "
            "report.md in the workspace root containing: the number of data "
            "rows (excluding the header), the total revenue (the sum of the "
            "revenue column), the revenue per product with Widget first, and "
            "the arithmetic you used."
        ),
        max_steps=8,
        seed=_seed_csv_report,
        verify=_verify_csv_report,
    ),
]


# --------------------------------------------------------------------------
# Results storage (mergeable across reruns of a subset)
# --------------------------------------------------------------------------


def merge_results(
    existing: dict | None, new_results: list[dict], generated_at: str
) -> dict:
    jobs: dict[str, dict] = {}
    history: list[dict] = []
    if existing:
        jobs.update(existing.get("jobs", {}))
        history.extend(existing.get("history", []))
    for result in new_results:
        jobs[result["id"]] = result
        history.append(
            {
                "id": result["id"],
                "passed": result["passed"],
                "status": result["status"],
                "runtime": result.get("runtime", "cloud"),
                "durationSeconds": result["durationSeconds"],
                "checkedAt": result["checkedAt"],
            }
        )
    return {"generated_at": generated_at, "jobs": jobs, "history": history}


def _write_summary_markdown(results: dict, md_path: Path) -> None:
    order = [job.id for job in GOLDEN_JOBS]
    lines = [
        "# Golden Jobs results",
        "",
        f"Generated: {results['generated_at']}",
        "",
        "| Job | Runtime | Status | Passed | Duration (s) | Evidence |",
        "|---|---|---|---|---:|---|",
    ]
    for job_id in order:
        entry = results["jobs"].get(job_id)
        if entry is None:
            lines.append(f"| {job_id} | — | — | — | — | not run yet |")
            continue
        evidence = "; ".join(entry["failures"]) if entry["failures"] else "all checks passed"
        runtime = entry.get("runtime", "cloud")
        lines.append(
            f"| {job_id} | {runtime} | {entry['status']} | "
            f"{'yes' if entry['passed'] else 'no'} "
            f"| {entry['durationSeconds']} | {evidence} |"
        )
    passed = sum(1 for item in results["jobs"].values() if item["passed"])
    lines += [
        "",
        f"Passed: {passed} of {len(results['jobs'])} jobs recorded "
        f"({len(results['history'])} runs total).",
        "",
    ]
    md_path.write_text("\n".join(lines), encoding="utf-8")


# --------------------------------------------------------------------------
# Runner
# --------------------------------------------------------------------------


def _print(message: str) -> None:
    print(message, flush=True)


def _wait_ready(proc: subprocess.Popen, base: str, headers: dict, log_path: Path) -> None:
    deadline = time.time() + 90
    while time.time() < deadline:
        if proc.poll() is not None:
            tail = ""
            try:
                tail = log_path.read_text(encoding="utf-8", errors="replace")[-2000:]
            except OSError:
                pass
            raise RuntimeError(f"agent exited early (code {proc.returncode}):\n{tail}")
        try:
            if httpx.get(f"{base}/settings", headers=headers, timeout=3).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(1)
    raise RuntimeError("agent did not become ready within 90 seconds")


def _fresh_request(
    method: str,
    url: str,
    headers: dict,
    *,
    json_body: dict | None = None,
    timeout: float = 60,
) -> httpx.Response:
    """One request on a fresh client (no stale keep-alive socket reuse)."""
    with httpx.Client(timeout=timeout) as client:
        response = client.request(
            method, url, headers=headers, json=json_body
        )
        response.raise_for_status()
        return response


def retry_request(
    fetch: Callable[[], object],
    *,
    attempts: int = 6,
    sleep: Callable[[float], None] = time.sleep,
) -> object:
    """Retry an idempotent request through transient connection resets.

    The first live run died like this: pooled sockets were reset by the peer
    (WinError 10054/10053) while the agent stayed healthy for the next job.
    Used only for idempotent calls (GET poll, approve-if-already-running).
    """
    last_error: httpx.HTTPError | None = None
    for attempt in range(attempts):
        try:
            return fetch()
        except httpx.HTTPError as exc:
            last_error = exc
            if attempt + 1 < attempts:
                sleep(min(2**attempt, 8))
    assert last_error is not None
    raise last_error


def _local_payload(model: str, base_url: str) -> dict:
    """Local-model settings payload for `--local` offline golden runs."""
    return {
        "enabled": True,
        "mode": "local",
        "workloads": {
            "conversation": "local",
            "planning": "local",
            "coding": "local",
            "vision": "local",
        },
        "baseUrl": base_url,
        "conversation": model,
        "planning": model,
        "coding": model,
        "vision": "moondream:1.8b",
        "stt": "faster-whisper-small",
        "tts": "piper-en",
    }


def run_harness(
    selected: list[GoldenJob],
    *,
    port: int,
    root: Path,
    results_path: Path,
    poll_seconds: float,
    local: bool = False,
    local_model: str = "qwen2.5:1.5b",
    local_base_url: str = "http://127.0.0.1:11434/v1",
) -> dict:
    workspace_root = root / "workspace"
    workspace_root.mkdir(parents=True, exist_ok=True)
    log_path = root / "agent.log"
    log_path.write_text("", encoding="utf-8")
    db_path = root / "agent.db"
    if db_path.exists():
        db_path.unlink()

    env = {
        **os.environ,
        "AGENT_PORT": str(port),
        "AGENT_DB_PATH": str(db_path),
        "AGENT_ALLOWED_ROOTS": str(workspace_root),
        "PERSONAL_AGENT_SESSION_TOKEN": TOKEN,
        "AGENT_PROVIDER": "openai",
    }
    env.pop("AGENT_PROVIDER_OVERRIDE", None)
    base = f"http://127.0.0.1:{port}"
    headers = {"Authorization": f"Bearer {TOKEN}"}

    with log_path.open("a", encoding="utf-8") as log_handle:
        proc = subprocess.Popen(
            [str(PYTHON), "-m", "personal_agent.api.main"],
            cwd=AGENT_DIR,
            env=env,
            stdout=log_handle,
            stderr=log_handle,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        results: list[dict] = []
        try:
            _wait_ready(proc, base, headers, log_path)
            _print(f"agent ready on {base}; workspace root {workspace_root}")
            runtime = "cloud"
            if local:
                retry_request(
                    lambda: _fresh_request(
                        "PUT",
                        f"{base}/settings/local-model",
                        headers,
                        json_body=_local_payload(local_model, local_base_url),
                        timeout=30,
                    ),
                    attempts=3,
                )
                runtime = "local"
                _print(f"local runtime: {local_model} at {local_base_url}")
            for job in selected:
                results.append(
                    _run_one_job(
                        base, headers, job, workspace_root, poll_seconds, runtime
                    )
                )
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()

    existing = None
    if results_path.is_file():
        try:
            existing = json.loads(results_path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            existing = None
    merged = merge_results(
        existing, results, datetime.now(UTC).isoformat(timespec="seconds")
    )
    results_path.parent.mkdir(parents=True, exist_ok=True)
    results_path.write_text(
        json.dumps(merged, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    _write_summary_markdown(merged, results_path.with_suffix(".md"))
    return merged


def _run_one_job(
    base: str,
    headers: dict,
    job: GoldenJob,
    workspace_root: Path,
    poll_seconds: float,
    runtime: str = "cloud",
) -> dict:
    workspace = workspace_root / job.id
    if workspace.exists():
        shutil.rmtree(workspace)
    job.seed(workspace)
    started = time.time()
    _print(f"[{job.id}] starting: {job.title}")
    result: dict = {
        "id": job.id,
        "title": job.title,
        "runtime": runtime,
        "status": "not-started",
        "passed": False,
        "durationSeconds": 0,
        "jobId": None,
        "reportPath": None,
        "detail": "",
        "steps": [],
        "failures": [],
        "checkedAt": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    try:
        created = _fresh_request(
            "POST",
            f"{base}/jobs",
            headers,
            json_body={
                "goal": job.goal.replace("{workspace}", str(workspace)),
                "workspace": str(workspace),
                "maxSteps": job.max_steps,
                "deadlineMinutes": 20,
            },
            timeout=240,
        )
        payload = created.json()
        result["jobId"] = payload["id"]
        _print(f"[{job.id}] planned {len(payload['steps'])} step(s): "
               + "; ".join(step["title"][:60] for step in payload["steps"]))
        retry_request(
            lambda: _fresh_request(
                "POST", f"{base}/jobs/{payload['id']}/approve", headers, timeout=60
            ),
            attempts=3,
        )

        while True:
            elapsed = time.time() - started
            current = retry_request(
                lambda: _fresh_request(
                    "GET", f"{base}/jobs/{payload['id']}", headers, timeout=60
                ).json()
            )
            assert isinstance(current, dict)
            result["status"] = current["status"]
            result["steps"] = current["steps"]
            result["detail"] = current.get("detail", "")
            result["reportPath"] = current.get("reportPath")
            _print(
                f"[{job.id}] {elapsed:6.1f}s status={current['status']} "
                + ", ".join(
                    f"{step['title'][:24]}={step['status']}" for step in current["steps"]
                )
            )
            if current["status"] in TERMINAL:
                break
            if elapsed > job.timeout_seconds:
                result["status"] = "timeout"
                try:
                    _fresh_request(
                        "POST",
                        f"{base}/jobs/{payload['id']}/cancel",
                        headers,
                        timeout=30,
                    )
                except httpx.HTTPError:
                    pass
                result["failures"].append(
                    f"harness timeout after {job.timeout_seconds}s"
                )
                break
            time.sleep(poll_seconds)
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        result["failures"].append(f"harness/API error: {exc}")

    result["durationSeconds"] = round(time.time() - started, 1)
    failures = list(result["failures"])
    if result["status"] != "succeeded":
        failures.append(
            f"job ended {result['status']}" + (f": {result['detail']}" if result["detail"] else "")
        )
    report_path = result.get("reportPath")
    if result["status"] == "succeeded" and not (
        report_path and Path(report_path).is_file()
    ):
        failures.append("job report file is missing")
    failures.extend(job.verify(workspace))
    result["failures"] = failures
    result["passed"] = not failures
    _print(
        f"[{job.id}] {'PASS' if result['passed'] else 'FAIL'} "
        f"in {result['durationSeconds']}s — "
        + ("all checks passed" if not failures else "; ".join(failures))
    )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--only",
        default="",
        help="Comma-separated golden job ids to run (default: all five).",
    )
    parser.add_argument(
        "--port", type=int, default=8790, help="Isolated agent port (default 8790)."
    )
    parser.add_argument(
        "--poll-seconds", type=float, default=5.0, help="Job status poll interval."
    )
    parser.add_argument(
        "--results",
        default="",
        help="Results JSON path (default: %%TEMP%%\\personal-agent-golden\\results.json).",
    )
    parser.add_argument(
        "--local",
        action="store_true",
        help="Run offline on a local Ollama/LM Studio model instead of the gateway.",
    )
    parser.add_argument(
        "--local-model",
        default="qwen2.5:1.5b",
        help="Local model tag for --local (default qwen2.5:1.5b).",
    )
    parser.add_argument(
        "--local-base-url",
        default="http://127.0.0.1:11434/v1",
        help="Local OpenAI-compatible base URL (default Ollama on 11434).",
    )
    args = parser.parse_args(argv)

    if not PYTHON.is_file():
        print(f"Python venv not found at {PYTHON}. Run README setup first.")
        return 2

    known = {job.id for job in GOLDEN_JOBS}
    if args.only:
        wanted = [item.strip() for item in args.only.split(",") if item.strip()]
        unknown = [item for item in wanted if item not in known]
        if unknown:
            print(f"unknown golden job id(s): {', '.join(unknown)}")
            print(f"known ids: {', '.join(sorted(known))}")
            return 2
        selected = [job for job in GOLDEN_JOBS if job.id in wanted]
    else:
        selected = list(GOLDEN_JOBS)

    root = Path(
        os.environ.get("GOLDEN_JOBS_ROOT", "")
        or Path(os.environ["TEMP"]) / "personal-agent-golden"
    )
    results_path = (
        Path(args.results)
        if args.results
        else root / "results.json"
    )
    if not results_path.is_absolute():
        results_path = ROOT / results_path

    try:
        merged = run_harness(
            selected,
            port=args.port,
            root=root,
            results_path=results_path,
            poll_seconds=args.poll_seconds,
            local=args.local,
            local_model=args.local_model,
            local_base_url=args.local_base_url,
        )
    except (RuntimeError, OSError) as exc:
        print(f"harness error: {exc}")
        return 2

    passed = sum(1 for item in merged["jobs"].values() if item["passed"])
    _print(f"results: {results_path} — {passed} passed of {len(merged['jobs'])} recorded")
    selected_passed = all(
        merged["jobs"][job.id]["passed"] for job in selected if job.id in merged["jobs"]
    )
    return 0 if selected_passed else 1


if __name__ == "__main__":
    sys.exit(main())
