$ErrorActionPreference = "Stop"

# Slice 4 verification: tool call -> approval -> execution -> audit trail.
$env:PERSONAL_AGENT_SESSION_TOKEN = [guid]::NewGuid().ToString("N")
$env:AGENT_BASE_URL = "http://127.0.0.1:8787"
$env:AGENT_PROVIDER = "mock"
$env:AGENT_AUTOMATIONS_ENABLED = "false"
$env:AGENT_DB_PATH = Join-Path $env:TEMP "personal-agent-tools-verify.db"
$terminalRoot = Join-Path $env:TEMP "personal-agent-tools-verify-root"
New-Item -ItemType Directory -Force -Path $terminalRoot | Out-Null
$env:AGENT_ALLOWED_ROOTS = $terminalRoot
$env:AGENT_TERMINAL_CWD = $terminalRoot
if (Test-Path $env:AGENT_DB_PATH) {
  Remove-Item $env:AGENT_DB_PATH -Force
}

$agentDir = Join-Path $PSScriptRoot "..\apps\agent"
$python = Join-Path $agentDir ".venv\Scripts\python.exe"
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

  @'
import asyncio, json, os, sys
import httpx

BASE = os.environ["AGENT_BASE_URL"]
AUTH = {"Authorization": "Bearer " + os.environ["PERSONAL_AGENT_SESSION_TOKEN"]}

async def main():
    async with httpx.AsyncClient(timeout=30) as client:
        types = []
        async with client.stream("POST", BASE + "/chat/stream", headers=AUTH,
                                 json={"message": "open notepad"}) as response:
            if response.status_code != 200:
                raise SystemExit(f"stream failed: {response.status_code}")
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                event = json.loads(line.removeprefix("data:"))
                types.append(event["type"])
                if event["type"] == "approval-request":
                    print("APPROVAL_REQUEST:", event["tool"], json.dumps(event["args"]))
                    decision = await client.post(
                        BASE + "/approvals/" + event["approvalId"] + "/decide",
                        headers=AUTH, json={"approved": True, "remember": True},
                    )
                    if decision.status_code != 200:
                        raise SystemExit(f"decide failed: {decision.status_code}")
        print("EVENTS:", types)
        for expected in ("approval-request", "approval-resolved", "tool-result", "done"):
            if expected not in types:
                raise SystemExit(f"missing event: {expected}")
        audit = (await client.get(BASE + "/audit", headers=AUTH)).json()
        decisions = [row["decision"] for row in audit]
        print("AUDIT:", decisions)
        if "approve" not in decisions or "allow" not in decisions:
            raise SystemExit("audit log is missing approve/allow decisions")

        second_types = []
        async with client.stream("POST", BASE + "/chat/stream", headers=AUTH,
                                 json={"message": "open notepad"}) as response:
            async for line in response.aiter_lines():
                if line.startswith("data:"):
                    second_types.append(json.loads(line.removeprefix("data:"))["type"])
        print("SECOND_EVENTS:", second_types)
        if "approval-request" in second_types:
            raise SystemExit("remembered approval should skip the gate on the next call")

        terminal_types = []
        async with client.stream("POST", BASE + "/chat/stream", headers=AUTH,
                                 json={"message": "get date"}) as response:
            async for line in response.aiter_lines():
                if line.startswith("data:"):
                    terminal_types.append(json.loads(line.removeprefix("data:"))["type"])
        print("TERMINAL_EVENTS:", terminal_types)
        if "tool-result" not in terminal_types:
            raise SystemExit("terminal tool call did not produce a result")

        system_types = []
        async with client.stream("POST", BASE + "/chat/stream", headers=AUTH,
                                 json={"message": "system status"}) as response:
            async for line in response.aiter_lines():
                if line.startswith("data:"):
                    system_types.append(json.loads(line.removeprefix("data:"))["type"])
        print("SYSTEM_EVENTS:", system_types)
        if "tool-result" not in system_types:
            raise SystemExit("system status tool call did not produce a result")

        calendar_types = []
        async with client.stream("POST", BASE + "/chat/stream", headers=AUTH,
                                 json={"message": "schedule team sync tomorrow at 3pm"}) as response:
            async for line in response.aiter_lines():
                if line.startswith("data:"):
                    event = json.loads(line.removeprefix("data:"))
                    calendar_types.append(event["type"])
                    if event["type"] == "approval-request":
                        await client.post(
                            BASE + "/approvals/" + event["approvalId"] + "/decide",
                            headers=AUTH,
                            json={"approved": True, "remember": False},
                        )
        print("CALENDAR_EVENTS:", calendar_types)
        if "approval-request" not in calendar_types or "tool-result" not in calendar_types:
            raise SystemExit("calendar creation did not pause at approval")

        events = (await client.get(BASE + "/calendar/events", headers=AUTH)).json()
        print("CALENDAR:", [event["title"] for event in events])
        if not any(event["title"] == "Team sync" for event in events):
            raise SystemExit("approved calendar event was not created")

        automation = (await client.post(
            BASE + "/automations", headers=AUTH,
            json={"name": "Verify automation", "trigger_kind": "interval",
                  "trigger_value": "60", "action_kind": "notify",
                  "action_value": "automation fired"},
        )).json()
        await client.post(BASE + "/automations/" + automation["id"] + "/run", headers=AUTH)
        notes = (await client.get(BASE + "/notifications", headers=AUTH)).json()
        print("NOTIFICATIONS:", [note["title"] for note in notes])
        if not any(note["title"] == "Verify automation" for note in notes):
            raise SystemExit("automation run did not create a notification")
        paused = (await client.patch(
            BASE + "/automations/" + automation["id"], headers=AUTH,
            json={"enabled": False},
        )).json()
        if paused["enabled"]:
            raise SystemExit("automation pause failed")
        print("PASS: automation ran, notified, and paused")

        settings = (await client.get(BASE + "/monitoring", headers=AUTH)).json()
        updated = (await client.patch(BASE + "/monitoring", headers=AUTH,
                                      json={"battery": True})).json()
        print("MONITORING:", settings, "->", updated)
        if updated["battery"] is not True:
            raise SystemExit("monitoring toggle was not applied")

asyncio.run(main())
'@ | & $python -
  if ($LASTEXITCODE -ne 0) {
    throw "tool verification failed with exit code $LASTEXITCODE"
  }
  Write-Host "PASS: tool call paused at approval, executed after approval, and was audited"
}
finally {
  if (-not $agentProcess.HasExited) {
    Stop-Process -Id $agentProcess.Id -Force -ErrorAction SilentlyContinue
  }
}
