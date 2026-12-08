$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

if (Get-Command uv -ErrorAction SilentlyContinue) {
    uv venv .venv --python 3.12
    uv pip install --python ".venv\Scripts\python.exe" -e ".[dev]"
} else {
    python -m venv .venv
    & ".venv\Scripts\python.exe" -m pip install --upgrade pip
    & ".venv\Scripts\python.exe" -m pip install -e ".[dev]"
}

$EngineHome = Join-Path $HOME ".mdf-engine"
New-Item -ItemType Directory -Force -Path $EngineHome | Out-Null
& ".venv\Scripts\mdf.exe" eval --json
