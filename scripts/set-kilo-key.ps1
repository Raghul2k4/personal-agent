$ErrorActionPreference = "Stop"

# Stores the Kilo gateway key in Windows Credential Manager.
# The value is piped through stdin, so it never appears in process arguments,
# source files, .env, or git history.
$python = Join-Path $PSScriptRoot "..\apps\agent\.venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
  throw "Python venv not found at $python. Run README setup first."
}

$secure = Read-Host "Kilo API key" -AsSecureString
$plain = [System.Net.NetworkCredential]::new("", $secure).Password
try {
  $plain | & $python -m personal_agent.cli store-kilo-key
}
finally {
  $plain = $null
  [System.GC]::Collect()
}
