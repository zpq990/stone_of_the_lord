#!/usr/bin/env bash
# Bootstrap the uv workspace and ensure editable installs expose their packages.
# Some uv/Windows combinations do not create the editable finder files during `uv sync`.
set -euo pipefail
cd "$(dirname "$0")/.."

uv sync --all-packages
uv pip install -e ./backend -e ./apps/cli --no-deps

uv run python -c "import app, stone_cli; print('bootstrap ok')"
