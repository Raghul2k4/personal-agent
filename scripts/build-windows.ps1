$ErrorActionPreference = "Stop"

# Builds the Windows release: bundle the Python agent, then the Tauri NSIS installer.
$root = Split-Path -Parent $PSScriptRoot
$agentDir = Join-Path $root "apps\agent"
$python = Join-Path $agentDir ".venv\Scripts\python.exe"
$dist = Join-Path $root "apps\agent-dist"
$work = Join-Path $env:TEMP "personal-agent-pyinstaller"

if (-not (Test-Path $python)) {
  throw "Python venv not found at $python. Run the README setup first."
}

Write-Host "== Bundling Python agent =="
Remove-Item -Recurse -Force $dist -ErrorAction SilentlyContinue
Push-Location $agentDir
try {
  & $python -m PyInstaller --noconfirm --clean --onedir --windowed --name agent `
    --distpath $dist --workpath $work --specpath $work `
    --paths (Join-Path $agentDir "src") (Join-Path $agentDir "agent_entry.py")
  if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed with exit code $LASTEXITCODE"
  }
}
finally {
  Pop-Location
}
if (-not (Test-Path (Join-Path $dist "agent\agent.exe"))) {
  throw "Bundled agent.exe was not produced"
}
Write-Host "PASS: Python agent bundled at $dist\agent"

Write-Host "== Building Tauri installer =="
Push-Location (Join-Path $root "apps\desktop")
try {
  npm run tauri build -- --bundles nsis
  if ($LASTEXITCODE -ne 0) {
    throw "tauri build failed with exit code $LASTEXITCODE"
  }
}
finally {
  Pop-Location
}

$installer = Join-Path $root "apps\desktop\src-tauri\target\release\bundle\nsis"
Write-Host "PASS: installer output in $installer"
Get-ChildItem $installer -Filter "*.exe" | Select-Object Name, Length
