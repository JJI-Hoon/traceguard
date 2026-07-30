from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

import duckdb

from traceguard.synthetic_factory import INFERENCE_ROUTE_BY_MODEL

RiskTier = Literal["RED", "AMBER", "GREEN"]
ActionType = Literal["RECALL_SHIPMENT", "CREATE_REINSPECTION", "RELEASE"]


@dataclass(frozen=True)
class IncidentSpec:
    incident_id: str
    scenario_type: str
    selector_type: Literal["CAMERA_CALIBRATION", "INFERENCE_ROUTE"]
    selector_value: str
    time_window_start: str
    time_window_end: str


CAMERA_INCIDENT = IncidentSpec(
    incident_id="INC-CAMERA-001",
    scenario_type="CAMERA_LIGHTING_DRIFT",
    selector_type="CAMERA_CALIBRATION",
    selector_value="CAM-WELD-01|CAL-DRIFT-2026-07-28",
    time_window_start="2026-07-28T02:15:00+00:00",
    time_window_end="2026-07-28T13:30:00+00:00",
)
MODEL_INCIDENT = IncidentSpec(
    incident_id="INC-MODEL-001",
    scenario_type="WRONG_MODEL_DEPLOYMENT",
    selector_type="INFERENCE_ROUTE",
    selector_value=INFERENCE_ROUTE_BY_MODEL["v2"],
    time_window_start="2026-07-28T13:30:00+00:00",
    time_window_end="2026-07-28T22:30:00+00:00",
)
INCIDENTS = {
    CAMERA_INCIDENT.incident_id: CAMERA_INCIDENT,
    MODEL_INCIDENT.incident_id: MODEL_INCIDENT,
}


@dataclass(frozen=True)
class LotContainmentDecision:
    lot_id: str
    exposure_status: Literal["NOT_EXPOSED", "EXPOSED_ACTIONABLE", "EXPOSED_EXONERATED"]
    risk_tier: RiskTier
    action_type: ActionType
    unit_count: int
    exposed_unit_count: int
    action_unit_count: int
    shipment_ids: tuple[str, ...]
    shipment_statuses: tuple[str, ...]
    exoneration_reason: str | None
    rationale: str
    evidence: tuple[str, ...]


@dataclass(frozen=True)
class ContainmentSummary:
    total_lot_count: int
    exposed_lot_count: int
    exposed_unit_count: int
    action_lot_count: int
    action_unit_count: int
    red_lot_count: int
    red_unit_count: int
    amber_lot_count: int
    amber_unit_count: int
    exonerated_lot_count: int
    exonerated_unit_count: int


@dataclass(frozen=True)
class ContainmentPlan:
    incident: IncidentSpec
    engine_version: str
    approval_status: Literal["PENDING_APPROVAL"]
    decisions: tuple[LotContainmentDecision, ...]
    summary: ContainmentSummary

    def to_dict(self) -> dict:
        return asdict(self)


class DeterministicContainmentEngine:
    """Compute containment from runtime factory evidence without benchmark labels."""

    VERSION = "1.0.0"

    def __init__(self, database_path: Path):
        self.database_path = database_path.resolve()

    def plan(self, incident: IncidentSpec) -> ContainmentPlan:
        with duckdb.connect(str(self.database_path), read_only=True) as connection:
            exposed_lots = self._resolve_exposed_lots(connection, incident)
            decisions = self._classify_lots(connection, exposed_lots)
        summary = self._summarize(decisions)
        return ContainmentPlan(
            incident=incident,
            engine_version=self.VERSION,
            approval_status="PENDING_APPROVAL",
            decisions=tuple(decisions),
            summary=summary,
        )

    @staticmethod
    def _resolve_exposed_lots(
        connection: duckdb.DuckDBPyConnection,
        incident: IncidentSpec,
    ) -> set[str]:
        if incident.selector_type == "CAMERA_CALIBRATION":
            camera_id, calibration_id = incident.selector_value.split("|", maxsplit=1)
            rows = connection.execute(
                """
                SELECT DISTINCT lot_id
                FROM manufacturing.camera_observations
                WHERE camera_id = ?
                  AND calibration_id = ?
                """,
                [camera_id, calibration_id],
            ).fetchall()
        elif incident.selector_type == "INFERENCE_ROUTE":
            rows = connection.execute(
                """
                SELECT DISTINCT lot_id
                FROM manufacturing.inspection_decisions
                WHERE inference_route_id = ?
                """,
                [incident.selector_value],
            ).fetchall()
        else:
            raise ValueError(f"Unsupported selector type: {incident.selector_type}")
        return {row[0] for row in rows}

    @staticmethod
    def _classify_lots(
        connection: duckdb.DuckDBPyConnection,
        exposed_lots: set[str],
    ) -> list[LotContainmentDecision]:
        lot_rows = connection.execute(
            """
            SELECT
                l.lot_id,
                l.unit_count,
                l.weld_underwidth_susceptible,
                l.post_process_reinspection_status,
                coalesce(string_agg(DISTINCT s.shipment_id, ',' ORDER BY s.shipment_id), ''),
                coalesce(
                    string_agg(DISTINCT s.shipment_status, ',' ORDER BY s.shipment_status),
                    ''
                )
            FROM manufacturing.production_lots l
            LEFT JOIN manufacturing.shipment_items si USING (lot_id)
            LEFT JOIN manufacturing.shipments s USING (shipment_id)
            GROUP BY
                l.lot_id,
                l.unit_count,
                l.weld_underwidth_susceptible,
                l.post_process_reinspection_status
            ORDER BY l.lot_id
            """
        ).fetchall()

        decisions = []
        for (
            lot_id,
            unit_count,
            susceptible,
            reinspection_status,
            shipment_ids_text,
            shipment_statuses_text,
        ) in lot_rows:
            shipment_ids = tuple(filter(None, shipment_ids_text.split(",")))
            shipment_statuses = tuple(filter(None, shipment_statuses_text.split(",")))
            if lot_id not in exposed_lots:
                decisions.append(
                    LotContainmentDecision(
                        lot_id=lot_id,
                        exposure_status="NOT_EXPOSED",
                        risk_tier="GREEN",
                        action_type="RELEASE",
                        unit_count=unit_count,
                        exposed_unit_count=0,
                        action_unit_count=0,
                        shipment_ids=shipment_ids,
                        shipment_statuses=shipment_statuses,
                        exoneration_reason=None,
                        rationale="Outside the incident-specific exposure path.",
                        evidence=("LINEAGE_NOT_EXPOSED",),
                    )
                )
                continue

            if not susceptible:
                decisions.append(
                    LotContainmentDecision(
                        lot_id=lot_id,
                        exposure_status="EXPOSED_EXONERATED",
                        risk_tier="GREEN",
                        action_type="RELEASE",
                        unit_count=unit_count,
                        exposed_unit_count=unit_count,
                        action_unit_count=0,
                        shipment_ids=shipment_ids,
                        shipment_statuses=shipment_statuses,
                        exoneration_reason="PRODUCT_NOT_SUSCEPTIBLE",
                        rationale=(
                            "Exposed, but the product cannot experience weld underwidth."
                        ),
                        evidence=(
                            "LINEAGE_EXPOSED",
                            "PRODUCT_WELD_UNDERWIDTH_SUSCEPTIBLE=false",
                        ),
                    )
                )
                continue

            if reinspection_status == "PASS_AFTER_REWORK":
                decisions.append(
                    LotContainmentDecision(
                        lot_id=lot_id,
                        exposure_status="EXPOSED_EXONERATED",
                        risk_tier="GREEN",
                        action_type="RELEASE",
                        unit_count=unit_count,
                        exposed_unit_count=unit_count,
                        action_unit_count=0,
                        shipment_ids=shipment_ids,
                        shipment_statuses=shipment_statuses,
                        exoneration_reason="PASSED_POST_PROCESS_REINSPECTION",
                        rationale="Exposed, but downstream QMS evidence clears the LOT.",
                        evidence=(
                            "LINEAGE_EXPOSED",
                            "POST_PROCESS_REINSPECTION=PASS_AFTER_REWORK",
                        ),
                    )
                )
                continue

            released = any(
                status in {"DISPATCHED", "DELIVERED"} for status in shipment_statuses
            )
            decisions.append(
                LotContainmentDecision(
                    lot_id=lot_id,
                    exposure_status="EXPOSED_ACTIONABLE",
                    risk_tier="RED" if released else "AMBER",
                    action_type=(
                        "RECALL_SHIPMENT" if released else "CREATE_REINSPECTION"
                    ),
                    unit_count=unit_count,
                    exposed_unit_count=unit_count,
                    action_unit_count=unit_count,
                    shipment_ids=shipment_ids,
                    shipment_statuses=shipment_statuses,
                    exoneration_reason=None,
                    rationale=(
                        "Exposed LOT has no clearing evidence and has left factory control."
                        if released
                        else "Exposed LOT has no clearing evidence and remains controllable."
                    ),
                    evidence=(
                        "LINEAGE_EXPOSED",
                        "PRODUCT_WELD_UNDERWIDTH_SUSCEPTIBLE=true",
                        f"POST_PROCESS_REINSPECTION={reinspection_status}",
                        "SHIPMENT_RELEASED=true" if released else "SHIPMENT_RELEASED=false",
                    ),
                )
            )
        return decisions

    @staticmethod
    def _summarize(
        decisions: list[LotContainmentDecision],
    ) -> ContainmentSummary:
        exposed = [
            decision
            for decision in decisions
            if decision.exposure_status != "NOT_EXPOSED"
        ]
        actionable = [
            decision
            for decision in decisions
            if decision.exposure_status == "EXPOSED_ACTIONABLE"
        ]
        exonerated = [
            decision
            for decision in decisions
            if decision.exposure_status == "EXPOSED_EXONERATED"
        ]
        return ContainmentSummary(
            total_lot_count=len(decisions),
            exposed_lot_count=len(exposed),
            exposed_unit_count=sum(item.exposed_unit_count for item in exposed),
            action_lot_count=len(actionable),
            action_unit_count=sum(item.action_unit_count for item in actionable),
            red_lot_count=sum(item.risk_tier == "RED" for item in actionable),
            red_unit_count=sum(
                item.action_unit_count for item in actionable if item.risk_tier == "RED"
            ),
            amber_lot_count=sum(item.risk_tier == "AMBER" for item in actionable),
            amber_unit_count=sum(
                item.action_unit_count
                for item in actionable
                if item.risk_tier == "AMBER"
            ),
            exonerated_lot_count=len(exonerated),
            exonerated_unit_count=sum(item.exposed_unit_count for item in exonerated),
        )


def write_plan(plan: ContainmentPlan, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(plan.to_dict(), indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Compute a deterministic TraceGuard plan.")
    parser.add_argument(
        "incident_id",
        choices=tuple(INCIDENTS),
    )
    parser.add_argument(
        "--database",
        type=Path,
        default=Path("work/traceguard.duckdb"),
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    plan = DeterministicContainmentEngine(args.database).plan(INCIDENTS[args.incident_id])
    if args.output:
        write_plan(plan, args.output)
    print(json.dumps(plan.to_dict(), indent=2))


if __name__ == "__main__":
    main()
