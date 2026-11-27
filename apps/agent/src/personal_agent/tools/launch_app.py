"""Permission-controlled application launcher.

The model supplies an application *name* only — never a path, arguments, or a
shell command. Names are resolved from a small built-in map, then from Windows
registered App Paths and PATH. Dangerous host utilities are denied. Every launch
is a sensitive action and still goes through the approval gate.
"""

from __future__ import annotations

import os
import shutil
import subprocess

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
    os.environ.get("LOCALAPPDATA", ""),
]


def _safe_name(app: str) -> str:
    return app.strip().lower().replace(".exe", "")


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


def resolve_app(app: str) -> str | None:
    """Resolve a friendly app name to an executable, or None if not allowed."""
    name = _safe_name(app)
    if not name or name in DENIED:
        return None
    # Never accept paths, flags, or shell metacharacters from the model.
    if any(part in name for part in ("\\", "/", "..", "-", "&", "|", ";", ":", '"', "'")):
        return None
    # Reject multi-word inputs that contain any denied token (e.g. "cmd prompt").
    words = name.split()
    if any(word in DENIED for word in words):
        return None

    executable = ALLOWED_APPS.get(name)
    if executable is None:
        executable = _from_registry(name)
    if executable is None:
        compact = name.replace(" ", "")
        executable = shutil.which(f"{compact}.exe") or shutil.which(f"{name}.exe")
    if not executable:
        return None
    # A resolved result must be an executable, not an arbitrary string.
    if not executable.lower().endswith(".exe"):
        return None
    return _locate(executable)


class LaunchApplicationTool(Tool):
    definition = ToolDefinition(
        name="launch_application",
        description=(
            "Launch an installed Windows application by name (for example "
            "'chrome', 'notepad', 'vscode', 'spotify'). No paths or arguments."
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
        return isinstance(app, str) and resolve_app(app) is not None

    def risk_for(self, args: dict[str, object]) -> str:
        return "sensitive"

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        executable = resolve_app(str(args.get("app", "")))
        if executable is None:
            return ToolResult(
                False,
                "That application is not available or is not allowed. "
                "Use a simple app name such as 'chrome' or 'notepad'.",
            )
        try:
            subprocess.Popen([executable], shell=False)
        except OSError as exc:
            return ToolResult(False, f"could not launch {executable}: {exc}")
        return ToolResult(True, f"launched {os.path.basename(executable)}")
