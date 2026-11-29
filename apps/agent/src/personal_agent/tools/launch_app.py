"""Permission-controlled application launcher.

The model supplies an application *name* only — never a path, arguments, or a
shell command. Names are resolved from the installed-application catalog
(Start Menu + Store apps), then from Windows registered App Paths and PATH.
Dangerous host utilities are denied. Every launch is a sensitive action and
still goes through the approval gate.
"""

from __future__ import annotations

import os
import shutil
import time

from .app_catalog import InstalledApp, find_app, launch_app
from .base import Tool, ToolDefinition, ToolResult

ALLOWED_APPS = {
    "notepad": "notepad.exe",
    "calc": "calc.exe",
    "calculator": "calc.exe",
    "paint": "mspaint.exe",
    "explorer": "explorer.exe",
    "file explorer": "explorer.exe",
    "files": "explorer.exe",
    "settings": "SystemSettings.exe",
    "edge": "msedge.exe",
    "chrome": "chrome.exe",
    "firefox": "firefox.exe",
    "vscode": "Code.exe",
    "code": "Code.exe",
    "word": "WINWORD.EXE",
    "excel": "EXCEL.EXE",
    "powerpoint": "POWERPNT.EXE",
    "outlook": "OUTLOOK.EXE",
    "teams": "ms-teams.exe",
    "spotify": "Spotify.exe",
    "discord": "Discord.exe",
    "telegram": "Telegram.exe",
}

# These must never be reachable through the app launcher, even if the model
# asks for them by name. Terminal execution is the separately approved path.
DENIED = {
    "cmd", "cmd.exe", "powershell", "powershell.exe", "pwsh", "pwsh.exe",
    "regedit", "regedit.exe", "regedt32", "taskmgr", "taskmgr.exe",
    "control", "control.exe", "msconfig", "msconfig.exe", "wmic",
    "wscript", "cscript", "bash", "sh", "python", "python.exe", "py",
    "winget", "pip", "git", "git.exe", "cmdkey", "net", "net.exe",
}

BUILTIN_DIRS = [
    os.environ.get("WINDIR", r"C:\Windows"),
    os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "System32"),
    os.environ.get("ProgramFiles", r"C:\Program Files"),
    os.path.join(
        os.environ.get("ProgramFiles", r"C:\Program Files"),
        "Google",
        "Chrome",
        "Application",
    ),
    os.environ.get("APPDATA", ""),  # Roaming: Spotify, Telegram, Discord live here
    os.environ.get("LOCALAPPDATA", ""),
]


def _safe_name(app: str) -> str:
    return app.strip().lower().removesuffix(".exe")


def _from_registry(name: str) -> str | None:
    try:
        import winreg
    except ImportError:
        return None
    candidates = [name, name.replace(" ", "")]
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for candidate in candidates:
            try:
                key = winreg.OpenKey(
                    root,
                    rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{candidate}.exe",
                )
                value, _ = winreg.QueryValueEx(key, None)
                return str(value).strip('"')
            except OSError:
                continue
        # Dynamic fallback: scan registered App Paths subkeys for a substring match
        # (e.g. "visual studio code" or "obs" -> matching installed exe).
        try:
            app_paths = winreg.OpenKey(
                root, r"Software\Microsoft\Windows\CurrentVersion\App Paths"
            )
            index = 0
            while True:
                try:
                    subkey_name = winreg.EnumKey(app_paths, index)
                    index += 1
                except OSError:
                    break
                stem = subkey_name.lower().removesuffix(".exe")
                if stem == name or stem == name.replace(" ", "") or (
                    len(name) >= 3 and name.replace(" ", "") in stem
                ):
                    try:
                        sub = winreg.OpenKey(app_paths, subkey_name)
                        value, _ = winreg.QueryValueEx(sub, None)
                        resolved = str(value).strip('"')
                        if resolved.lower().endswith(".exe"):
                            return resolved
                    except OSError:
                        continue
        except OSError:
            continue
    return None


def _locate(candidate: str) -> str:
    """Resolve a bare executable name to a real path where possible."""
    if os.path.isabs(candidate):
        return candidate
    found = shutil.which(candidate)
    if found:
        return found
    for directory in BUILTIN_DIRS:
        if not directory:
            continue
        direct = os.path.join(directory, candidate)
        if os.path.isfile(direct):
            return direct
        for subdir in (
            "Google\\Chrome\\Application",
            "Microsoft\\Edge\\Application",
            "Microsoft VS Code\\bin",
            "Mozilla Firefox",
            "Spotify",
        ):
            nested = os.path.join(directory, subdir, candidate)
            if os.path.isfile(nested):
                return nested
    return candidate


def _reject_reason(app: str) -> str | None:
    """Return why a name is unsafe to resolve, or None when it is fine."""
    name = _safe_name(app)
    if not name:
        return "empty application name"
    if name in DENIED:
        return "that application is blocked"
    # Never accept paths, flags, or shell metacharacters from the model. A name
    # is only a lookup key, but rejecting these keeps the boundary explicit.
    if any(part in name for part in ("\\", "/", "..", "&", "|", ";", ":", '"', "'")):
        return "paths and shell characters are not accepted"
    # "whatsapp --evil" or "notepad.exe /x" are argument injection attempts, not
    # friendly names. A plain hyphen inside a name (7-Zip) is still fine.
    if any(word.startswith("-") or "=" in word for word in name.split()):
        return "arguments are not accepted"
    if ".exe" in name and not name.endswith(".exe"):
        return "arguments are not accepted"
    words = name.split()
    if any(word in DENIED for word in words):
        return "that application is blocked"
    return None


def resolve_app_entry(app: str) -> InstalledApp | None:
    """Resolve a friendly app name to something launchable, or None."""
    if _reject_reason(app) is not None:
        return None
    name = _safe_name(app)

    executable = ALLOWED_APPS.get(name)
    if executable is None:
        executable = _from_registry(name)
    if executable is None:
        compact = name.replace(" ", "")
        executable = shutil.which(f"{compact}.exe") or shutil.which(f"{name}.exe")
    if executable:
        if not executable.lower().endswith(".exe"):
            return None
        located = _locate(executable)
        # Registry entries are absolute paths and are trusted as given; a bare
        # name the allowlist could not locate is stale, so try the catalog.
        if os.path.isabs(located) or os.path.isfile(located):
            return InstalledApp(app.strip(), located, "exe")
        return find_app(app)

    # Finally consult the real installed-app catalog (Start Menu + Store apps).
    return find_app(app)


def resolve_app(app: str) -> str | None:
    """Resolve a friendly app name to a launch target, or None if not allowed."""
    entry = resolve_app_entry(app)
    return entry.target if entry is not None else None


def _current_titles() -> set[str]:
    try:
        from .windows import _windows

        return {title for _, title in _windows()}
    except Exception:
        return set()


def _wait_for_window(name: str, before: set[str], timeout: float = 10.0) -> str:
    """Wait for a launched app to show a window and return its current title.

    The model needs the real title to pass as ``window`` on later UI calls.
    Resolution is delegated to the shared Win32 resolver so an app that was
    already running, or one whose window keeps a generic title, still resolves.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            from .windows import resolve_window

            match = resolve_window(name)
        except Exception:
            match = None
        if match is not None:
            return match[1]
        time.sleep(0.4)
    # Fall back to "a window that did not exist before" so the caller still gets
    # something usable when the title does not contain the app name at all.
    try:
        from .windows import _windows

        for _, title in _windows():
            if title not in before:
                return title
    except Exception:
        pass
    return ""


class LaunchApplicationTool(Tool):
    definition = ToolDefinition(
        name="launch_application",
        description=(
            "Launch an installed Windows application by name. This includes "
            "classic desktop apps and Microsoft Store apps (WhatsApp, Notion, "
            "Slack, Telegram, Spotify, OBS, ...). Call list_installed_apps first "
            "when you are not sure of the exact name. No paths or arguments."
        ),
        parameters={
            "type": "object",
            "properties": {
                "app": {
                    "type": "string",
                    "description": "Name of an installed application.",
                }
            },
            "required": ["app"],
            "additionalProperties": False,
        },
        action_class="execute",
    )

    def scope_allowed(self, args: dict[str, object]) -> bool:
        app = args.get("app")
        return isinstance(app, str) and resolve_app_entry(app) is not None

    def risk_for(self, args: dict[str, object]) -> str:
        return "sensitive"

    def resource_for(self, args: dict[str, object]) -> str:
        return str(args.get("app", "")).strip()

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        requested = str(args.get("app", ""))
        entry = resolve_app_entry(requested)
        if entry is None:
            reason = _reject_reason(requested)
            detail = f" ({reason})" if reason else ""
            return ToolResult(
                False,
                f"No installed application matches {requested!r}{detail}. "
                "Call list_installed_apps to see the exact names available.",
            )
        before = _current_titles()
        try:
            message = launch_app(entry)
        except OSError as exc:
            return ToolResult(False, f"could not launch {entry.name}: {exc}")
        title = _wait_for_window(entry.name, before)
        if title:
            return ToolResult(
                True,
                f"{message}. Window: {title!r}. Use ui_automation with "
                f"window={title!r} to control it.",
            )
        return ToolResult(
            True,
            f"{message}. No window appeared within 10s — call window_control "
            "action='list' to see whether it opened.",
        )
