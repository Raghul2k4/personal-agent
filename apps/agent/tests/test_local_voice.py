"""Offline voice endpoint tests."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from personal_agent.api.app import create_app

TOKEN = "voice-token"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("PERSONAL_AGENT_SESSION_TOKEN", TOKEN)
    monkeypatch.setenv("AGENT_DB_PATH", str(tmp_path / "agent.db"))
    return TestClient(create_app())


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


def test_voice_status(client: TestClient) -> None:
    response = client.get("/voice/status", headers=_headers())
    assert response.status_code == 200
    assert set(response.json()) == {"sttAvailable", "ttsEngine"}


def test_transcribe(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "personal_agent.api.app.local_voice.transcribe",
        lambda data, extension=".webm": f"heard {len(data)} bytes",
    )
    audio = base64.b64encode(b"fake-audio").decode()
    response = client.post(
        "/voice/transcribe",
        headers=_headers(),
        json={"audio": audio, "extension": "webm"},
    )
    assert response.status_code == 200
    assert "heard 10 bytes" in response.json()["text"]


def test_synthesize(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "personal_agent.api.app.local_voice.synthesize", lambda text: b"WAVDATA"
    )
    response = client.post(
        "/voice/synthesize", headers=_headers(), json={"text": "hello"}
    )
    assert response.status_code == 200
    assert response.content == b"WAVDATA"
