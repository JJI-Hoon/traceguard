param(
    [switch]$SkipQuickstart
)

$ErrorActionPreference = "Stop"
$workspace = Split-Path -Parent $PSScriptRoot
$dockerBin = "C:\Program Files\Docker\Docker\resources\bin"
$env:PYTHONUTF8 = "1"

Set-Location -LiteralPath $workspace

if (Test-Path -LiteralPath $dockerBin) {
    $env:PATH = "$dockerBin;$env:PATH"
}

if (-not $SkipQuickstart) {
    python -m uv run datahub docker quickstart `
        --version v1.6.0 `
        --pull-images `
        --dump-logs-on-failure `
        --accept-version-default
}

python -m uv run python -m traceguard.synthetic_factory --overwrite
python -m uv run python -m traceguard.mcp_contract
python -m uv run python -m traceguard.day0_live_smoke
python -m uv run python -m traceguard.day0_verify
python -m uv run python -m traceguard.containment `
    INC-CAMERA-001 --output examples/containment-plan-camera.json
python -m uv run python -m traceguard.containment `
    INC-MODEL-001 --output examples/containment-plan-model.json
python -m uv run python -m traceguard.benchmark
python -m uv run python -m traceguard.adversarial_baselines
python -m uv run pytest
python -m uv run ruff check .
