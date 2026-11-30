"""Installed-app catalog and launcher tests (no real PowerShell/launching)."""

from __future__ import annotations

import asyncio

import pytest

from personal_agent.tools import app_catalog
from personal_agent.tools.app_catalog import InstalledApp
from personal_agent.tools.launch_app import LaunchApplicationTool, resolve_app_entry
from personal_agent.tools.list_apps import ListInstalledAppsTool

APPS = [
    InstalledApp("WhatsApp", r"shell:AppsFolder\5319275A.WhatsAppDesktop!App", "uwp"),
    InstalledApp("Visual Studio Code", r"C:\Apps\VSCode\Code.exe", "exe"),
    InstalledApp("OBS Studio", r"C:\Apps\OBS\obs64.exe", "exe"),
    InstalledApp("Command Prompt", r"C:\Windows\System32\cmd.exe", "exe"),
    InstalledApp("Notepad", r"C:\Windows\System32\notepad.exe", "exe"),
]


@pytest.fixture(autouse=True)
def fake_catalog(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        app_catalog, "installed_apps", lambda refresh=False: list(APPS)
    )


def test_find_app_matches_friendly_names() -> None:
    assert app_catalog.find_app("WhatsApp") == APPS[0]
    assert app_catalog.find_app("whats") == APPS[0]
    assert app_catalog.find_app("code") == APPS[1]
    assert app_catalog.find_app("obs") == APPS[2]
    assert app_catalog.find_app("obs studio") == APPS[2]


def test_find_app_rejects_blocked_and_unknown() -> None:
    # "Command Prompt" is in the catalog but its target is a blocked utility.
    assert app_catalog.find_app("command prompt") is None
    assert app_catalog.find_app("cmd") is None
    assert app_catalog.find_app("definitely not installed") is None
    assert app_catalog.find_app("") is None


def test_launch_dispatches_by_kind(monkeypatch: pytest.MonkeyPatch) -> None:
    launched: list[list[str]] = []
    monkeypatch.setattr(
        app_catalog.subprocess,
        "Popen",
        lambda args, **kwargs: launched.append(list(args)),
    )
    assert "launched WhatsApp" in app_catalog.launch_app(APPS[0])
    assert launched[0][0].lower().endswith("explorer.exe")
    assert launched[0][1].startswith("shell:AppsFolder\\")


def test_launch_refuses_blocked_app(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(OSError):
        app_catalog.launch_app(APPS[3])


def test_resolve_app_entry_uses_catalog_for_store_apps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "personal_agent.tools.launch_app._from_registry", lambda name: None
    )
    entry = resolve_app_entry("whatsapp")
    assert entry is not None
    assert entry.kind == "uwp"
    # Paths and arguments are still rejected before any lookup.
    assert resolve_app_entry(r"C:\Windows\System32\cmd.exe") is None
    assert resolve_app_entry("whatsapp --evil") is None


def test_stale_allowlist_falls_back_to_catalog(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "personal_agent.tools.launch_app._locate", lambda candidate: candidate
    )
    monkeypatch.setattr(
        "personal_agent.tools.launch_app.find_app",
        lambda name: APPS[0] if name.lower() == "spotify" else None,
    )
    entry = resolve_app_entry("spotify")
    assert entry is not None
    assert entry.kind == "uwp"


def test_launch_tool_reports_window_title(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "personal_agent.tools.launch_app.find_app",
        lambda name: APPS[0] if name.lower() == "whatsapp" else None,
    )
    monkeypatch.setattr(
        "personal_agent.tools.launch_app.launch_app", lambda entry: "launched WhatsApp"
    )
    monkeypatch.setattr(
        "personal_agent.tools.launch_app._current_titles", lambda: {"Desktop"}
    )
    monkeypatch.setattr(
        "personal_agent.tools.launch_app._wait_for_window",
        lambda name, before, timeout=10.0: "WhatsApp",
    )
    result = asyncio.run(LaunchApplicationTool().execute({"app": "WhatsApp"}))
    assert result.ok is True
    assert "Window: 'WhatsApp'" in result.message
    assert "ui_automation" in result.message


def test_wait_for_window_prefers_new_app_window_over_existing_tab(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from personal_agent.tools import launch_app as launcher

    before = {"Spotify - Web Player - Google Chrome"}
    windows = [
        (1, "Spotify - Web Player - Google Chrome"),
        (2, "Spotify Free"),
    ]
    monkeypatch.setattr("personal_agent.tools.windows._windows", lambda: windows)
    monkeypatch.setattr("personal_agent.tools.windows._window_rank", lambda h, t: (0, 0, 0))

    assert launcher._wait_for_window("Spotify", before, timeout=0.5) == "Spotify Free"


def test_wait_for_window_ignores_unrelated_new_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from personal_agent.tools import launch_app as launcher

    before = {"Desktop"}
    windows = [(1, "Desktop"), (2, "Reddit - Google Chrome")]
    monkeypatch.setattr("personal_agent.tools.windows._windows", lambda: windows)

    assert launcher._wait_for_window("Spotify", before, timeout=0.2) == ""


def test_list_installed_apps_filters_and_hides_blocked() -> None:
    result = asyncio.run(ListInstalledAppsTool().execute({"query": "whats"}))
    assert result.ok is True
    assert "WhatsApp" in result.message
    assert "OBS Studio" not in result.message

    all_apps = asyncio.run(ListInstalledAppsTool().execute({}))
    assert "Visual Studio Code" in all_apps.message
    assert "Command Prompt" not in all_apps.message
