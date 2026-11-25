$ErrorActionPreference = "Stop"

# Start the local Python bridge with a fresh session token, then launch Tauri.
# The native app reads the token from the process environment (never the webview).
# VITE_AGENT_SESSION_TOKEN is only for the optional browser preview at
# http://localhost:1420 and is not used by the Tauri runtime.
$env:PERSONAL_AGENT_SESSION_TOKEN = [guid]::NewGuid().ToString("N")
$env:VITE_AGENT_SESSION_TOKEN = $env:PERSONAL_AGENT_SESSION_TOKEN

# Refuse to start if a stale bridge already owns the port. Otherwise dev.ps1
# launches a second process that silently fails to bind, and the UI talks to
# the stale one with old code/config.
$listener = Get-NetTCPConnection -LocalPort 8787 -State Listen -ErrorAction SilentlyContinue
if ($listener) {
  $owner = Get-Process -Id $listener.OwningProcess -ErrorAction SilentlyContinue
  throw "Port 8787 is already in use by $($owner.ProcessName) (PID $($listener.OwningProcess)). Stop that process before running dev.ps1."
}

$agentDir = Join-Path $PSScriptRoot "..\apps\agent"
$python = Join-Path $agentDir ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
  throw "Python venv not found at $python. Run the setup steps in README.md first."
}

$agentProcess = Start-Process -FilePath $python `
  -ArgumentList "-m", "personal_agent.api.main" `
  -WorkingDirectory $agentDir -WindowStyle Hidden -PassThru

try {
  # rustc's MSVC toolchain needs link.exe from Visual Studio Build Tools.
  $vcvars = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
  if (-not (Test-Path $vcvars)) {
    throw "vcvars64.bat not found at $vcvars. Install Visual Studio Build Tools 2022 with the C++ build tools workload."
  }
  $envDump = & cmd.exe /c "`"$vcvars`" && set"
  foreach ($line in $envDump) {
    if ($line -match '^([^=]+)=(.*)$') {
      [Environment]::SetEnvironmentVariable($matches[1], $matches[2], "Process")
    }
  }

  $desktopDir = Join-Path $PSScriptRoot "..\apps\desktop"
  Push-Location $desktopDir
  try {
    npm run tauri dev
  }
  finally {
    Pop-Location
  }
}
finally {
  if (-not $agentProcess.HasExited) {
    Stop-Process -Id $agentProcess.Id -Force -ErrorAction SilentlyContinue
  }
}
