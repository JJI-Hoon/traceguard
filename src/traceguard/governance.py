"""Human approval and idempotent mock-MES containment execution."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import duckdb

from traceguard.containment import ContainmentPlan, DeterministicContainmentEngine, IncidentSpec

ApprovalDecision = Literal["APPROVED", "REJECTED"]


def plan_fingerprint(plan: ContainmentPlan) -> str:
    canonical = json.dumps(
        asdict(plan),
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


@dataclass(frozen=True)
class ApprovalRecord:
    approval_id: str
    incident_id: str
    plan_fingerprint: str
    approver: str
    decision: ApprovalDecision
    decided_at: str


class ApprovalAuthority:
    """Ephemeral approval store: a restart intentionally invalidates old approvals."""

    def __init__(self):
        self._records: dict[str, ApprovalRecord] = {}

    def decide(
        self,
        plan: ContainmentPlan,
        *,
        submitted_fingerprint: str,
        approver: str,
        decision: ApprovalDecision,
    ) -> ApprovalRecord:
        expected_fingerprint = plan_fingerprint(plan)
        if submitted_fingerprint != expected_fingerprint:
            raise ValueError("Plan changed after review; refresh before approving")
        normalized_approver = approver.strip()
        if not normalized_approver:
            raise ValueError("approver must not be empty")
        if decision not in {"APPROVED", "REJECTED"}:
            raise ValueError("decision must be APPROVED or REJECTED")
        decided_at = datetime.now(UTC).isoformat()
        identity = (
            f"{plan.incident.incident_id}|{expected_fingerprint}|{normalized_approver}|"
            f"{decision}|{decided_at}"
        )
        approval_id = "APR-" + hashlib.sha256(identity.encode()).hexdigest()[:16].upper()
        record = ApprovalRecord(
            approval_id=approval_id,
            incident_id=plan.incident.incident_id,
            plan_fingerprint=expected_fingerprint,
            approver=normalized_approver,
            decision=decision,
            decided_at=decided_at,
        )
        self._records[approval_id] = record
        return record

    def require_approved(
        self,
        approval_id: str,
        plan: ContainmentPlan,
    ) -> ApprovalRecord:
        record = self._records.get(approval_id)
        if record is None:
            raise PermissionError("Unknown or expired approval")
        if record.decision != "APPROVED":
            raise PermissionError("Containment plan was not approved")
        if record.incident_id != plan.incident.incident_id:
            raise PermissionError("Approval belongs to a different incident")
        if record.plan_fingerprint != plan_fingerprint(plan):
            raise PermissionError("Approval does not match the current containment plan")
        return record


@dataclass(frozen=True)
class MESActionReceipt:
    action_id: str
    lot_id: str
    action_type: Literal["HOLD", "REINSPECT", "RECALL"]
    status: Literal["APPLIED", "ALREADY_APPLIED"]


@dataclass(frozen=True)
class MESExecutionReceipt:
    incident_id: str
    approval_id: str
    approver: str
    plan_fingerprint: str
    action_lot_count: int
    action_unit_count: int
    actions: tuple[MESActionReceipt, ...]
    model_rollback: Literal["NOT_APPLICABLE", "SIMULATED_V2_TO_V1"]


class MockMES:
    """Idempotent simulator for only the actions authorized by a reviewed plan."""

    def __init__(self, database_path: Path):
        self.database_path = database_path.resolve()

    def execute(
        self,
        plan: ContainmentPlan,
        approval: ApprovalRecord,
    ) -> MESExecutionReceipt:
        actionable = [
            decision
            for decision in plan.decisions
            if decision.exposure_status == "EXPOSED_ACTIONABLE"
        ]
        if any(decision.risk_tier == "GREEN" for decision in actionable):
            raise RuntimeError("Safety guardrail blocked an action against a GREEN LOT")
        if len(actionable) != plan.summary.action_lot_count:
            raise RuntimeError("Plan summary does not match actionable LOTs")
        if sum(item.action_unit_count for item in actionable) != plan.summary.action_unit_count:
            raise RuntimeError("Plan summary does not match actionable units")

        receipts: list[MESActionReceipt] = []
        with duckdb.connect(str(self.database_path)) as connection:
            connection.begin()
            try:
                for decision in actionable:
                    action_types = (
                        ("RECALL",)
                        if decision.risk_tier == "RED"
                        else ("HOLD", "REINSPECT")
                    )
                    for action_type in action_types:
                        receipts.append(
                            self._record_action(
                                connection,
                                incident_id=plan.incident.incident_id,
                                approval=approval,
                                lot_id=decision.lot_id,
                                risk_tier=decision.risk_tier,
                                action_type=action_type,
                            )
                        )
                connection.commit()
            except Exception:
                connection.rollback()
                raise

        return MESExecutionReceipt(
            incident_id=plan.incident.incident_id,
            approval_id=approval.approval_id,
            approver=approval.approver,
            plan_fingerprint=approval.plan_fingerprint,
            action_lot_count=plan.summary.action_lot_count,
            action_unit_count=plan.summary.action_unit_count,
            actions=tuple(receipts),
            model_rollback=(
                "SIMULATED_V2_TO_V1"
                if plan.incident.selector_type == "INFERENCE_ROUTE"
                else "NOT_APPLICABLE"
            ),
        )

    @staticmethod
    def _record_action(
        connection: duckdb.DuckDBPyConnection,
        *,
        incident_id: str,
        approval: ApprovalRecord,
        lot_id: str,
        risk_tier: str,
        action_type: Literal["HOLD", "REINSPECT", "RECALL"],
    ) -> MESActionReceipt:
        action_key = f"{incident_id}|{lot_id}|{action_type}"
        action_id = "ACT-" + hashlib.sha256(action_key.encode()).hexdigest()[:16].upper()
        exists = connection.execute(
            """
            SELECT count(*)
            FROM manufacturing.containment_actions
            WHERE action_id = ?
            """,
            [action_id],
        ).fetchone()[0]
        if exists:
            return MESActionReceipt(
                action_id=action_id,
                lot_id=lot_id,
                action_type=action_type,
                status="ALREADY_APPLIED",
            )
        connection.execute(
            """
            INSERT INTO manufacturing.containment_actions
            VALUES (?, ?, ?, ?, ?, ?, CAST(? AS TIMESTAMPTZ))
            """,
            [
                action_id,
                incident_id,
                lot_id,
                risk_tier,
                action_type,
                "APPROVED",
                approval.decided_at,
            ],
        )
        return MESActionReceipt(
            action_id=action_id,
            lot_id=lot_id,
            action_type=action_type,
            status="APPLIED",
        )


class GovernedContainmentService:
    def __init__(
        self,
        database_path: Path,
        approval_authority: ApprovalAuthority | None = None,
    ):
        self.database_path = database_path.resolve()
        self.engine = DeterministicContainmentEngine(self.database_path)
        self.approvals = approval_authority or ApprovalAuthority()
        self.mes = MockMES(self.database_path)

    def plan(self, incident: IncidentSpec) -> ContainmentPlan:
        return self.engine.plan(incident)

    def decide(
        self,
        incident: IncidentSpec,
        *,
        submitted_fingerprint: str,
        approver: str,
        decision: ApprovalDecision,
    ) -> ApprovalRecord:
        return self.approvals.decide(
            self.plan(incident),
            submitted_fingerprint=submitted_fingerprint,
            approver=approver,
            decision=decision,
        )

    def execute(
        self,
        incident: IncidentSpec,
        approval_id: str,
    ) -> MESExecutionReceipt:
        plan = self.plan(incident)
        approval = self.approvals.require_approved(approval_id, plan)
        return self.mes.execute(plan, approval)
