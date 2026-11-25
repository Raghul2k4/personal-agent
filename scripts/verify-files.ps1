$ErrorActionPreference = "Stop"

# Slice 5 verification: scoped search/read with a real registry and audit trail.
$root = Join-Path $env:TEMP "personal-agent-files-verify"
New-Item -ItemType Directory -Force -Path $root | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $root "private") | Out-Null
[System.IO.File]::WriteAllText((Join-Path $root "notes.txt"), "hello notes")
[System.IO.File]::WriteAllText((Join-Path $root "data.csv"), "a,b")
[System.IO.File]::WriteAllText((Join-Path (Join-Path $root "private") "secret.txt"), "hidden")
[System.IO.File]::WriteAllText((Join-Path $env:TEMP "personal-agent-outside.txt"), "outside")

$env:VERIFY_ROOT = $root
$env:AGENT_ALLOWED_ROOTS = $root
$env:AGENT_EXCLUDED_PATHS = Join-Path $root "private"
$env:AGENT_DB_PATH = Join-Path $env:TEMP "personal-agent-files-verify.db"
if (Test-Path $env:AGENT_DB_PATH) {
  Remove-Item $env:AGENT_DB_PATH -Force
}

$python = Join-Path $PSScriptRoot "..\apps\agent\.venv\Scripts\python.exe"
Push-Location (Join-Path $PSScriptRoot "..\apps\agent")
try {
  @'
import asyncio, json, os
from pathlib import Path
from personal_agent.runtime import registry
from personal_agent.security.audit import list_audit
from personal_agent.storage.database import initialize, open_database

root = Path(os.environ["VERIFY_ROOT"])
initialize()

async def run():
    prepared = registry.prepare("search_files", json.dumps({"query": "txt"}))
    result = await registry.finish(prepared, None)
    print("SEARCH:", result.message)
    assert result.ok and "notes.txt" in result.message
    assert "secret.txt" not in result.message

    prepared = registry.prepare("read_file", json.dumps({"path": str(root / "notes.txt")}))
    result = await registry.finish(prepared, None)
    print("READ:", result.message.strip().encode("ascii", "replace").decode())
    assert result.ok and "hello notes" in result.message

    outside = root.parent / "personal-agent-outside.txt"
    prepared = registry.prepare("read_file", json.dumps({"path": str(outside)}))
    assert not prepared.decision.allowed
    print("DENIED:", prepared.decision.reason)

    with open_database() as connection:
        decisions = [row["decision"] for row in list_audit(connection)]
    print("AUDIT:", decisions)
    assert "deny" in decisions

asyncio.run(run())
'@ | & $python -
  if ($LASTEXITCODE -ne 0) {
    throw "file tool verification failed with exit code $LASTEXITCODE"
  }
  Write-Host "PASS: allowed search/read succeeded; outside path denied and audited"
}
finally {
  Pop-Location
}
