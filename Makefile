.PHONY: sync data core seed verify test setup-demo demo app mes baseline measured-report

sync:
	uv sync --dev

data:
	uv run python -m traceguard.synthetic_factory --overwrite

core:
	uv run datahub docker quickstart --version v1.6.0 --pull-images --dump-logs-on-failure --accept-version-default

seed:
	uv run python -m traceguard.mcp_contract
	uv run python -m traceguard.day0_live_smoke

verify:
	uv run python -m traceguard.day0_verify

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

app:
	uv run streamlit run src/traceguard/streamlit_app.py

mes:
	uv run python -m traceguard.mock_mes_api
