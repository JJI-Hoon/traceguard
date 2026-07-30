from pathlib import Path

import duckdb
import pytest

from traceguard.containment import CAMERA_INCIDENT, MODEL_INCIDENT
from traceguard.governance import GovernedContainmentService, plan_fingerprint
from traceguard.synthetic_factory import generate_factory_data


def _service(tmp_path: Path) -> GovernedContainmentService:
    database_path = generate_factory_data(tmp_path / "factory.duckdb").database_path
    return GovernedContainmentService(database_path)


def test_execution_requires_current_explicit_approval(tmp_path: Path):
    service = _service(tmp_path)

    with pytest.raises(PermissionError, match="Unknown or expired"):
        service.execute(CAMERA_INCIDENT, "APR-NOT-REAL")


def test_stale_plan_fingerprint_cannot_be_approved(tmp_path: Path):
    service = _service(tmp_path)

    with pytest.raises(ValueError, match="Plan changed"):
        service.decide(
            CAMERA_INCIDENT,
            submitted_fingerprint="0" * 64,
            approver="judge@example.test",
            decision="APPROVED",
        )


def test_rejected_plan_cannot_execute(tmp_path: Path):
    service = _service(tmp_path)
    plan = service.plan(CAMERA_INCIDENT)
    rejection = service.decide(
        CAMERA_INCIDENT,
        submitted_fingerprint=plan_fingerprint(plan),
        approver="judge@example.test",
        decision="REJECTED",
    )

    with pytest.raises(PermissionError, match="not approved"):
        service.execute(CAMERA_INCIDENT, rejection.approval_id)


def test_approved_camera_plan_applies_only_seven_action_lots(tmp_path: Path):
    service = _service(tmp_path)
    plan = service.plan(CAMERA_INCIDENT)
    approval = service.decide(
        CAMERA_INCIDENT,
        submitted_fingerprint=plan_fingerprint(plan),
        approver="judge@example.test",
        decision="APPROVED",
    )

    receipt = service.execute(CAMERA_INCIDENT, approval.approval_id)

    assert receipt.action_lot_count == 7
    assert receipt.action_unit_count == 28
    assert len(receipt.actions) == 12
    assert sum(action.action_type == "RECALL" for action in receipt.actions) == 2
    assert sum(action.action_type == "HOLD" for action in receipt.actions) == 5
    assert sum(action.action_type == "REINSPECT" for action in receipt.actions) == 5
    assert receipt.model_rollback == "NOT_APPLICABLE"

    with duckdb.connect(str(service.database_path), read_only=True) as connection:
        acted_lots = {
            row[0]
            for row in connection.execute(
                "SELECT DISTINCT lot_id FROM manufacturing.containment_actions"
            ).fetchall()
        }
    expected = {
        decision.lot_id
        for decision in plan.decisions
        if decision.exposure_status == "EXPOSED_ACTIONABLE"
    }
    assert acted_lots == expected


def test_mes_execution_is_idempotent_and_model_rollback_is_simulated(tmp_path: Path):
    service = _service(tmp_path)
    plan = service.plan(MODEL_INCIDENT)
    approval = service.decide(
        MODEL_INCIDENT,
        submitted_fingerprint=plan_fingerprint(plan),
        approver="judge@example.test",
        decision="APPROVED",
    )

    first = service.execute(MODEL_INCIDENT, approval.approval_id)
    second = service.execute(MODEL_INCIDENT, approval.approval_id)

    assert all(action.status == "APPLIED" for action in first.actions)
    assert all(action.status == "ALREADY_APPLIED" for action in second.actions)
    assert first.model_rollback == "SIMULATED_V2_TO_V1"
