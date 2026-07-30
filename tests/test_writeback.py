from pathlib import Path

import pytest

from traceguard.containment import MODEL_INCIDENT
from traceguard.governance import GovernedContainmentService, plan_fingerprint
from traceguard.synthetic_factory import generate_factory_data
from traceguard.writeback import DataHubWritebackCoordinator


class FakeMCP:
    document_urn = "urn:li:document:shared-traceguard-test"

    def __init__(self, *, save_success=True, verify_success=True):
        self.calls = []
        self.save_success = save_success
        self.verify_success = verify_success

    def call(self, name, arguments):
        self.calls.append((name, arguments))
        if name == "save_document":
            if not self.save_success:
                return {
                    "success": False,
                    "urn": None,
                    "message": "document validation failed",
                }
            return {
                "success": True,
                "urn": self.document_urn,
                "message": "created",
            }
        if name == "get_entities":
            if not self.verify_success:
                return {"error": "Entity not found", "urn": arguments["urns"]}
            return {"urn": arguments["urns"], "type": "DOCUMENT"}
        return {"ok": True}


class FakeGraphQL:
    def __init__(self):
        self.calls = []

    def raise_incident(self, **kwargs):
        self.calls.append(("raise_incident", kwargs))
        return "urn:li:incident:traceguard-test"

    def update_incident_status(self, **kwargs):
        self.calls.append(("update_incident_status", kwargs))

    def update_deprecation(self, **kwargs):
        self.calls.append(("update_deprecation", kwargs))


def _approved_execution(tmp_path: Path):
    database_path = generate_factory_data(tmp_path / "factory.duckdb").database_path
    service = GovernedContainmentService(database_path)
    plan = service.plan(MODEL_INCIDENT)
    approval = service.decide(
        MODEL_INCIDENT,
        submitted_fingerprint=plan_fingerprint(plan),
        approver="judge@example.test",
        decision="APPROVED",
    )
    receipt = service.execute(MODEL_INCIDENT, approval.approval_id)
    return plan, approval, receipt


def test_writeback_uses_fixed_eight_operation_surface_after_approval(tmp_path: Path):
    plan, approval, mes_receipt = _approved_execution(tmp_path)
    mcp = FakeMCP()
    graphql = FakeGraphQL()

    receipt = DataHubWritebackCoordinator(mcp=mcp, graphql=graphql).apply(
        plan,
        approval,
        mes_receipt,
    )

    assert [operation.operation for operation in receipt.operations] == [
        "raiseIncident",
        "add_structured_properties",
        "add_tags",
        "add_terms",
        "update_description",
        "save_document",
        "updateDeprecation",
        "updateIncidentStatus",
    ]
    assert [name for name, _ in mcp.calls] == [
        "add_structured_properties",
        "add_tags",
        "add_terms",
        "update_description",
        "save_document",
        "get_entities",
    ]
    assert "urn" not in mcp.calls[4][1]
    assert receipt.document_urn == FakeMCP.document_urn
    assert [name for name, _ in graphql.calls] == [
        "raise_incident",
        "update_deprecation",
        "update_incident_status",
    ]


def test_writeback_rejects_nonapproved_record(tmp_path: Path):
    plan, approval, mes_receipt = _approved_execution(tmp_path)
    rejected = type(approval)(
        approval_id=approval.approval_id,
        incident_id=approval.incident_id,
        plan_fingerprint=approval.plan_fingerprint,
        approver=approval.approver,
        decision="REJECTED",
        decided_at=approval.decided_at,
    )

    with pytest.raises(PermissionError, match="approved plan"):
        DataHubWritebackCoordinator(mcp=FakeMCP(), graphql=FakeGraphQL()).apply(
            plan,
            rejected,
            mes_receipt,
        )


def test_writeback_fails_closed_when_document_creation_reports_failure(
    tmp_path: Path,
):
    plan, approval, mes_receipt = _approved_execution(tmp_path)

    with pytest.raises(RuntimeError, match="save_document failed"):
        DataHubWritebackCoordinator(
            mcp=FakeMCP(save_success=False),
            graphql=FakeGraphQL(),
        ).apply(plan, approval, mes_receipt)


def test_writeback_fails_closed_when_created_document_cannot_be_read_back(
    tmp_path: Path,
):
    plan, approval, mes_receipt = _approved_execution(tmp_path)

    with pytest.raises(RuntimeError, match="could not read it back"):
        DataHubWritebackCoordinator(
            mcp=FakeMCP(verify_success=False),
            graphql=FakeGraphQL(),
        ).apply(plan, approval, mes_receipt)
