$ErrorActionPreference = "Stop"

# Slice 1 end-to-end verification: real Python bridge + real Rust command.
$env:PERSONAL_AGENT_SESSION_TOKEN = [guid]::NewGuid().ToString("N")
$env:AGENT_BASE_URL = "http://127.0.0.1:8787"
# Deterministic provider keeps this verification offline and free.
$env:AGENT_PROVIDER = "mock"
$env:AGENT_DB_PATH = Join-Path $env:TEMP "personal-agent-verify.db"
if (Test-Path $env:AGENT_DB_PATH) {
  Remove-Item $env:AGENT_DB_PATH -Force
}

$agentDir = Join-Path $PSScriptRoot "..\apps\agent"
$python = Join-Path $agentDir ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
  throw "Python venv not found at $python. Run README setup first."
}

$agentProcess = Start-Process -FilePath $python `
  -ArgumentList "-m", "personal_agent.api.main" `
  -WorkingDirectory $agentDir -WindowStyle Hidden -PassThru

try {
  $ready = $false
  for ($i = 0; $i -lt 40; $i++) {
    try {
      $health = Invoke-RestMethod -Uri "$env:AGENT_BASE_URL/health" -TimeoutSec 2
      if ($health.status -eq "ok") {
        $ready = $true
        break
      }
    }
    catch {
      Start-Sleep -Milliseconds 500
    }
  }
  if (-not $ready) {
    throw "Python bridge did not become ready"
  }
  Write-Host "PASS: /health is reachable on loopback"

  $headers = @{ Authorization = "Bearer $env:PERSONAL_AGENT_SESSION_TOKEN" }
  $body = @{ message = "hello" } | ConvertTo-Json
  $reply = Invoke-RestMethod -Method Post -Uri "$env:AGENT_BASE_URL/chat" `
    -Headers $headers -Body $body -ContentType "application/json"
  if ($reply.reply -ne "echo: hello" -or -not $reply.conversationId) {
    throw "Unexpected /chat response: $($reply | ConvertTo-Json)"
  }
  Write-Host "PASS: authenticated /chat returns the camelCase echo contract and a conversation id"

  $history = Invoke-RestMethod -Uri "$env:AGENT_BASE_URL/conversations/$($reply.conversationId)/messages" -Headers $headers
  if ($history.Count -ne 2 -or $history[0].content -ne "hello" -or $history[1].content -ne "echo: hello") {
    throw "Unexpected history: $($history | ConvertTo-Json)"
  }
  Write-Host "PASS: both sides of the turn are persisted"

  # The Activity Center tracks streamed (UI) turns, so exercise that path.
  Invoke-WebRequest -Method Post -Uri "$env:AGENT_BASE_URL/chat/stream" `
    -Headers $headers -Body '{"message":"track me"}' -ContentType "application/json" `
    -UseBasicParsing | Out-Null

  $tasks = Invoke-RestMethod -Uri "$env:AGENT_BASE_URL/tasks" -Headers $headers
  if ($tasks.Count -lt 1) {
    throw "task list is empty after a chat turn"
  }
  $detail = Invoke-RestMethod -Uri "$env:AGENT_BASE_URL/tasks/$($tasks[0].id)" -Headers $headers
  if ($detail.steps.Count -lt 3) {
    throw "task detail is missing execution steps"
  }
  Write-Host "PASS: task state and steps are exposed for the Activity Center"

  $rejected = $false
  try {
    Invoke-WebRequest -Method Post -Uri "$env:AGENT_BASE_URL/chat" `
      -Body $body -ContentType "application/json" -TimeoutSec 5 | Out-Null
  }
  catch {
    $rejected = ($_.Exception.Response.StatusCode.value__ -eq 401)
  }
  if (-not $rejected) {
    throw "Unauthenticated /chat was not rejected with 401"
  }
  Write-Host "PASS: unauthenticated /chat is rejected with 401"

  $vcvars = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
  if (-not (Test-Path $vcvars)) {
    throw "vcvars64.bat not found at $vcvars"
  }
  $envDump = & cmd.exe /c "`"$vcvars`" && set"
  foreach ($line in $envDump) {
    if ($line -match '^([^=]+)=(.*)$') {
      [Environment]::SetEnvironmentVariable($matches[1], $matches[2], "Process")
    }
  }

  $srcTauri = Join-Path $PSScriptRoot "..\apps\desktop\src-tauri"
  Push-Location $srcTauri
  try {
    cargo test --test bridge
    if ($LASTEXITCODE -ne 0) {
      throw "cargo test --test bridge failed with exit code $LASTEXITCODE"
    }
  }
  finally {
    Pop-Location
  }
  Write-Host "PASS: Rust send_message command round-trips through the live bridge"
}
finally {
  if (-not $agentProcess.HasExited) {
    Stop-Process -Id $agentProcess.Id -Force -ErrorAction SilentlyContinue
  }
}
