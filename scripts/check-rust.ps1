$ErrorActionPreference = "Stop"

# rustc's MSVC toolchain needs link.exe from Visual Studio Build Tools,
# which is not on the default PATH. Load the x64 developer environment first.
$vcvars = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
if (-not (Test-Path $vcvars)) {
  throw "vcvars64.bat not found at $vcvars. Install Visual Studio Build Tools 2022 with the C++ build tools workload."
}

$srcTauri = Join-Path $PSScriptRoot "..\apps\desktop\src-tauri"
cmd.exe /c "`"$vcvars`" && cd /d `"$srcTauri`" && cargo check"
