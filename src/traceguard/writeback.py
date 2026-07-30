"""Governed DataHub write-back after an approved mock-MES execution."""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

from traceguard.agent import CatalogGateway, DataHubMCPGateway
from traceguard.containment import ContainmentPlan
from traceguard.datahub_graphql import DataHubGraphQLClient
from traceguard.day0_assets import Day0Assets, build_day0_assets
from traceguard.day0_seed import CONTAINMENT_STATE_URN
from traceguard.governance import ApprovalRecord, MESExecutionReceipt, plan_fingerprint

CONTAINMENT_TERM_URN = "urn:li:glossaryTerm:TraceGuard.ContainmentState"


class GraphQLWriteGateway(Protocol):
    def raise_incident(self, **kwargs: Any) -> str: ...

    def update_incident_status(self, **kwargs: Any) -> None: ...

    def update_deprecation(self, **kwargs: Any) -> None: ...


@dataclass(frozen=True)
class WritebackOperation:
    operation: str
    target: str
    status: str


@dataclass(frozen=True)
class DataHubWritebackReceipt:
    incident_id: str
    datahub_incident_urn: str
    document_urn: str
    operations: tuple[WritebackOperation, ...]


class DataHubWritebackCoordinator:
    """Fixed write surface; the LLM never receives mutation or GraphQL credentials."""

    def __init__(
        self,
        *,
        mcp: CatalogGateway | None = None,
        graphql: GraphQLWriteGateway | None = None,
        assets: Day0Assets | None = None,
    ):
        self.mcp = mcp or DataHubMCPGateway(mutation_enabled=True)
        self.graphql = graphql or DataHubGraphQLClient.from_env()
        self.assets = assets or build_day0_assets()

    def apply(
        self,
        plan: ContainmentPlan,
        approval: ApprovalRecord,
        mes_receipt: MESExecutionReceipt,
    ) -> DataHubWritebackReceipt:
        self._validate_governance(plan, approval, mes_receipt)
        datasets = {
            dataset.urn.name.rsplit(".", 1)[-1]: str(dataset.urn)
            for dataset in self.assets.datasets
        }
        decision_urn = datasets["inspection_decisions"]
        containment_urn = datasets["containment_actions"]
        observations_urn = datasets["camera_observations"]
        model_urn = str(self.assets.models[1].urn)
        context_target = (
            model_urn if plan.incident.selector_type == "INFERENCE_ROUTE" else observations_urn
        )
        operations: list[WritebackOperation] = []

        incident_urn = self.graphql.raise_incident(
            resource_urn=decision_urn,
            title=f"TraceGuard: {plan.incident.scenario_type}",
            description=(
                f"Approved containment for {plan.summary.action_lot_count} LOTs and "
                f"{plan.summary.action_unit_count} units. Synthetic demo only."
            ),
        )
        operations.append(WritebackOperation("raiseIncident", decision_urn, "APPLIED"))

        self.mcp.call(
            "add_structured_properties",
            {
                "property_values": {CONTAINMENT_STATE_URN: ["APPROVED"]},
                "entity_urns": [decision_urn, containment_urn, context_target],
            },
        )
        operations.append(
            WritebackOperation(
                "add_structured_properties",
                ",".join((decision_urn, containment_urn, context_target)),
                "APPLIED",
            )
        )

        tag_urns = [
            "urn:li:tag:TRACEGUARD_RED",
            "urn:li:tag:TRACEGUARD_AMBER",
        ]
        tag_targets = [containment_urn]
        if plan.incident.selector_type == "INFERENCE_ROUTE":
            tag_urns.append("urn:li:tag:TRACEGUARD_QUARANTINED")
            tag_targets.append(model_urn)
        self.mcp.call(
            "add_tags",
            {"tag_urns": tag_urns, "entity_urns": tag_targets},
        )
        operations.append(
            WritebackOperation("add_tags", ",".join(tag_targets), "APPLIED")
        )

        self.mcp.call(
            "add_terms",
            {
                "term_urns": [CONTAINMENT_TERM_URN],
                "entity_urns": [decision_urn, containment_urn],
            },
        )
        operations.append(
            WritebackOperation(
                "add_terms",
                ",".join((decision_urn, containment_urn)),
                "APPLIED",
            )
        )

        self.mcp.call(
            "update_description",
            {
                "entity_urn": containment_urn,
                "operation": "replace",
                "description": self._containment_description(plan, mes_receipt, incident_urn),
                "column_path": None,
            },
        )
        operations.append(
            WritebackOperation("update_description", containment_urn, "APPLIED")
        )

        document_urn = self._document_urn(plan.incident.incident_id)
        self.mcp.call(
            "save_document",
            {
                "document_type": "Decision",
                "title": f"TraceGuard containment decision: {plan.incident.incident_id}",
                "urn": document_urn,
                "content": self._containment_description(
                    plan,
                    mes_receipt,
                    incident_urn,
                ),
                "topics": ["TraceGuard", "Governed AI", "Quality Containment"],
                "related_documents": None,
                "related_assets": [
                    decision_urn,
                    containment_urn,
                    context_target,
                ],
            },
        )
        operations.append(WritebackOperation("save_document", document_urn, "APPLIED"))

        if plan.incident.selector_type == "INFERENCE_ROUTE":
            self.graphql.update_deprecation(
                resource_urn=model_urn,
                deprecated=True,
                note=(
                    f"Quarantined by {plan.incident.incident_id}; simulated rollback to v1."
                ),
            )
            operations.append(
                WritebackOperation("updateDeprecation", model_urn, "APPLIED")
            )

        self.graphql.update_incident_status(
            incident_urn=incident_urn,
            state="ACTIVE",
            message=(
                f"Human-approved mock MES actions applied under {approval.approval_id}."
            ),
        )
        operations.append(
            WritebackOperation("updateIncidentStatus", incident_urn, "APPLIED")
        )
        return DataHubWritebackReceipt(
            incident_id=plan.incident.incident_id,
            datahub_incident_urn=incident_urn,
            document_urn=document_urn,
            operations=tuple(operations),
        )

    @staticmethod
    def _validate_governance(
        plan: ContainmentPlan,
        approval: ApprovalRecord,
        mes_receipt: MESExecutionReceipt,
    ) -> None:
        if approval.decision != "APPROVED":
            raise PermissionError("DataHub write-back requires an approved plan")
        fingerprint = plan_fingerprint(plan)
        if approval.plan_fingerprint != fingerprint:
            raise PermissionError("Approval does not match the plan being written back")
        if mes_receipt.plan_fingerprint != fingerprint:
            raise PermissionError("MES receipt does not match the plan being written back")
        if mes_receipt.approval_id != approval.approval_id:
            raise PermissionError("MES receipt was created under a different approval")

    @staticmethod
    def _document_urn(incident_id: str) -> str:
        identifier = uuid.uuid5(uuid.NAMESPACE_URL, f"traceguard:{incident_id}")
        return f"urn:li:document:shared-{identifier}"

    @staticmethod
    def _containment_description(
        plan: ContainmentPlan,
        receipt: MESExecutionReceipt,
        incident_urn: str,
    ) -> str:
        red_lots = sorted(
            decision.lot_id
            for decision in plan.decisions
            if decision.risk_tier == "RED"
        )
        amber_lots = sorted(
            decision.lot_id
            for decision in plan.decisions
            if decision.risk_tier == "AMBER"
        )
        return (
            f"# Approved containment for {plan.incident.incident_id}\n\n"
            f"- DataHub Incident: `{incident_urn}`\n"
            f"- Approval: `{receipt.approval_id}`\n"
            f"- Action scope: **{receipt.action_lot_count} LOTs / "
            f"{receipt.action_unit_count} units**\n"
            f"- RED recall LOTs: {', '.join(red_lots)}\n"
            f"- AMBER hold and reinspection LOTs: {', '.join(amber_lots)}\n"
            f"- Model rollback: {receipt.model_rollback}\n\n"
            "All data and MES actions are synthetic."
        )


def write_writeback_receipt(
    receipt: DataHubWritebackReceipt,
    output_path: Path,
) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(asdict(receipt), indent=2) + "\n",
        encoding="utf-8",
    )
