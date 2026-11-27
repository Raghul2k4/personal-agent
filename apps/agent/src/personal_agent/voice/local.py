"""Offline speech-to-text and text-to-speech.

STT uses faster-whisper (small model, int8 CPU). TTS uses a local Piper voice
when configured, otherwise the Windows SAPI voice through PowerShell — both
work with no network connection.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import wave
from pathlib import Path


def stt_status() -> bool:
    try:
        import faster_whisper  # noqa: F401

        return True
    except ImportError:
        return False


def tts_engine() -> str:
    path = os.environ.get("PIPER_MODEL_PATH", "").strip()
    if path and Path(path).is_file():
        return "piper"
    return "windows-sapi"


def transcribe(data: bytes, extension: str = ".webm") -> str:
    if not stt_status():
        raise RuntimeError("faster-whisper is not installed. Download it from the model library.")
    suffix = extension if extension.startswith(".") else ".webm"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as handle:
        handle.write(data)
        path = handle.name
    try:
        from faster_whisper import WhisperModel

        model = WhisperModel("small", device="cpu", compute_type="int8")
        segments, _info = model.transcribe(path, beam_size=5)
        return "".join(segment.text for segment in segments).strip()
    finally:
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            pass


def _synthesize_piper(text: str, model_path: str) -> bytes:
    from piper import PiperVoice

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as handle:
        output = handle.name
    try:
        voice = PiperVoice.load(model_path)
        with wave.open(output, "wb") as wav:
            voice.synthesize(text, wav)
        return Path(output).read_bytes()
    finally:
        Path(output).unlink(missing_ok=True)


def _synthesize_sapi(text: str) -> bytes:
    with tempfile.NamedTemporaryFile(
        suffix=".txt", delete=False, mode="w", encoding="utf-8"
    ) as handle:
        handle.write(text)
        text_path = handle.name
    output = text_path + ".wav"
    script = (
        "Add-Type -AssemblyName System.Speech; "
        "$t = Get-Content -Raw -LiteralPath '" + text_path + "'; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$s.SetOutputToWaveFile('" + output + "'); $s.Speak($t); $s.Dispose()"
    )
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", script],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if result.returncode != 0 or not Path(output).exists():
            raise RuntimeError(result.stderr[-300:] or "Speech synthesis failed")
        return Path(output).read_bytes()
    finally:
        Path(text_path).unlink(missing_ok=True)
        Path(output).unlink(missing_ok=True)


def synthesize(text: str) -> bytes:
    if not text.strip():
        raise ValueError("No text to speak")
    engine = tts_engine()
    if engine == "piper":
        return _synthesize_piper(text, os.environ["PIPER_MODEL_PATH"])
    return _synthesize_sapi(text)
