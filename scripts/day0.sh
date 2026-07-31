#!/usr/bin/env bash
set -euo pipefail

workspace="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
skip_quickstart="${1:-}"

cd "$workspace"
export PYTHONUTF8=1

uv sync --dev

if [[ "$skip_quickstart" != "--skip-quickstart" ]]; then
  uv run datahub docker quickstart \
    --version v1.6.0 \
    --pull-images \
    --dump-logs-on-failure \
    --accept-version-default
fi

uv run python -m traceguard.synthetic_factory --overwrite
uv run python -m traceguard.mcp_contract
uv run python -m traceguard.day0_live_smoke
uv run python -m traceguard.day0_verify
uv run python -m traceguard.containment \
  INC-CAMERA-001 --output examples/containment-plan-camera.json
uv run python -m traceguard.containment \
  INC-MODEL-001 --output examples/containment-plan-model.json
uv run python -m traceguard.benchmark
uv run python -m traceguard.adversarial_baselines
uv run pytest
uv run ruff check .
