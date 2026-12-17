#!/bin/bash
# Production quality gate (v1.2): format, lint, types, tests, migration
# test, live server check. Exits non-zero on the first failure.
# Usage: bash scripts/quality_gate.sh  (from the repo root, venv active)
set -euo pipefail
cd "$(dirname "$0")/.."
# Prefer the project venv (where ruff/mypy/pytest live after pip install
# -e .[dev]); fall back to PATH tools if no venv exists.
if [ -x .venv/bin/ruff ]; then
  export PATH="$PWD/.venv/bin:$PATH"
fi
echo "== format =="; ruff format --check app tests frontend scripts
echo "== lint =="; ruff check app tests frontend scripts
echo "== types =="; mypy app
echo "== tests =="; python -m pytest -q
echo "== migration test =="; python -m pytest tests/test_migrations.py -q
echo "== live check =="; bash scripts/check.sh
echo "QUALITY GATE PASSED"
