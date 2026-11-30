"""Local model catalog and download guard tests."""

from __future__ import annotations

import pytest

from personal_agent.local_models import catalog, delete_model, pull_model
from personal_agent.preferences import (
    LocalModelSettings,
    get_local_model,
    save_local_model,
)
from personal_agent.storage import database


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_DB_PATH", str(tmp_path / "agent.db"))
    database.initialize()


def test_catalog_has_small_models_for_each_use() -> None:
    items = catalog()
    assert any(item["kind"] == "chat" and item["mobile_ok"] for item in items)
    assert any(item["kind"] == "vision" and item["mobile_ok"] for item in items)
    assert any(item["kind"] == "stt" and item["mobile_ok"] for item in items)
    assert any(item["kind"] == "tts" and item["mobile_ok"] for item in items)


def test_catalog_vision_tags_are_valid_ollama_tags() -> None:
    vision = [item for item in catalog() if item["kind"] == "vision"]
    assert len(vision) >= 5
    assert any(item["name"] == "moondream:1.8b" for item in vision)
    for item in catalog():
        if item["ollama"]:
            assert ":" in item["name"], f"{item['name']} is not a valid Ollama tag"


def test_pull_404_gives_actionable_message(monkeypatch: pytest.MonkeyPatch) -> None:
    import personal_agent.local_models as local

    class FakeResponse:
        status_code = 404

        def iter_lines(self) -> list[str]:
            return []

        def read(self) -> bytes:
            return b""

        def __enter__(self) -> FakeResponse:
            return self

        def __exit__(self, *args: object) -> bool:
            return False

    monkeypatch.setattr(local.httpx, "stream", lambda *a, **kw: FakeResponse())
    result = pull_model("qwen2.5:0.5b")
    assert result["ok"] is False
    # A bare 404 means the management API path is wrong, not that the tag is missing.
    assert "404" in result["message"]
    assert "/v1" in result["message"]


def test_pull_missing_tag_message(monkeypatch: pytest.MonkeyPatch) -> None:
    import personal_agent.local_models as local

    class FakeResponse:
        status_code = 404

        def iter_lines(self) -> list[str]:
            return []

        def read(self) -> bytes:
            return b'{"error":"pull model manifest: file does not exist"}'

        def __enter__(self) -> FakeResponse:
            return self

        def __exit__(self, *args: object) -> bool:
            return False

    monkeypatch.setattr(local.httpx, "stream", lambda *a, **kw: FakeResponse())
    result = pull_model("qwen2.5:0.5b")
    assert result["ok"] is False
    assert "no model tag" in result["message"]
    assert "exact tag" in result["message"]


def test_native_base_strips_openai_suffix() -> None:
    from personal_agent.local_models import _native_base

    assert _native_base("http://127.0.0.1:11434/v1") == "http://127.0.0.1:11434"
    assert _native_base("http://127.0.0.1:11434/v1/") == "http://127.0.0.1:11434"
    assert _native_base("http://127.0.0.1:1234") == "http://127.0.0.1:1234"
    assert _native_base("http://127.0.0.1:11434/api/v1") == "http://127.0.0.1:11434/api"


def test_installed_models_uses_native_root(monkeypatch: pytest.MonkeyPatch) -> None:
    import personal_agent.local_models as local

    seen: list[str] = []

    class FakeResponse:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, list[dict[str, str]]]:
            return {"models": [{"name": "moondream:1.8b"}]}

    def fake_get(url: str, timeout: float) -> FakeResponse:
        seen.append(url)
        return FakeResponse()

    monkeypatch.setattr(
        "personal_agent.local_models.get_local_model",
        lambda: LocalModelSettings(base_url="http://127.0.0.1:11434/v1"),
    )
    monkeypatch.setattr(local.httpx, "get", fake_get)
    assert "moondream:1.8b" in local.installed_models()
    assert seen == ["http://127.0.0.1:11434/api/tags"]


def test_local_settings_roundtrip() -> None:
    assert get_local_model().enabled is False
    save_local_model(
        LocalModelSettings(
            enabled=True,
            base_url="http://127.0.0.1:1234/v1",
            conversation="qwen2.5:0.5b",
            planning="qwen2.5:1.5b",
            coding="qwen2.5-coder:1.5b",
            vision="moondream:1.8b",
            stt="faster-whisper-small",
            tts="piper-en",
        )
    )
    loaded = get_local_model()
    assert loaded.enabled is True
    assert loaded.base_url == "http://127.0.0.1:1234/v1"
    assert loaded.stt == "faster-whisper-small"


def test_pull_rejects_unknown_and_runtime_only_models() -> None:
    assert pull_model("does-not-exist")["ok"] is False
    result = pull_model("piper-en")
    assert result["ok"] is False
    assert "runtime" in result["message"]


def test_delete_without_ollama_returns_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "personal_agent.local_models.get_local_model",
        lambda: LocalModelSettings(base_url="http://127.0.0.1:1/v1"),
    )
    result = delete_model("qwen2.5:0.5b")
    assert result["ok"] is False


def test_resolve_local_model_maps_bare_names_to_installed_tags(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from personal_agent.local_models import resolve_local_model

    monkeypatch.setattr(
        "personal_agent.local_models.installed_models",
        lambda: ["llama3.2:latest", "moondream:1.8b", "qwen2.5:0.5b"],
    )
    assert resolve_local_model("llama3.2") == "llama3.2:latest"
    assert resolve_local_model("moondream:1.8b") == "moondream:1.8b"
    assert resolve_local_model("qwen2.5") == "qwen2.5:0.5b"
    assert resolve_local_model("Moondream 1.8B mobile") == "moondream:1.8b"
    # Not installed -> canonical catalog tag, so the error names a real model.
    assert resolve_local_model("gemma3") == "gemma3:4b"


def test_pull_reports_progress(monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    import personal_agent.local_models as local

    lines = [
        json.dumps({"status": "pulling manifest"}),
        json.dumps({"status": "pulling blob", "total": 1000, "completed": 250}),
        json.dumps({"status": "success"}),
    ]

    class FakeResponse:
        status_code = 200

        def iter_lines(self) -> list[str]:
            return lines

        def __enter__(self) -> FakeResponse:
            return self

        def __exit__(self, *args: object) -> bool:
            return False

    monkeypatch.setattr(local.httpx, "stream", lambda *a, **kw: FakeResponse())
    updates: list[dict[str, object]] = []
    result = local.pull_model("moondream:1.8b", progress=updates.append)
    assert result["ok"] is True
    assert any(item.get("percent") == 25.0 for item in updates)
    assert any(item.get("status") == "pulling manifest" for item in updates)


def test_background_pull_job_settles(monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    import personal_agent.local_models as local

    monkeypatch.setattr(
        local, "pull_model", lambda *a, **kw: {"ok": True, "message": "done"}
    )
    job = local.start_pull("moondream:1.8b")
    assert job["ok"] is True
    status = local.pull_status(str(job["jobId"]))
    for _ in range(100):
        if status["state"] != "running":
            break
        time.sleep(0.02)
        status = local.pull_status(str(job["jobId"]))
    assert status["state"] == "done"
    assert status["message"] == "done"
    assert local.pull_status("nope")["ok"] is False


def test_second_pull_waits_in_queue(monkeypatch: pytest.MonkeyPatch) -> None:
    import threading
    import time

    import personal_agent.local_models as local

    gate = threading.Event()

    def fake_pull(name: str, **kwargs: object) -> dict[str, object]:
        gate.wait(3)
        return {"ok": True, "message": f"done {name}"}

    monkeypatch.setattr(local, "pull_model", fake_pull)
    first = local.start_pull("first:1b")
    second = local.start_pull("second:1b")
    assert local.pull_status(str(second["jobId"]))["state"] == "queued"
    assert local.pull_status(str(second["jobId"]))["position"] == 1
    gate.set()
    for _ in range(200):
        states = (
            local.pull_status(str(first["jobId"]))["state"],
            local.pull_status(str(second["jobId"]))["state"],
        )
        if states == ("done", "done"):
            break
        time.sleep(0.02)
    assert states == ("done", "done")
