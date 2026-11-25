$ErrorActionPreference = "Stop"

Write-Host "== TypeScript checks =="
npm run typecheck
npm run lint
npm run build

Write-Host "== Python checks =="
$agentDir = Join-Path $PSScriptRoot "..\apps\agent"
Push-Location $agentDir
try {
  .\.venv\Scripts\python.exe -m pytest
  .\.venv\Scripts\python.exe -m ruff check .
}
finally {
  Pop-Location
}

Write-Host "All checks passed."
