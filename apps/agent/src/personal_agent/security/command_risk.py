"""PowerShell command risk classification.

Fail-closed: anything not explicitly recognised as low risk is at least sensitive.
Compound commands are classified by their highest-risk segment, so
`Get-Date; Remove-Item ...` is destructive, not low.
"""

from __future__ import annotations

import re

LOW_VERBS = frozenset(
    {
        "get-date",
        "get-childitem",
        "get-content",
        "get-process",
        "get-location",
        "get-item",
        "get-help",
        "select-object",
        "where-object",
        "sort-object",
        "format-table",
        "write-output",
        "write-host",
        "echo",
        "cd",
        "pwd",
        "ls",
        "dir",
        "whoami",
        "date",
        "type",
    }
)

DESTRUCTIVE_VERBS = frozenset(
    {
        "remove-item",
        "remove",
        "del",
        "erase",
        "rd",
        "rmdir",
        "rm",
        "clear-content",
        "format-volume",
        "stop-process",
        "taskkill",
        "kill",
        "shutdown",
        "restart-computer",
        "stop-computer",
        "set-executionpolicy",
        "reg",
    }
)

SENSITIVE_VERBS = frozenset(
    {
        "set-content",
        "add-content",
        "new-item",
        "copy-item",
        "move-item",
        "rename-item",
        "start-process",
        "invoke-webrequest",
        "invoke-restmethod",
        "curl",
        "wget",
        "python",
        "python3",
        "pip",
        "npm",
        "node",
        "git",
        "powershell",
        "pwsh",
        "cmd",
        "bash",
    }
)

RISK_ORDER = {"low": 0, "sensitive": 1, "destructive": 2, "admin": 3}
_SEPARATORS = re.compile(r"[;|\n&]+")
_ENCODED = re.compile(r"-(encodedcommand|enc|e)\b", re.IGNORECASE)


def _segments(command: str) -> list[str]:
    return [segment.strip() for segment in _SEPARATORS.split(command) if segment.strip()]


def _verb(segment: str) -> str:
    tokens = segment.lstrip("@").split()
    if not tokens:
        return ""
    return tokens[0].strip("\"'`").lower()


def classify(command: str) -> str:
    """Return low, sensitive, destructive, or admin for a PowerShell command."""
    if not command or not command.strip():
        return "sensitive"
    if _ENCODED.search(command):
        return "destructive"

    risk = "low"
    for segment in _segments(command):
        verb = _verb(segment)
        if not verb:
            continue
        if verb in DESTRUCTIVE_VERBS or verb.startswith("remove-"):
            segment_risk = "destructive"
        elif verb in SENSITIVE_VERBS or verb.startswith(("set-", "new-", "copy-", "move-")):
            segment_risk = "sensitive"
        elif verb in LOW_VERBS or verb.startswith("get-"):
            segment_risk = "low"
        else:
            segment_risk = "sensitive"  # unknown verbs are not trusted
        if RISK_ORDER[segment_risk] > RISK_ORDER[risk]:
            risk = segment_risk
    return risk
