param([switch]$SkipTauri)

$ErrorActionPreference = "Stop"

# Reuse an existing local bridge when it is ours and answering with our token.
# Otherwise start one. The token is kept in a gitignored file so a second
# dev.ps1 run can authenticate to the same agent instead of failing with 401.
$root = Split-Path -Parent $PSScriptRoot
$agentDir = Join-Path $root "apps\agent"
$python = Join-Path $agentDir ".venv\Scripts\python.exe"
$tokenFile = Join-Path $root ".dev-token"

if (-not (Test-Path $python)) {
  throw "Python venv not found at $python. Run the setup steps in README.md first."
}

function Get-AgentOwner {
  $listener = Get-NetTCPConnection -LocalPort 8787 -State Listen -ErrorAction SilentlyContinue |
    Select-Object -First 1
  if ($listener) { return [int]$listener.OwningProcess }
  return 0
}

function Test-AgentToken([string]$token) {
  try {
    $response = Invoke-WebRequest -Uri "http://127.0.0.1:8787/settings" `
      -Headers @{ Authorization = "Bearer $token" } -TimeoutSec 3 -UseBasicParsing
    return $response.StatusCode -eq 200
  } catch {
    return $false
  }
}

$token = ""
$agentProcess = $null
$ownerPid = Get-AgentOwner

if ($ownerPid -gt 0) {
  $stored = ""
  if (Test-Path $tokenFile) { $stored = (Get-Content $tokenFile -Raw).Trim() }
  if ($stored -and (Test-AgentToken $stored)) {
    $token = $stored
    Write-Host "Reusing running agent (PID $ownerPid) on port 8787."
  } else {
    $owner = Get-Process -Id $ownerPid -ErrorAction SilentlyContinue
    if ($owner -and $owner.ProcessName -in @("python", "pythonw", "agent")) {
      if ($owner.ProcessName -eq "agent") {
        Write-Host "Port 8787 is held by the installed app's agent (PID $ownerPid)."
        Write-Host "Stopping it for dev mode - close and reopen the installed app later."
      } else {
        Write-Host "Stopping stale dev agent (PID $ownerPid) and starting a fresh one."
      }
      Stop-Process -Id $ownerPid -Force -ErrorAction SilentlyContinue
      Start-Sleep -Seconds 2
    } else {
      throw "Port 8787 is owned by $($owner.ProcessName) (PID $ownerPid). Close that application before running dev.ps1."
    }
  }
}

if (-not $token) {
  $token = [guid]::NewGuid().ToString("N")
  [System.IO.File]::WriteAllText($tokenFile, $token, (New-Object System.Text.UTF8Encoding($false)))
  $env:PERSONAL_AGENT_SESSION_TOKEN = $token
  $env:VITE_AGENT_SESSION_TOKEN = $token
  $agentProcess = Start-Process -FilePath $python `
    -ArgumentList "-m", "personal_agent.api.main" `
    -WorkingDirectory $agentDir -WindowStyle Hidden -PassThru

  $ready = $false
  for ($i = 0; $i -lt 45; $i++) {
    Start-Sleep -Seconds 1
    if ($agentProcess.HasExited) {
      throw "Agent process exited during startup (code $($agentProcess.ExitCode))."
    }
    if (Test-AgentToken $token) { $ready = $true; break }
  }
  if (-not $ready) {
    throw "Agent on port 8787 did not accept the dev token. Check another process owns the port."
  }
  Write-Host "Started agent PID $($agentProcess.Id) on port 8787."
}

$env:PERSONAL_AGENT_SESSION_TOKEN = $token
$env:VITE_AGENT_SESSION_TOKEN = $token

# A stale Vite dev server on 1420 makes Tauri's beforeDevCommand fail. Reclaim
# only a vite process; never kill an unrelated application.
$webListener = Get-NetTCPConnection -LocalPort 1420 -State Listen -ErrorAction SilentlyContinue |
  Select-Object -First 1
if ($webListener) {
  $webOwner = Get-Process -Id $webListener.OwningProcess -ErrorAction SilentlyContinue
  $webCommand = (Get-CimInstance Win32_Process -Filter "ProcessId = $($webListener.OwningProcess)" -ErrorAction SilentlyContinue).CommandLine
  if ($webOwner -and $webOwner.ProcessName -eq "node" -and $webCommand -match "vite") {
    Write-Host "Stopping stale Vite server (PID $($webOwner.Id)) on port 1420."
    Stop-Process -Id $webOwner.Id -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 2
  } else {
    throw "Port 1420 is in use by $($webOwner.ProcessName). Close it before running dev.ps1."
  }
}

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

  $desktopDir = Join-Path $root "apps\desktop"
  Push-Location $desktopDir
  try {
    if (-not $SkipTauri) {
      npm run tauri dev
    }
  }
  finally {
    Pop-Location
  }
}
finally {
  # Only stop the agent we started when an interactive dev session ran.
  # -SkipTauri is for diagnostics and intentionally leaves the agent up.
  if (-not $SkipTauri -and $agentProcess -and -not $agentProcess.HasExited) {
    Stop-Process -Id $agentProcess.Id -Force -ErrorAction SilentlyContinue
  }
}
