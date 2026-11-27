"""Curated model catalog and Ollama download management for the in-app library.

Small (<2B) entries are marked mobile-friendly. STT/TTS entries are installed
as separate local runtimes (faster-whisper / Piper) rather than through Ollama.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from dataclasses import asdict, dataclass

import httpx

from personal_agent.preferences import get_local_model

OLLAMA_TAGS = "/api/tags"
OLLAMA_PULL = "/api/pull"
OLLAMA_DELETE = "/api/delete"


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
    CatalogEntry("llava:latest", "LLaVA", "vision", 7.0, False, "Image understanding"),
    CatalogEntry("moondream", "Moondream", "vision", 1.8, True, "Tiny vision model"),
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


def catalog() -> list[dict[str, object]]:
    return [asdict(item) for item in CATALOG]


def installed_models() -> list[str]:
    settings = get_local_model()
    names: list[str] = []
    try:
        response = httpx.get(f"{settings.base_url.rstrip('/')}{OLLAMA_TAGS}", timeout=10)
        response.raise_for_status()
        names.extend(
            str(item.get("name", "")) for item in response.json().get("models", [])
        )
    except (httpx.HTTPError, ValueError):
        pass
    if importlib.util.find_spec("faster_whisper"):
        names.append("faster-whisper-small")
    if importlib.util.find_spec("piper"):
        names.append("piper-en")
    return names


def pull_model(name: str, install_runtime: bool = False) -> dict[str, object]:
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
    try:
        with httpx.stream(
            "POST",
            f"{settings.base_url.rstrip('/')}{OLLAMA_PULL}",
            json={"name": name},
            timeout=600,
        ) as response:
            last_status = ""
            for line in response.iter_lines():
                if not line:
                    continue
                try:
                    import json

                    payload = json.loads(line)
                except ValueError:
                    continue
                last_status = str(payload.get("status", last_status))
                if payload.get("error"):
                    return {"ok": False, "message": str(payload["error"])}
            if response.status_code != 200:
                return {"ok": False, "message": f"Ollama returned {response.status_code}"}
            return {"ok": True, "message": f"Downloaded {name}. {last_status}"}
    except httpx.HTTPError as exc:
        return {"ok": False, "message": f"Ollama unavailable: {exc}"}


def delete_model(name: str) -> dict[str, object]:
    settings = get_local_model()
    try:
        response = httpx.request(
            "DELETE",
            f"{settings.base_url.rstrip('/')}{OLLAMA_DELETE}",
            json={"name": name},
            timeout=30,
        )
    except httpx.HTTPError as exc:
        return {"ok": False, "message": f"Ollama unavailable: {exc}"}
    if response.status_code not in (200, 404):
        return {"ok": False, "message": f"Ollama returned {response.status_code}"}
    return {"ok": True, "message": f"Removed {name}"}
