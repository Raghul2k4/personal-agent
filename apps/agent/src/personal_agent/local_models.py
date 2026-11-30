"""Curated model catalog and Ollama download management for the in-app library.

Small (<2B) entries are marked mobile-friendly. STT/TTS entries are installed
as separate local runtimes (faster-whisper / Piper) rather than through Ollama.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass

import httpx

from personal_agent.preferences import get_local_model

OLLAMA_TAGS = "/api/tags"
OLLAMA_PULL = "/api/pull"
OLLAMA_DELETE = "/api/delete"


def _native_base(base_url: str) -> str:
    """Strip the OpenAI-compatible ``/v1`` suffix from a model server URL.

    The local model setting points at the OpenAI-compatible endpoint
    (``http://127.0.0.1:11434/v1``) because that is what chat uses. Ollama's
    management API (pull/list/delete) only exists at the server root, so
    ``/v1/api/pull`` returns a bare 404. Normalise before native calls.
    """
    url = base_url.strip().rstrip("/")
    if url.endswith("/v1"):
        url = url[: -len("/v1")].rstrip("/")
    return url


def _pull_error(name: str, url: str, status: int, body: str) -> str:
    """Turn an Ollama failure body into a message a human can act on."""
    detail = ""
    try:
        payload = json.loads(body) if body.strip() else {}
    except ValueError:
        payload = {}
    if isinstance(payload, dict):
        detail = str(payload.get("error", "")).strip()
    if status == 404 and not detail:
        return (
            f"Ollama returned 404 for {url}. The local model URL looks wrong: "
            "the management API lives at the server root "
            "(http://127.0.0.1:11434), not under /v1."
        )
    if status == 404:
        return (
            f"Ollama has no model tag {name!r}: {detail}. Use an exact tag from "
            "the model library (for example 'moondream:1.8b')."
        )
    if status in (401, 403):
        return f"Ollama refused the request ({status}): {detail or body[:200]}"
    return f"Ollama returned {status}: {detail or body[:200]}"


@dataclass(frozen=True)
class CatalogEntry:
    name: str
    label: str
    kind: str  # chat | coding | vision | stt | tts
    size_b: float
    mobile_ok: bool
    description: str
    ollama: bool = True


CATALOG: tuple[CatalogEntry, ...] = (
    CatalogEntry("qwen2.5:0.5b", "Qwen 2.5 0.5B", "chat", 0.5, True, "Fastest tiny chat model"),
    CatalogEntry(
        "qwen2.5:1.5b", "Qwen 2.5 1.5B", "chat", 1.5, True, "Good quality, small footprint"
    ),
    CatalogEntry("llama3.2:1b", "Llama 3.2 1B", "chat", 1.0, True, "Compact general chat"),
    CatalogEntry("gemma2:2b", "Gemma 2 2B", "chat", 2.0, True, "Strong small model"),
    CatalogEntry("lfm3:1.7b", "LFM3 1.7B", "chat", 1.7, True, "Small local chat model"),
    CatalogEntry("llama3.2:latest", "Llama 3.2", "chat", 3.0, False, "General local model"),
    CatalogEntry("phi3:mini", "Phi-3 Mini", "chat", 3.8, False, "Better reasoning, larger"),
    CatalogEntry("qwen2.5-coder:1.5b", "Qwen Coder 1.5B", "coding", 1.5, True, "Small code model"),
    CatalogEntry("qwen2.5-coder:7b", "Qwen Coder 7B", "coding", 7.0, False, "Strong local coding"),
    CatalogEntry("llava:latest", "LLaVA 7B", "vision", 7.0, False, "Larger image understanding"),
    CatalogEntry(
        "moondream:1.8b", "Moondream 1.8B", "vision", 1.8, True,
        "Tiny vision model, 2K context",
    ),
    CatalogEntry(
        "qwen3-vl:2b", "Qwen3-VL 2B", "vision", 1.9, True,
        "Small vision model with tools, 256K context",
    ),
    CatalogEntry(
        "llava-phi3:3.8b", "LLaVA Phi-3 3.8B", "vision", 2.9, True,
        "Compact vision + chat, 4K context",
    ),
    CatalogEntry(
        "qwen2.5vl:3b", "Qwen2.5-VL 3B", "vision", 3.2, True,
        "Strong small vision model, 125K context",
    ),
    CatalogEntry("gemma3:4b", "Gemma 3 4B", "vision", 3.4, True, "Vision with long context, 128K"),
    CatalogEntry(
        "faster-whisper-small",
        "Whisper Small (STT)",
        "stt",
        0.24,
        True,
        "Local speech-to-text",
        False,
    ),
    CatalogEntry("piper-en", "Piper English (TTS)", "tts", 0.06, True, "Fast local speech", False),
)


def _model_key(value: str) -> str:
    """Normalise a stored label/tag so old UI labels still resolve."""
    import re

    return re.sub(r"[^a-z0-9]", "", value.lower().replace("mobile", ""))


def resolve_local_model(name: str) -> str:
    """Map a saved local model name to a concrete, installed Ollama tag.

    Older settings stored bare names such as ``llama3.2`` or ``llava``. Ollama
    accepts those only when it can infer a tag, and the chat provider must not
    send a cloud routing id to a local endpoint. Prefer an exact installed tag,
    then ``:latest``, then the catalog's canonical tag for that base name.
    """
    cleaned = name.strip()
    if not cleaned:
        cleaned = "llama3.2:latest"
    installed = set(installed_models())
    if not installed:
        return cleaned  # endpoint unavailable; don't invent a tag
    if cleaned in installed:
        return cleaned
    if ":" not in cleaned and f"{cleaned}:latest" in installed:
        return f"{cleaned}:latest"
    for entry in CATALOG:
        base = entry.name.split(":", 1)[0]
        aliases = {_model_key(entry.name), _model_key(entry.label), _model_key(base)}
        if _model_key(cleaned) in aliases:
            if entry.name in installed:
                return entry.name
            matches = sorted(
                item for item in installed if item.split(":", 1)[0] == base
            )
            return matches[0] if matches else entry.name
    return cleaned


def catalog() -> list[dict[str, object]]:
    return [asdict(item) for item in CATALOG]


def installed_models() -> list[str]:
    settings = get_local_model()
    names: list[str] = []
    try:
        response = httpx.get(
            f"{_native_base(settings.base_url)}{OLLAMA_TAGS}", timeout=10
        )
        response.raise_for_status()
        names.extend(
            str(item.get("name", "")) for item in response.json().get("models", [])
        )
    except (httpx.HTTPError, ValueError):
        pass
    if not names:
        # Colibri / LM Studio expose only the OpenAI-compatible model list.
        try:
            response = httpx.get(f"{settings.base_url.rstrip('/')}/models", timeout=10)
            response.raise_for_status()
            names.extend(
                str(item.get("id", ""))
                for item in response.json().get("data", [])
                if item.get("id")
            )
        except (httpx.HTTPError, ValueError):
            pass
    if importlib.util.find_spec("faster_whisper"):
        names.append("faster-whisper-small")
    if importlib.util.find_spec("piper"):
        names.append("piper-en")
    return names


def pull_model(
    name: str,
    install_runtime: bool = False,
    progress: Callable[[dict[str, object]], None] | None = None,
) -> dict[str, object]:
    entry = next((item for item in CATALOG if item.name == name), None)
    if entry is None:
        return {"ok": False, "message": "Unknown model in catalog"}
    if not entry.ollama:
        package = "faster-whisper" if entry.kind == "stt" else "piper-tts"
        if not install_runtime:
            return {
                "ok": False,
                "message": f"Install the {entry.kind.upper()} runtime ({package}) first.",
            }
        try:
            result = subprocess.run(
                [sys.executable, "-m", "pip", "install", package],
                capture_output=True,
                text=True,
                timeout=300,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"ok": False, "message": f"Runtime install failed: {exc}"}
        if result.returncode != 0:
            return {
                "ok": False,
                "message": result.stderr[-300:] or "Runtime install failed",
            }
        return {
            "ok": True,
            "message": f"Installed {package}. The model downloads on first use.",
        }
    settings = get_local_model()
    url = f"{_native_base(settings.base_url)}{OLLAMA_PULL}"
    attempts = [name]
    if ":" not in name:
        attempts.append(f"{name}:latest")
    last_status = ""
    failures: list[str] = []
    last_total = 0
    last_bytes = 0
    last_tick = time.monotonic()
    for attempt_name in attempts:
        try:
            with httpx.stream(
                "POST",
                url,
                json={"name": attempt_name},
                timeout=600,
            ) as response:
                if response.status_code >= 400:
                    body = response.read().decode("utf-8", "replace")
                    message = _pull_error(name, url, response.status_code, body)
                    if response.status_code == 404:
                        failures.append(message)
                        continue  # try the :latest fallback, then report below
                    return {"ok": False, "message": message}
                for line in response.iter_lines():
                    if not line:
                        continue
                    try:
                        payload = json.loads(line)
                    except ValueError:
                        continue
                    last_status = str(payload.get("status", last_status))
                    if payload.get("error"):
                        return {"ok": False, "message": str(payload["error"])}
                    if progress is None:
                        continue
                    total = payload.get("total")
                    completed = payload.get("completed")
                    if isinstance(total, int) and isinstance(completed, int) and total > 0:
                        now = time.monotonic()
                        if total != last_total:  # a new blob/layer started
                            last_total, last_bytes, last_tick = total, completed, now
                        elapsed = max(now - last_tick, 1e-6)
                        rate = max(completed - last_bytes, 0) / elapsed
                        last_bytes, last_tick = completed, now
                        progress(
                            {
                                "state": "running",
                                "status": last_status,
                                "percent": round(completed * 100 / total, 1),
                                "completed": completed,
                                "total": total,
                                "rateBps": round(rate, 1),
                            }
                        )
                    else:
                        progress({"state": "running", "status": last_status})
            suffix = " (retried with :latest)" if attempt_name != name else ""
            return {"ok": True, "message": f"Downloaded {attempt_name}. {last_status}{suffix}"}
        except httpx.HTTPError as exc:
            return {"ok": False, "message": f"Ollama unavailable: {exc}"}
    return {"ok": False, "message": failures[-1] if failures else f"Could not pull {name}."}


_PULL_LOCK = threading.Lock()
_PULL_JOBS: dict[str, dict[str, object]] = {}
_PULL_QUEUE: list[tuple[str, str, bool]] = []


def _run_pull_job(job_id: str, name: str, install_runtime: bool) -> None:
    def update(patch: dict[str, object]) -> None:
        with _PULL_LOCK:
            _PULL_JOBS[job_id].update(patch)

    try:
        result = pull_model(name, install_runtime=install_runtime, progress=update)
        update(
            {
                "state": "done" if result["ok"] else "error",
                "message": str(result["message"]),
                "status": "done" if result["ok"] else "error",
            }
        )
    except Exception as exc:  # noqa: BLE001 - the job must always settle
        update({"state": "error", "message": f"Download crashed: {exc}", "status": "error"})

    # Start the next queued download only after this one has settled.
    with _PULL_LOCK:
        next_job = _PULL_QUEUE.pop(0) if _PULL_QUEUE else None
    if next_job:
        next_id, next_name, next_runtime = next_job
        with _PULL_LOCK:
            _PULL_JOBS[next_id].update(
                {"state": "running", "status": "starting", "position": 0}
            )
        threading.Thread(
            target=_run_pull_job,
            args=(next_id, next_name, next_runtime),
            name=f"pull-{next_id}",
            daemon=True,
        ).start()


def start_pull(name: str, install_runtime: bool = True) -> dict[str, object]:
    """Queue a model download and return a job id.

    Only one pull runs at a time. A second request stays in ``queued`` state and
    starts automatically when the active one finishes, so two UI clicks cannot
    interleave Ollama's progress streams.
    """
    job_id = uuid.uuid4().hex[:12]
    with _PULL_LOCK:
        busy = any(job["state"] == "running" for job in _PULL_JOBS.values())
        _PULL_JOBS[job_id] = {
            "state": "queued" if busy else "running",
            "name": name,
            "status": "waiting" if busy else "starting",
            "percent": None,
            "completed": 0,
            "total": 0,
            "rateBps": 0.0,
            "message": "",
            "position": 0,
        }
        if busy:
            _PULL_QUEUE.append((job_id, name, install_runtime))
    if not busy:
        threading.Thread(
            target=_run_pull_job,
            args=(job_id, name, install_runtime),
            name=f"pull-{job_id}",
            daemon=True,
        ).start()
    return {
        "ok": True,
        "jobId": job_id,
        "message": (
            f"Queued {name} behind the active download."
            if busy
            else f"Started downloading {name}."
        ),
    }


def pull_status(job_id: str) -> dict[str, object]:
    """Snapshot of a background download job, including its queue position."""
    with _PULL_LOCK:
        job = _PULL_JOBS.get(job_id)
        if job is None:
            return {"ok": False, "state": "error", "message": "Unknown download job."}
        snapshot = dict(job)
        snapshot["position"] = next(
            (index + 1 for index, item in enumerate(_PULL_QUEUE) if item[0] == job_id),
            0,
        )
        return {"ok": True, **snapshot}


def delete_model(name: str) -> dict[str, object]:
    settings = get_local_model()
    try:
        response = httpx.request(
            "DELETE",
            f"{_native_base(settings.base_url)}{OLLAMA_DELETE}",
            json={"name": name},
            timeout=30,
        )
    except httpx.HTTPError as exc:
        return {"ok": False, "message": f"Ollama unavailable: {exc}"}
    if response.status_code not in (200, 404):
        return {"ok": False, "message": f"Ollama returned {response.status_code}"}
    return {"ok": True, "message": f"Removed {name}"}
