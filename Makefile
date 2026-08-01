.PHONY: sync data benchmark-data core seed verify test setup-demo demo app mes baseline model-context-smoke agent-smoke measured measured-report

sync:
	uv sync --dev

data:
	uv run python -m traceguard.synthetic_factory --overwrite

benchmark-data:
	uv run python -m traceguard.synthetic_factory --database work/traceguard-benchmark.duckdb --summary work/benchmark-summary.json --ground-truth work/benchmark-ground-truth.json --model-directory work/benchmark-models --overwrite

core:
	uv run datahub docker quickstart --version v1.6.0 --pull-images --dump-logs-on-failure --accept-version-default

seed:
	uv run python -m traceguard.mcp_contract
	uv run python -m traceguard.day0_live_smoke

verify:
	uv run python -m traceguard.day0_verify

model-context-smoke:
	uv run python -m traceguard.model_context_smoke --output examples/model-context-tool-live.json

test:
	uv run pytest
	uv run ruff check .

setup-demo: sync data core seed verify test baseline

demo: setup-demo
	uv run streamlit run src/traceguard/streamlit_app.py

baseline:
	uv run python -m traceguard.containment INC-CAMERA-001 --output examples/containment-plan-camera.json
	uv run python -m traceguard.containment INC-MODEL-001 --output examples/containment-plan-model.json
	uv run python -m traceguard.benchmark
	uv run python -m traceguard.adversarial_baselines

measured-report:
	uv run python -m traceguard.benchmark_report

agent-smoke: benchmark-data
	uv run python -m traceguard.agent INC-MODEL-001 --profile DATAHUB_CONTEXT --database work/traceguard-benchmark.duckdb --output examples/agent-model-live-smoke.json

measured: benchmark-data
	uv run python -m traceguard.stability --profile DATAHUB_CONTEXT --database work/traceguard-benchmark.duckdb --ground-truth work/benchmark-ground-truth.json --output examples/stability-datahub.json
	uv run python -m traceguard.stability --profile TABLES_ONLY --database work/traceguard-benchmark.duckdb --ground-truth work/benchmark-ground-truth.json --output examples/stability-tables-only.json
	uv run python -m traceguard.benchmark --database work/traceguard-benchmark.duckdb --ground-truth work/benchmark-ground-truth.json --output examples/time-only-baseline.json
	uv run python -m traceguard.adversarial_baselines --database work/traceguard-benchmark.duckdb --ground-truth work/benchmark-ground-truth.json --baselines-output examples/adversarial-baselines.json --audit-output examples/leakage-audit.json
	uv run python -m traceguard.benchmark_report

app:
	uv run streamlit run src/traceguard/streamlit_app.py

mes:
	uv run python -m traceguard.mock_mes_api
