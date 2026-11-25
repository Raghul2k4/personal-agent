"""Slice 0 smoke test: proves the Python runtime and test runner work."""

from personal_agent import __version__
from personal_agent.health import probe


def test_version_is_exposed() -> None:
    assert isinstance(__version__, str)
    assert __version__


def test_health_probe_reports_ok() -> None:
    assert probe() == {"status": "ok"}
