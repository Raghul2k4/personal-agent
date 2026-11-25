$ErrorActionPreference = "Stop"

# Stores a Google Calendar OAuth access token in Windows Credential Manager.
# The token is piped via stdin so it never appears in process arguments or files.
$python = Join-Path $PSScriptRoot "..\apps\agent\.venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
  throw "Python venv not found at $python. Run README setup first."
}

$secure = Read-Host "Google Calendar access token" -AsSecureString
$plain = [System.Net.NetworkCredential]::new("", $secure).Password
try {
  $plain | & $python -m personal_agent.cli store-google-token
}
finally {
  $plain = $null
  [System.GC]::Collect()
}
