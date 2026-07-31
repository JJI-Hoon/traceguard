from pathlib import Path

from traceguard.adversarial_baselines import MODEL_POLICIES, build_evidence
from traceguard.containment import CAMERA_INCIDENT, MODEL_INCIDENT
from traceguard.synthetic_factory import generate_factory_data


def test_declared_adversarial_baselines_are_reported_without_suppression(
    tmp_path: Path,
) -> None:
    truth_path = tmp_path / "truth.json"
    database_path = generate_factory_data(
        tmp_path / "factory.duckdb",
        ground_truth_path=truth_path,
    ).database_path

    baselines, audit = build_evidence(database_path, truth_path)

    assert len(baselines["runs"]) == 5
    assert len(audit["results"]) == 1 + len(MODEL_POLICIES)
    assert {item["run"]["incident_id"] for item in baselines["runs"]} == {
        CAMERA_INCIDENT.incident_id,
        MODEL_INCIDENT.incident_id,
    }
    assert "not a proof" in audit["scope"]
    assert "can guess" in audit["honesty_note"]


def test_audit_reports_both_model_failures_and_statistical_guesses(
    tmp_path: Path,
) -> None:
    truth_path = tmp_path / "truth.json"
    database_path = generate_factory_data(
        tmp_path / "factory.duckdb",
        ground_truth_path=truth_path,
    ).database_path

    _, audit = build_evidence(database_path, truth_path)
    camera_result = next(
        item
        for item in audit["results"]
        if item["run"]["incident_id"] == CAMERA_INCIDENT.incident_id
    )
    model_results = [
        item
        for item in audit["results"]
        if item["run"]["incident_id"] == MODEL_INCIDENT.incident_id
    ]

    assert camera_result["metrics"]["exact_action_set_match"] is True
    exact_policy_ids = {
        result["policy"]["policy_id"]
        for result in model_results
        if result["metrics"]["exact_action_set_match"]
    }
    assert exact_policy_ids == {
        "LOWEST_DEFECT_RATE_ROUTE",
        "HIGHEST_AVERAGE_DEFECT_PROBABILITY_ROUTE",
        "LOWEST_MAXIMUM_DEFECT_PROBABILITY_ROUTE",
    }
    assert audit["summary"] == {
        "model_policy_count": 13,
        "exact_model_policy_count": 3,
        "exact_model_policy_ids": [
            "LOWEST_DEFECT_RATE_ROUTE",
            "HIGHEST_AVERAGE_DEFECT_PROBABILITY_ROUTE",
            "LOWEST_MAXIMUM_DEFECT_PROBABILITY_ROUTE",
        ],
        "non_exact_model_policy_count": 10,
    }
    failed = [
        result
        for result in model_results
        if not result["metrics"]["exact_action_set_match"]
    ]
    assert all(result["metrics"]["false_negative_lot_count"] > 0 for result in failed)
