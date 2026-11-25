$ErrorActionPreference = "Stop"

# Slice 0: the Python agent has no server yet, so only the desktop shell runs.
# Slice 1 will start the FastAPI bridge here before launching Tauri.

# rustc's MSVC toolchain needs link.exe from Visual Studio Build Tools,
# which is not on the default PATH.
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
