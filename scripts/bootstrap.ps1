# Bootstrap the uv workspace on Windows PowerShell.
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

uv sync --all-packages
uv pip install -e ./backend -e ./apps/cli --no-deps

uv run python -c "import app, stone_cli; print('bootstrap ok')"
