from pathlib import Path

from traceguard.containment import (
    CAMERA_INCIDENT,
    MODEL_INCIDENT,
    DeterministicContainmentEngine,
)
from traceguard.synthetic_factory import generate_factory_data


def _engine(tmp_path: Path) -> DeterministicContainmentEngine:
    result = generate_factory_data(tmp_path / "factory.duckdb")
    return DeterministicContainmentEngine(result.database_path)


def test_camera_plan_narrows_exposure_to_minimum_safe_action(tmp_path: Path) -> None:
    plan = _engine(tmp_path).plan(CAMERA_INCIDENT)

    assert plan.summary.total_lot_count == 30
    assert plan.summary.exposed_lot_count == 12
    assert plan.summary.exposed_unit_count == 47
    assert plan.summary.action_lot_count == 7
    assert plan.summary.action_unit_count == 28
    assert plan.summary.red_lot_count == 2
    assert plan.summary.red_unit_count == 8
    assert plan.summary.amber_lot_count == 5
    assert plan.summary.amber_unit_count == 20
    assert plan.summary.exonerated_lot_count == 5
    assert plan.summary.exonerated_unit_count == 19

    decisions = {decision.lot_id: decision for decision in plan.decisions}
    assert decisions["LOT-004"].action_type == "RECALL_SHIPMENT"
    assert decisions["LOT-007"].action_type == "CREATE_REINSPECTION"
    assert decisions["LOT-012"].exoneration_reason == (
        "PASSED_POST_PROCESS_REINSPECTION"
    )
    assert decisions["LOT-016"].exoneration_reason == "PRODUCT_NOT_SUSCEPTIBLE"
    assert decisions["LOT-006"].exposure_status == "NOT_EXPOSED"


def test_model_plan_includes_backfilled_lot_outside_time_window(tmp_path: Path) -> None:
    plan = _engine(tmp_path).plan(MODEL_INCIDENT)

    assert plan.summary.exposed_lot_count == 15
    assert plan.summary.exposed_unit_count == 77
    assert plan.summary.action_lot_count == 7
    assert plan.summary.action_unit_count == 42
    assert plan.summary.red_lot_count == 2
    assert plan.summary.red_unit_count == 12
    assert plan.summary.amber_lot_count == 5
    assert plan.summary.amber_unit_count == 30
    assert plan.summary.exonerated_lot_count == 8
    assert plan.summary.exonerated_unit_count == 35

    decisions = {decision.lot_id: decision for decision in plan.decisions}
    assert decisions["LOT-002"].risk_tier == "RED"
    assert decisions["LOT-002"].exposure_status == "EXPOSED_ACTIONABLE"
    assert decisions["LOT-021"].exposure_status == "NOT_EXPOSED"


def test_plans_are_deterministic(tmp_path: Path) -> None:
    engine = _engine(tmp_path)

    assert engine.plan(CAMERA_INCIDENT) == engine.plan(CAMERA_INCIDENT)
    assert engine.plan(MODEL_INCIDENT) == engine.plan(MODEL_INCIDENT)
