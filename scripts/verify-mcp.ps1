$ErrorActionPreference = "Stop"

# Slice 10 verification: add a real stdio MCP server, discover its tool, call it.
$env:PERSONAL_AGENT_SESSION_TOKEN = [guid]::NewGuid().ToString("N")
$env:AGENT_BASE_URL = "http://127.0.0.1:8787"
$env:AGENT_PROVIDER = "mock"
$env:AGENT_DB_PATH = Join-Path $env:TEMP "personal-agent-mcp-verify.db"
if (Test-Path $env:AGENT_DB_PATH) {
  Remove-Item $env:AGENT_DB_PATH -Force
}

$root = $PSScriptRoot
$agentDir = Join-Path $root "..\apps\agent"
$python = Join-Path $agentDir ".venv\Scripts\python.exe"
$demo = Join-Path $root "demo_mcp_server.py"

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

  $headers = @{ Authorization = "Bearer $env:PERSONAL_AGENT_SESSION_TOKEN" }
  $body = @{
    name = "Demo"
    command = $python
    args = @($demo)
  } | ConvertTo-Json

  $created = Invoke-RestMethod -Method Post -Uri "$env:AGENT_BASE_URL/mcp/servers" `
    -Headers $headers -Body $body -ContentType "application/json"
  Write-Host "ADDED: $($created.name) ($($created.status))"

  $tested = Invoke-RestMethod -Method Post `
    -Uri "$env:AGENT_BASE_URL/mcp/servers/$($created.id)/test" -Headers $headers
  Write-Host "TESTED: status=$($tested.status) error=$($tested.lastError)"
  if ($tested.status -ne "connected") {
    throw "MCP server did not connect"
  }

  $tools = Invoke-RestMethod -Uri "$env:AGENT_BASE_URL/mcp/tools" -Headers $headers
  Write-Host "TOOLS: $($tools.name -join ', ')"
  if ($tools.Count -lt 1) {
    throw "MCP tool discovery returned no tools"
  }

  $env:MCP_TOOL_ID = $tools[0].id
  @'
import asyncio, os
from personal_agent.mcp.manager import manager

async def main():
    text = await manager.call_tool(os.environ["MCP_TOOL_ID"], {"text": "hello"})
    print("CALL:", text)
    assert text == "echo:hello"

asyncio.run(main())
'@ | & $python -
  if ($LASTEXITCODE -ne 0) {
    throw "MCP tool call failed with exit code $LASTEXITCODE"
  }

  Invoke-RestMethod -Method Patch -Uri "$env:AGENT_BASE_URL/mcp/tools/$($tools[0].id)" `
    -Headers $headers -Body '{"enabled": false}' -ContentType "application/json" | Out-Null
  $disabled = Invoke-RestMethod -Uri "$env:AGENT_BASE_URL/mcp/tools" -Headers $headers
  if ($disabled[0].enabled) {
    throw "MCP tool disable failed"
  }
  Write-Host "PASS: MCP server added, discovered, called, and its tool disabled"
}
finally {
  if (-not $agentProcess.HasExited) {
    Stop-Process -Id $agentProcess.Id -Force -ErrorAction SilentlyContinue
  }
}
