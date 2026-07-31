import json
from pathlib import Path

from traceguard.containment import CAMERA_INCIDENT, MODEL_INCIDENT

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


def _json(name: str) -> dict:
    return json.loads((EXAMPLES / name).read_text(encoding="utf-8"))


def _baseline_metrics(incident_id: str) -> dict:
    payload = _json("time-only-baseline.json")
    return next(
        item["metrics"]
        for item in payload["runs"]
        if item["run"]["incident_id"] == incident_id
    )


def test_checked_in_evidence_uses_one_fixture_generation() -> None:
    summary = _json("synthetic-data-summary.json")
    camera_plan = _json("containment-plan-camera.json")
    model_plan = _json("containment-plan-model.json")
    ui_receipt = _json("ui-e2e-smoke.json")
    camera = summary["scenarios"][CAMERA_INCIDENT.incident_id]
    model = summary["scenarios"][MODEL_INCIDENT.incident_id]

    assert summary["generator_version"] == "2.2.0"
    assert camera_plan["summary"] == {
        "total_lot_count": 30,
        "exposed_lot_count": camera["lineage_exposed_lot_count"],
        "exposed_unit_count": camera["lineage_exposed_unit_count"],
        "action_lot_count": camera["action_lot_count"],
        "action_unit_count": 28,
        "red_lot_count": camera["red_action_lot_count"],
        "red_unit_count": 8,
        "amber_lot_count": camera["amber_action_lot_count"],
        "amber_unit_count": 20,
        "exonerated_lot_count": camera["exonerated_exposed_lot_count"],
        "exonerated_unit_count": 19,
    }
    assert model_plan["summary"] == {
        "total_lot_count": 30,
        "exposed_lot_count": model["lineage_exposed_lot_count"],
        "exposed_unit_count": model["lineage_exposed_unit_count"],
        "action_lot_count": model["action_lot_count"],
        "action_unit_count": 42,
        "red_lot_count": model["red_action_lot_count"],
        "red_unit_count": 12,
        "amber_lot_count": model["amber_action_lot_count"],
        "amber_unit_count": 30,
        "exonerated_lot_count": model["exonerated_exposed_lot_count"],
        "exonerated_unit_count": 35,
    }
    assert _baseline_metrics(CAMERA_INCIDENT.incident_id)[
        "false_positive_lot_count"
    ] == camera["time_only_baseline"]["false_positive_lot_count"]
    assert _baseline_metrics(MODEL_INCIDENT.incident_id)[
        "false_negative_lot_count"
    ] == model["time_only_baseline"]["false_negative_lot_count"]
    assert ui_receipt["checks"]["camera_incident"] == {
        "exposed_lots": camera["lineage_exposed_lot_count"],
        "action_lots": camera["action_lot_count"],
        "exposed_units": camera["lineage_exposed_unit_count"],
        "action_units": 28,
        "red_recalls": camera["red_action_lot_count"],
        "amber_reinspections": camera["amber_action_lot_count"],
        "cleared_lots": camera["exonerated_exposed_lot_count"],
        "cleared_units": 19,
        "fixture_rechecked": True,
        "passed": True,
    }
    assert ui_receipt["checks"]["model_incident"] == {
        "exposed_lots": model["lineage_exposed_lot_count"],
        "action_lots": model["action_lot_count"],
        "exposed_units": model["lineage_exposed_unit_count"],
        "action_units": 42,
        "red_recalls": model["red_action_lot_count"],
        "amber_reinspections": model["amber_action_lot_count"],
        "cleared_lots": model["exonerated_exposed_lot_count"],
        "cleared_units": 35,
        "lot_002_visible": True,
        "datahub_route_mapping_visible": True,
        "fixture_rechecked": True,
        "passed": True,
    }


def test_public_markdown_has_no_retired_fixture_or_suppression_claims() -> None:
    text = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (ROOT / "README.md", EXAMPLES / "README.md", EXAMPLES / "judge-summary.md")
    )
    retired_claims = (
        "9 LOTs / 54 units",
        "76.67%",
        "231 units",
        "refuses non-measured evidence",
        "published only after five identical",
    )

    assert all(claim not in text for claim in retired_claims)
