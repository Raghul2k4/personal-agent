"""Golden Jobs judges: seeding + artifact checks without spending model calls."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "scripts" / "golden_jobs.py"


@pytest.fixture(scope="module")
def golden() -> ModuleType:
    spec = importlib.util.spec_from_file_location("golden_jobs", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look the module up on 3.10
    spec.loader.exec_module(module)
    return module


def _job(golden: ModuleType, job_id: str):
    return next(job for job in golden.GOLDEN_JOBS if job.id == job_id)


def test_five_unique_golden_jobs(golden: ModuleType) -> None:
    ids = [job.id for job in golden.GOLDEN_JOBS]
    assert ids == [
        "write_verify",
        "organize_files",
        "project_pack",
        "summarize_notes",
        "csv_report",
    ]
    assert len(set(ids)) == len(ids)
    for job in golden.GOLDEN_JOBS:
        assert "{workspace}" in job.goal
        assert job.max_steps >= 4


@pytest.mark.parametrize(
    "job_id",
    ["write_verify", "organize_files", "project_pack", "summarize_notes", "csv_report"],
)
def test_verify_fails_on_seeded_workspace(golden: ModuleType, job_id: str, tmp_path: Path) -> None:
    job = _job(golden, job_id)
    workspace = tmp_path / job_id
    job.seed(workspace)
    failures = job.verify(workspace)
    assert failures, f"{job_id} unexpectedly passes before any job runs: {failures}"


def test_write_verify_judge(golden: ModuleType, tmp_path: Path) -> None:
    job = _job(golden, "write_verify")
    workspace = tmp_path / "ws"
    job.seed(workspace)
    (workspace / "hello.txt").write_text("job runner works.\n", encoding="utf-8")
    assert job.verify(workspace) == []
    (workspace / "hello.txt").write_text("job runner works!", encoding="utf-8")
    assert job.verify(workspace), "wrong content must fail the exact-contents check"


def test_organize_judge(golden: ModuleType, tmp_path: Path) -> None:
    job = _job(golden, "organize_files")
    workspace = tmp_path / "ws"
    job.seed(workspace)
    for folder, name in (
        ("txt", "alpha.txt"),
        ("txt", "beta.txt"),
        ("csv", "sales.csv"),
        ("md", "readme.md"),
    ):
        target = workspace / folder
        target.mkdir(parents=True, exist_ok=True)
        (target / name).write_bytes((workspace / name).read_bytes())
        (workspace / name).unlink()
    (workspace / "index.txt").write_text(
        "txt: alpha.txt, beta.txt\ncsv: sales.csv\nmd: readme.md\n",
        encoding="utf-8",
    )
    assert job.verify(workspace) == []


def test_project_pack_judge(golden: ModuleType, tmp_path: Path) -> None:
    job = _job(golden, "project_pack")
    workspace = tmp_path / "ws"
    job.seed(workspace)
    project = workspace / "project"
    project.mkdir()
    (project / "agenda.md").write_text(
        "# Launch Review\n- Approve budget\n", encoding="utf-8"
    )
    (project / "notes.txt").write_text("Decision: ship on Friday\n", encoding="utf-8")
    (project / "actions.csv").write_text(
        "task,owner\nWrite docs,Alex\nTest build,Priya\n", encoding="utf-8"
    )
    assert job.verify(workspace) == []


def test_summarize_judge(golden: ModuleType, tmp_path: Path) -> None:
    job = _job(golden, "summarize_notes")
    workspace = tmp_path / "ws"
    job.seed(workspace)
    (workspace / "summary.md").write_text(
        "# Summary\n"
        "- Budget approved: $4,200.\n"
        "- Launch moves to 12 December.\n"
        "- Migration downtime was 20 minutes.\n"
        "- Risk: training is incomplete.\n",
        encoding="utf-8",
    )
    assert job.verify(workspace) == []


def test_summarize_judge_accepts_date_variants(golden: ModuleType, tmp_path: Path) -> None:
    job = _job(golden, "summarize_notes")
    workspace = tmp_path / "ws"
    job.seed(workspace)
    (workspace / "summary.md").write_text(
        "Budget 4200 approved. Launch on Dec 12. Downtime 20 min. "
        "Training risk noted.\n",
        encoding="utf-8",
    )
    assert job.verify(workspace) == []


def test_csv_judge(golden: ModuleType, tmp_path: Path) -> None:
    job = _job(golden, "csv_report")
    workspace = tmp_path / "ws"
    job.seed(workspace)
    (workspace / "report.md").write_text(
        "# Sales report\nRows: 4\nWidget: 150\nGadget: 85\nCable: 45\n"
        "Total revenue: 280 = 120 + 85 + 30 + 45\n",
        encoding="utf-8",
    )
    assert job.verify(workspace) == []
    (workspace / "report.md").write_text(
        "# Sales report\nTotal looks like 999.\n", encoding="utf-8"
    )
    assert job.verify(workspace), "a wrong total must fail"


def test_merge_results_keeps_other_jobs_and_history(golden: ModuleType) -> None:
    first = {
        "id": "a",
        "passed": False,
        "status": "paused",
        "durationSeconds": 1.0,
        "checkedAt": "t1",
        "failures": ["x"],
    }
    merged = golden.merge_results(None, [first], "now")
    assert merged["jobs"]["a"]["passed"] is False
    assert len(merged["history"]) == 1

    rerun = {**first, "passed": True, "status": "succeeded", "failures": []}
    other = {**first, "id": "b"}
    merged2 = golden.merge_results(merged, [rerun, other], "later")
    assert merged2["jobs"]["a"]["passed"] is True
    assert merged2["jobs"]["b"]["id"] == "b"
    assert len(merged2["history"]) == 3


def test_retry_request_survives_transient_resets(golden: ModuleType) -> None:
    request = httpx.Request("GET", "http://127.0.0.1/jobs")
    calls = {"count": 0}

    def flaky() -> dict:
        calls["count"] += 1
        if calls["count"] < 3:
            raise httpx.ConnectError("connection reset", request=request)
        return {"status": "running"}

    result = golden.retry_request(flaky, attempts=5, sleep=lambda _seconds: None)
    assert result == {"status": "running"}
    assert calls["count"] == 3


def test_retry_request_raises_after_exhausting_attempts(golden: ModuleType) -> None:
    request = httpx.Request("GET", "http://127.0.0.1/jobs")

    def always_down() -> dict:
        raise httpx.ConnectError("connection reset", request=request)

    with pytest.raises(httpx.ConnectError):
        golden.retry_request(always_down, attempts=2, sleep=lambda _seconds: None)


def test_local_payload_targets_every_workload(golden: ModuleType) -> None:
    payload = golden._local_payload("qwen2.5:1.5b", "http://127.0.0.1:11434/v1")
    assert payload["mode"] == "local"
    assert payload["enabled"] is True
    assert set(payload["workloads"].values()) == {"local"}
    assert payload["baseUrl"] == "http://127.0.0.1:11434/v1"
    assert payload["conversation"] == payload["planning"] == "qwen2.5:1.5b"
