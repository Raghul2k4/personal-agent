"""Installed-application catalog built from what Windows actually exposes.

The model must never guess which apps exist. This module enumerates:

* every Start Menu entry (classic desktop apps and UWP/MSIX Store apps) via
  ``Get-StartApps``, which is the same list the Windows Start menu shows;
* every ``.lnk`` shortcut in the per-user and all-users Start Menu folders,
  resolved to its target executable when pywin32 is available.

The merged list is cached on disk for a short time so the first request is the
only slow one. Nothing here accepts a path or command from the model: callers
pass a friendly name, and only catalog entries can be launched.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

CACHE_TTL_SECONDS = 900
CACHE_ENV = "AGENT_APP_CACHE"
CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

# Executables that must never be launched through the app catalog. Terminal
# work goes through the separately approved terminal tool.
DENIED_STEMS = frozenset(
    {
        "cmd",
        "powershell",
        "pwsh",
        "regedit",
        "regedt32",
        "taskmgr",
        "control",
        "msconfig",
        "wmic",
        "wscript",
        "cscript",
        "bash",
        "sh",
        "python",
        "pythonw",
        "py",
        "winget",
        "pip",
        "git",
        "cmdkey",
        "net",
        "net1",
        "diskpart",
        "bcdedit",
        "shutdown",
        "runas",
    }
)

# Shortcut names that are documentation, uninstallers or updaters rather than
# something a user means by "open <app>".
_SKIP_NAME = re.compile(
    r"\b(uninstall|readme|manual|help|documentation|website|release notes|"
    r"installation notes|license|changelog|update|updater|repair|reset|modify|"
    r"faq|faqs|frequently asked|what'?s new)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class InstalledApp:
    name: str
    target: str
    kind: str  # "exe" | "shortcut" | "uwp"

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


def cache_path() -> Path:
    override = os.environ.get(CACHE_ENV, "").strip()
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[3] / "data" / "app_catalog.json"


def _normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def _powershell() -> str | None:
    found = shutil.which("powershell")
    if found:
        return found
    candidate = os.path.join(
        os.environ.get("SystemRoot", r"C:\Windows"),
        "System32",
        "WindowsPowerShell",
        "v1.0",
        "powershell.exe",
    )
    return candidate if os.path.isfile(candidate) else None


def _start_apps() -> list[InstalledApp]:
    """Ask Windows for the Start menu list (classic and Store apps)."""
    if sys.platform != "win32":
        return []
    shell = _powershell()
    if not shell:
        return []
    command = (
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
        "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress -Depth 3"
    )
    try:
        completed = subprocess.run(
            [shell, "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            timeout=45,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if completed.returncode != 0:
        return []
    try:
        payload = json.loads(completed.stdout.decode("utf-8", errors="replace"))
    except (ValueError, TypeError):
        return []
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list):
        return []

    apps: list[InstalledApp] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        name = str(item.get("Name") or "").strip()
        app_id = str(item.get("AppID") or "").strip()
        if not name or not app_id or _SKIP_NAME.search(name):
            continue
        lowered = app_id.lower()
        if lowered.endswith((".chm", ".hlp", ".txt", ".url")):
            continue
        # AppIDs come in three shapes:
        #   Package_family!App          -> UWP/MSIX
        #   {KNOWN_FOLDER_GUID}\path    -> classic app, still launched via the shell
        #   Package.Family              -> packaged desktop app (e.g. Telegram)
        # Bare class names (e.g. "CNEventWindowClass") are not launchable, so
        # they are skipped instead of producing a broken catalog entry.
        if (
            "!" in app_id
            or (app_id.startswith("{") and "}" in app_id)
            or "." in app_id
        ):
            apps.append(InstalledApp(name, f"shell:AppsFolder\\{app_id}", "uwp"))
    return apps


def _shortcut_roots() -> list[Path]:
    roots = []
    appdata = os.environ.get("APPDATA", "")
    programdata = os.environ.get("PROGRAMDATA", "")
    if appdata:
        roots.append(Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    if programdata:
        roots.append(Path(programdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    return [root for root in roots if root.is_dir()]


def _shortcut_apps() -> list[InstalledApp]:
    """Resolve Start Menu shortcuts to executables (best effort)."""
    if sys.platform != "win32":
        return []
    try:
        import win32com.client  # type: ignore[import-not-found]
    except ImportError:
        return []
    try:
        shell = win32com.client.Dispatch("WScript.Shell")
    except Exception:
        return []

    apps: list[InstalledApp] = []
    for root in _shortcut_roots():
        for link in root.rglob("*.lnk"):
            name = link.stem.strip()
            if not name or _SKIP_NAME.search(name):
                continue
            try:
                shortcut = shell.CreateShortCut(str(link))
                target = str(shortcut.TargetPath or "").strip()
            except Exception:
                continue
            if not target:
                continue
            if target.lower().endswith(".exe") and os.path.isfile(target):
                stem = Path(target).stem.lower()
                if stem.startswith(("unins", "setup", "update", "install")):
                    continue
                apps.append(InstalledApp(name, target, "exe"))
            elif target.lower().endswith(".lnk"):
                apps.append(InstalledApp(name, target, "shortcut"))
    return apps


def _dedupe(apps: list[InstalledApp]) -> list[InstalledApp]:
    """Collapse duplicate names, preferring a directly launchable executable."""
    rank = {"exe": 0, "uwp": 1, "shortcut": 2}
    chosen: dict[str, InstalledApp] = {}
    for app in apps:
        key = _normalize(app.name)
        if not key:
            continue
        current = chosen.get(key)
        if current is None or rank[app.kind] < rank[current.kind]:
            chosen[key] = app
    return sorted(chosen.values(), key=lambda item: item.name.lower())


def _read_cache() -> list[InstalledApp] | None:
    path = cache_path()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    created = payload.get("createdAt")
    if not isinstance(created, (int, float)) or time.time() - created > CACHE_TTL_SECONDS:
        return None
    entries = payload.get("apps")
    if not isinstance(entries, list):
        return None
    apps: list[InstalledApp] = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        name, target, kind = item.get("name"), item.get("target"), item.get("kind")
        if isinstance(name, str) and isinstance(target, str) and kind in {"exe", "uwp", "shortcut"}:
            apps.append(InstalledApp(name, target, kind))
    return apps or None


def _write_cache(apps: list[InstalledApp]) -> None:
    path = cache_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {"createdAt": time.time(), "apps": [app.to_dict() for app in apps]},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    except OSError:
        pass


def installed_apps(refresh: bool = False) -> list[InstalledApp]:
    """Return the merged, deduplicated catalog (cached on disk)."""
    if not refresh:
        cached = _read_cache()
        if cached is not None:
            return cached
    apps = _dedupe(_start_apps() + _shortcut_apps())
    if apps:
        _write_cache(apps)
    return apps


def _is_denied(app: InstalledApp) -> bool:
    stem = Path(app.target).stem.lower() if app.kind == "exe" else ""
    if stem in DENIED_STEMS:
        return True
    return _normalize(Path(app.target).stem) in DENIED_STEMS


def find_app(query: str) -> InstalledApp | None:
    """Resolve a friendly app name to a catalog entry, or None."""
    wanted = query.strip()
    if not wanted:
        return None
    apps = [app for app in installed_apps() if not _is_denied(app)]
    if not apps:
        return None

    key = _normalize(wanted)
    if not key:
        return None

    def score(app: InstalledApp) -> tuple[int, int]:
        name_key = _normalize(app.name)
        stem_key = _normalize(Path(app.target).stem) if app.kind == "exe" else ""
        if name_key == key or stem_key == key:
            return (0, len(app.name))
        if name_key.startswith(key) or stem_key.startswith(key):
            return (1, len(app.name))
        if key in name_key or key in stem_key:
            return (2, len(app.name))
        # Token overlap handles "obs studio" vs "OBS Studio 30" and
        # "visual studio code" vs "Visual Studio Code".
        tokens = set(re.findall(r"[a-z0-9]+", wanted.lower()))
        name_tokens = set(re.findall(r"[a-z0-9]+", app.name.lower()))
        if tokens and tokens.issubset(name_tokens):
            return (3, len(app.name))
        return (9, len(app.name))

    ranked = sorted(((score(app), app) for app in apps), key=lambda pair: pair[0])
    best_score, best = ranked[0]
    return best if best_score[0] < 9 else None


def search_apps(query: str = "", limit: int = 200) -> list[InstalledApp]:
    """Return catalog entries whose name contains the query."""
    apps = [app for app in installed_apps() if not _is_denied(app)]
    wanted = _normalize(query)
    if wanted:
        apps = [app for app in apps if wanted in _normalize(app.name)]
    return apps[: max(1, min(limit, 500))]


def launch_app(app: InstalledApp) -> str:
    """Start a catalog entry. Returns a short status string or raises OSError."""
    if _is_denied(app):
        raise OSError(f"{app.name} is not launchable through the app catalog")
    if app.kind == "exe":
        if not os.path.isfile(app.target):
            raise OSError(f"{app.name} points at a missing executable")
        subprocess.Popen([app.target], cwd=os.path.dirname(app.target), shell=False)
        return f"launched {Path(app.target).name}"
    if app.kind == "shortcut":
        os.startfile(app.target)  # type: ignore[attr-defined]
        return f"launched {app.name}"
    # UWP/MSIX apps are started through the shell AppsFolder namespace.
    subprocess.Popen(
        ["explorer.exe", app.target],
        shell=False,
        creationflags=CREATE_NO_WINDOW,
    )
    return f"launched {app.name}"
