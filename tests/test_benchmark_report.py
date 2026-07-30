import json
from pathlib import Path

import pytest

from traceguard.benchmark_report import build_three_condition_report
from traceguard.containment import CAMERA_INCIDENT, MODEL_INCIDENT


def _metrics(incident_id: str, run_index: int) -> dict:
    return {
        "condition": "unused",
        "incident_id": incident_id,
        "run_index": run_index,
        "truth_action_lot_count": 7,
        "predicted_action_lot_count": 7,
        "true_positive_lot_count": 7,
        "false_positive_lot_count": 0,
        "false_negative_lot_count": 0,
        "action_lot_recall_percent": 100.0,
        "action_lot_precision_percent": 100.0,
        "exact_action_set_match": True,
        "predicted_action_unit_count": 28,
    }


def _stability(condition: str, evidence_status: str = "MEASURED") -> dict:
    gates = []
    for incident in (CAMERA_INCIDENT, MODEL_INCIDENT):
        gates.append(
            {
                "condition": condition,
                "incident_id": incident.incident_id,
                "execution_backend": "OPENAI_RESPONSES_API",
                "model": "test-model",
                "required_runs": 5,
                "completed_runs": 5,
                "identical_action_set_count": 5,
                "passed": True,
                "evidence_status": evidence_status,
                "runs": [
                    {"run_index": index, "metrics": _metrics(incident.incident_id, index)}
                    for index in range(1, 6)
                ],
            }
        )
    return {
        "schema_version": "1.0.0",
        "evidence_status": evidence_status,
        "all_gates_passed": True,
        "gates": gates,
    }


def _time_baseline() -> dict:
    return {
        "schema_version": "1.0.0",
        "runs": [
            {
                "run": {
                    "condition": "TIME_FILTER_HEURISTIC",
                    "incident_id": incident.incident_id,
                    "execution_backend": "DETERMINISTIC_PYTHON",
                },
                "metrics": _metrics(incident.incident_id, 1),
            }
            for incident in (CAMERA_INCIDENT, MODEL_INCIDENT)
        ],
    }


def _write(path: Path, payload: dict) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_report_contains_six_measured_rows_and_control_contract(tmp_path: Path):
    report = build_three_condition_report(
        datahub_stability_path=_write(
            tmp_path / "datahub.json",
            _stability("AGENT_DATAHUB_CONTEXT"),
        ),
        tables_only_stability_path=_write(
            tmp_path / "tables.json",
            _stability("AGENT_TABLES_ONLY"),
        ),
        time_baseline_path=_write(tmp_path / "time.json", _time_baseline()),
    )

    assert report["evidence_status"] == "MEASURED"
    assert len(report["rows"]) == 6
    assert {row["condition"] for row in report["rows"]} == {
        "AGENT_WITH_DATAHUB",
        "AGENT_TABLES_ONLY",
        "TIME_FILTER_HEURISTIC",
    }
    assert report["control_contract"]["publication_gate"].endswith("5/5.")


def test_report_rejects_test_only_agent_evidence(tmp_path: Path):
    with pytest.raises(ValueError, match="not MEASURED"):
        build_three_condition_report(
            datahub_stability_path=_write(
                tmp_path / "datahub.json",
                _stability("AGENT_DATAHUB_CONTEXT", evidence_status="TEST_ONLY"),
            ),
            tables_only_stability_path=_write(
                tmp_path / "tables.json",
                _stability("AGENT_TABLES_ONLY"),
            ),
            time_baseline_path=_write(tmp_path / "time.json", _time_baseline()),
        )


def test_report_rejects_less_than_five_identical_runs(tmp_path: Path):
    datahub = _stability("AGENT_DATAHUB_CONTEXT")
    datahub["gates"][0]["identical_action_set_count"] = 4

    with pytest.raises(ValueError, match="5/5"):
        build_three_condition_report(
            datahub_stability_path=_write(tmp_path / "datahub.json", datahub),
            tables_only_stability_path=_write(
                tmp_path / "tables.json",
                _stability("AGENT_TABLES_ONLY"),
            ),
            time_baseline_path=_write(tmp_path / "time.json", _time_baseline()),
        )
