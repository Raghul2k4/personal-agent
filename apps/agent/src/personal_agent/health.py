"""Health probe shared by the FastAPI bridge (Slice 1) and smoke tests."""


def probe() -> dict[str, str]:
    """Return the minimal health payload used to verify the runtime is alive."""
    return {"status": "ok"}
