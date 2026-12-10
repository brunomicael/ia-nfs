#!/usr/bin/env bash
# Local quality gate: lint, types and tests. Fails on the first problem.
set -euo pipefail
cd "$(dirname "$0")/.."

uv run ruff check .
uv run ruff format --check .
uv run mypy apps core modules database scripts tests
uv run pytest -q
uv run python -m scripts.avaliar_golden  # golden-set gate (reference provider, no network)
