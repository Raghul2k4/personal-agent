param(
  [Parameter(Mandatory = $true)]
  [ValidateSet("status", "list", "start", "stop", "install-model")]
  [string]$Action,
  [string]$Model,
  [switch]$Yes
)

$ErrorActionPreference = "Stop"

# Local Colibri runtime helper. No model is downloaded unless you explicitly
# run `install-model` with -Yes. See docs/COLIBRI.md.

$root = Split-Path -Parent $PSScriptRoot
$repo = Join-Path $root "tools\colibri"
$python = Join-Path $root "apps\agent\.venv\Scripts\python.exe"
$coli = Join-Path $repo "c\coli"

if (-not (Test-Path $coli)) {
  throw "Colibri is not installed at $repo. Restore tools/colibri first."
}
if (-not (Test-Path $python)) {
  throw "Python venv not found at $python. Run the README setup first."
}

switch ($Action) {
  "status" {
    & $python $coli status --json
  }
  "list" {
    & $python $coli setup --list --json
  }
  "start" {
    & $python $coli start --background --no-browser
    & $python $coli status --json
  }
  "stop" {
    & $python $coli stop
  }
  "install-model" {
    if (-not $Model) {
      throw "Pass -Model <id>. Run 'scripts\colibri.ps1 list' to see IDs that fit."
    }
    if (-not $Yes) {
      throw "Model downloads are 9 GB+. Re-run with -Yes to confirm: $Model"
    }
    & $python $coli setup --yes --model $Model --no-start
    if ($LASTEXITCODE -ne 0) {
      throw "Colibri setup failed with exit code $LASTEXITCODE"
    }
  }
}
