$ErrorActionPreference = "Stop"

# Slice 0: the Python agent has no server yet, so only the desktop shell runs.
# Slice 1 will start the FastAPI bridge here before launching Tauri.
$desktopDir = Join-Path $PSScriptRoot "..\apps\desktop"
Push-Location $desktopDir
try {
  npm run tauri dev
}
finally {
  Pop-Location
}
