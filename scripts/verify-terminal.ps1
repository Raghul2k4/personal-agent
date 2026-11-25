$ErrorActionPreference = "Stop"

# Slice 7 verification: risk classification, confined execution, approval, timeout.
$root = Join-Path $env:TEMP "personal-agent-terminal-verify"
New-Item -ItemType Directory -Force -Path $root | Out-Null

$env:VERIFY_ROOT = $root
$env:AGENT_ALLOWED_ROOTS = $root
$env:AGENT_TERMINAL_CWD = $root
$env:AGENT_DB_PATH = Join-Path $env:TEMP "personal-agent-terminal-verify.db"
if (Test-Path $env:AGENT_DB_PATH) {
  Remove-Item $env:AGENT_DB_PATH -Force
}

$python = Join-Path $PSScriptRoot "..\apps\agent\.venv\Scripts\python.exe"
Push-Location (Join-Path $PSScriptRoot "..\apps\agent")
try {
  @'
import asyncio, json, os
from personal_agent.runtime import registry
from personal_agent.security.command_risk import classify
from personal_agent.storage.database import initialize

initialize()

async def run():
    low = registry.prepare("run_terminal", json.dumps({"command": "Get-Date"}))
    print("LOW_RISK:", low.risk, "approval:", low.approval is not None)
    assert low.risk == "low" and low.approval is None

    result = await registry.finish(low, None)
    print("LOW_RESULT:", result.message.strip().encode("ascii", "replace").decode())
    assert result.ok

    risky = registry.prepare("run_terminal", json.dumps({"command": "Remove-Item a.txt"}))
    print("DESTRUCTIVE_RISK:", risky.risk, "approval:", risky.approval is not None)
    assert risky.risk == "destructive" and risky.approval is not None
    # Do not execute the destructive command: only prove the gate exists.

    outside = registry.prepare(
        "run_terminal",
        json.dumps({"command": "Get-Date", "working_directory": os.path.dirname(os.environ["VERIFY_ROOT"])}),
    )
    assert not outside.decision.allowed
    print("OUTSIDE_CWD:", outside.decision.reason)

asyncio.run(run())
'@ | & $python -
  if ($LASTEXITCODE -ne 0) {
    throw "terminal verification failed with exit code $LASTEXITCODE"
  }
  Write-Host "PASS: low-risk command ran; destructive command gated; outside cwd denied"
}
finally {
  Pop-Location
}
