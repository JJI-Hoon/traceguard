import json
from pathlib import Path

from traceguard.benchmark_report import build_three_condition_report
from traceguard.containment import CAMERA_INCIDENT, MODEL_INCIDENT


def _metrics(incident_id: str, run_index: int, *, exact: bool = True) -> dict:
    return {
        "condition": "unused",
        "incident_id": incident_id,
        "run_index": run_index,
        "truth_action_lot_count": 7,
        "predicted_action_lot_count": 7 if exact else 8,
        "true_positive_lot_count": 7,
        "false_positive_lot_count": 0 if exact else 1,
        "false_negative_lot_count": 0,
        "action_lot_recall_percent": 100.0,
        "action_lot_precision_percent": 100.0 if exact else 87.5,
        "exact_action_set_match": exact,
        "predicted_action_unit_count": 28 if exact else 33,
    }


def _execution_metadata(incident_id: str) -> dict:
    return {
        "model": "test-model",
        "reasoning_effort": "medium",
        "system_prompt_sha256": "system-hash",
        "incident_prompt_sha256": f"incident-hash-{incident_id}",
        "tool_schema_sha256": "profile-specific-hash",
        "tool_names": ["profile-specific-tool"],
        "usage": {"total_tokens": 100},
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
                "action_sets_stable": True,
                "selectors_stable": True,
                "all_runs_exact_against_truth": True,
                "exact_run_count": 5,
                "stability_passed": True,
                "strong_claim_eligible": evidence_status == "MEASURED",
                "evidence_status": evidence_status,
                "runs": [
                    {
                        "run_index": index,
                        "metrics": _metrics(incident.incident_id, index),
                        "execution_metadata": _execution_metadata(incident.incident_id),
                    }
                    for index in range(1, 6)
                ],
            }
        )
    return {
        "schema_version": "1.1.0",
        "evidence_status": evidence_status,
        "all_stability_gates_passed": True,
        "all_accuracy_checks_passed": True,
        "strong_claim_eligible": evidence_status == "MEASURED",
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


def _report(tmp_path: Path, datahub: dict, tables: dict) -> dict:
    return build_three_condition_report(
        datahub_stability_path=_write(tmp_path / "datahub.json", datahub),
        tables_only_stability_path=_write(tmp_path / "tables.json", tables),
        time_baseline_path=_write(tmp_path / "time.json", _time_baseline()),
    )


def test_report_contains_six_measured_rows_and_audited_claim_gate(tmp_path: Path):
    report = _report(
        tmp_path,
        _stability("AGENT_DATAHUB_CONTEXT"),
        _stability("AGENT_TABLES_ONLY"),
    )

    assert report["evidence_status"] == "MEASURED"
    assert len(report["rows"]) == 6
    assert {row["condition"] for row in report["rows"]} == {
        "AGENT_WITH_DATAHUB",
        "AGENT_TABLES_ONLY",
        "TIME_FILTER_HEURISTIC",
    }
    assert report["control_contract"]["audit"]["passed"] is True
    assert report["claim_gate"]["strong_datahub_claim_eligible"] is True


def test_report_keeps_test_only_rows_but_disables_strong_claim(tmp_path: Path):
    report = _report(
        tmp_path,
        _stability("AGENT_DATAHUB_CONTEXT", evidence_status="TEST_ONLY"),
        _stability("AGENT_TABLES_ONLY"),
    )

    datahub_rows = [
        row for row in report["rows"] if row["condition"] == "AGENT_WITH_DATAHUB"
    ]
    assert len(datahub_rows) == 2
    assert {row["evidence_status"] for row in datahub_rows} == {"TEST_ONLY"}
    assert report["claim_gate"]["strong_datahub_claim_eligible"] is False


def test_report_keeps_four_of_five_accuracy_and_disables_claim(tmp_path: Path):
    datahub = _stability("AGENT_DATAHUB_CONTEXT")
    gate = datahub["gates"][0]
    gate["runs"][4]["metrics"] = _metrics(CAMERA_INCIDENT.incident_id, 5, exact=False)
    gate["identical_action_set_count"] = 4
    gate["action_sets_stable"] = False
    gate["all_runs_exact_against_truth"] = False
    gate["exact_run_count"] = 4

    report = _report(
        tmp_path,
        datahub,
        _stability("AGENT_TABLES_ONLY"),
    )

    camera_row = next(
        row
        for row in report["rows"]
        if row["condition"] == "AGENT_WITH_DATAHUB"
        and row["incident_id"] == CAMERA_INCIDENT.incident_id
    )
    assert camera_row["exact_run_count"] == 4
    assert camera_row["action_set_stability"] == "4/5"
    assert camera_row["metric_summary"]["false_positive_lot_count"] == {
        "min": 0,
        "max": 1,
        "mean": 0.2,
    }
    assert len(camera_row["run_metrics"]) == 5
    assert report["claim_gate"]["strong_datahub_claim_eligible"] is False
