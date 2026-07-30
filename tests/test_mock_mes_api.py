from pathlib import Path

from fastapi.testclient import TestClient

from traceguard.mock_mes_api import create_app
from traceguard.synthetic_factory import generate_factory_data


def test_mock_mes_api_requires_approval_and_executes_reviewed_plan(tmp_path: Path):
    database_path = generate_factory_data(tmp_path / "factory.duckdb").database_path
    client = TestClient(create_app(database_path))

    plan_response = client.get("/plans/INC-CAMERA-001")
    assert plan_response.status_code == 200
    plan_payload = plan_response.json()
    assert plan_payload["plan"]["summary"]["action_lot_count"] == 7

    denied = client.post(
        "/execute",
        json={"incident_id": "INC-CAMERA-001", "approval_id": "APR-NOT-REAL"},
    )
    assert denied.status_code == 403

    approval_response = client.post(
        "/approvals",
        json={
            "incident_id": "INC-CAMERA-001",
            "plan_fingerprint": plan_payload["plan_fingerprint"],
            "approver": "judge@example.test",
            "decision": "APPROVED",
        },
    )
    assert approval_response.status_code == 200

    execution = client.post(
        "/execute",
        json={
            "incident_id": "INC-CAMERA-001",
            "approval_id": approval_response.json()["approval_id"],
        },
    )
    assert execution.status_code == 200
    assert execution.json()["action_lot_count"] == 7
