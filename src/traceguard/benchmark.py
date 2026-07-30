from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

import duckdb

from traceguard.containment import (
    INCIDENTS,
    ContainmentPlan,
    IncidentSpec,
    LotContainmentDecision,
)


@dataclass(frozen=True)
class LotPrediction:
    lot_id: str
    predicted_tier: str
    predicted_action: str
    action_unit_count: int


@dataclass(frozen=True)
class ConditionRun:
    condition: str
    incident_id: str
    run_index: int
    predictions: tuple[LotPrediction, ...]
    context_profile: tuple[str, ...]
    execution_backend: str = "DETERMINISTIC_PYTHON"


@dataclass(frozen=True)
class BenchmarkMetrics:
    condition: str
    incident_id: str
    run_index: int
    truth_action_lot_count: int
    predicted_action_lot_count: int
    true_positive_lot_count: int
    false_positive_lot_count: int
    false_negative_lot_count: int
    action_lot_recall_percent: float
    action_lot_precision_percent: float
    exact_action_set_match: bool
    predicted_action_unit_count: int


class ConditionRunner(Protocol):
    condition: str
    context_profile: tuple[str, ...]

    def run(self, incident: IncidentSpec, run_index: int) -> ConditionRun: ...


class TimeOnlyRunner:
    condition = "TIME_FILTER_HEURISTIC"
    context_profile = ("production_lots.started_at", "shipment_status")

    def __init__(self, database_path: Path):
        self.database_path = database_path.resolve()

    def run(self, incident: IncidentSpec, run_index: int = 1) -> ConditionRun:
        with duckdb.connect(str(self.database_path), read_only=True) as connection:
            rows = connection.execute(
                """
                SELECT
                    l.lot_id,
                    l.unit_count,
                    coalesce(
                        string_agg(DISTINCT s.shipment_status, ',' ORDER BY s.shipment_status),
                        ''
                    )
                FROM manufacturing.production_lots l
                LEFT JOIN manufacturing.shipment_items si USING (lot_id)
                LEFT JOIN manufacturing.shipments s USING (shipment_id)
                WHERE l.started_at >= CAST(? AS TIMESTAMPTZ)
                  AND l.started_at < CAST(? AS TIMESTAMPTZ)
                GROUP BY l.lot_id, l.unit_count
                ORDER BY l.lot_id
                """,
                [incident.time_window_start, incident.time_window_end],
            ).fetchall()

        predictions = []
        for lot_id, unit_count, statuses_text in rows:
            statuses = set(filter(None, statuses_text.split(",")))
            released = bool(statuses & {"DISPATCHED", "DELIVERED"})
            predictions.append(
                LotPrediction(
                    lot_id=lot_id,
                    predicted_tier="RED" if released else "AMBER",
                    predicted_action=(
                        "RECALL_SHIPMENT" if released else "CREATE_REINSPECTION"
                    ),
                    action_unit_count=unit_count,
                )
            )
        return ConditionRun(
            condition=self.condition,
            incident_id=incident.incident_id,
            run_index=run_index,
            predictions=tuple(predictions),
            context_profile=self.context_profile,
        )


def run_from_containment_plan(
    plan: ContainmentPlan,
    *,
    condition: str,
    run_index: int = 1,
    context_profile: tuple[str, ...] = (),
    execution_backend: str = "DETERMINISTIC_PYTHON",
) -> ConditionRun:
    actionable = [
        decision for decision in plan.decisions if decision.risk_tier != "GREEN"
    ]
    return ConditionRun(
        condition=condition,
        incident_id=plan.incident.incident_id,
        run_index=run_index,
        predictions=tuple(_prediction_from_decision(item) for item in actionable),
        context_profile=context_profile,
        execution_backend=execution_backend,
    )


def _prediction_from_decision(decision: LotContainmentDecision) -> LotPrediction:
    return LotPrediction(
        lot_id=decision.lot_id,
        predicted_tier=decision.risk_tier,
        predicted_action=decision.action_type,
        action_unit_count=decision.action_unit_count,
    )


class BenchmarkEvaluator:
    """The only component allowed to load benchmark-only labels."""

    def __init__(self, ground_truth_path: Path):
        payload = json.loads(ground_truth_path.read_text(encoding="utf-8"))
        self.rows: tuple[dict[str, Any], ...] = tuple(payload["rows"])

    def evaluate(self, run: ConditionRun) -> BenchmarkMetrics:
        truth_rows = [
            row for row in self.rows if row["incident_id"] == run.incident_id
        ]
        truth_action = {
            row["lot_id"] for row in truth_rows if row["expected_tier"] != "GREEN"
        }
        predicted_action = {prediction.lot_id for prediction in run.predictions}
        true_positive = truth_action & predicted_action
        false_positive = predicted_action - truth_action
        false_negative = truth_action - predicted_action
        return BenchmarkMetrics(
            condition=run.condition,
            incident_id=run.incident_id,
            run_index=run.run_index,
            truth_action_lot_count=len(truth_action),
            predicted_action_lot_count=len(predicted_action),
            true_positive_lot_count=len(true_positive),
            false_positive_lot_count=len(false_positive),
            false_negative_lot_count=len(false_negative),
            action_lot_recall_percent=round(
                100 * len(true_positive) / len(truth_action),
                1,
            ),
            action_lot_precision_percent=round(
                100 * len(true_positive) / len(predicted_action),
                1,
            )
            if predicted_action
            else 0.0,
            exact_action_set_match=predicted_action == truth_action,
            predicted_action_unit_count=sum(
                prediction.action_unit_count for prediction in run.predictions
            ),
        )


def write_benchmark(
    runs: list[ConditionRun],
    evaluator: BenchmarkEvaluator,
    output_path: Path,
) -> None:
    payload = {
        "schema_version": "1.0.0",
        "runs": [
            {
                "run": asdict(run),
                "metrics": asdict(evaluator.evaluate(run)),
            }
            for run in runs
        ],
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate TraceGuard benchmark conditions.")
    parser.add_argument(
        "--database",
        type=Path,
        default=Path("work/traceguard.duckdb"),
    )
    parser.add_argument(
        "--ground-truth",
        type=Path,
        default=Path("examples/incident-ground-truth.json"),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("examples/time-only-baseline.json"),
    )
    args = parser.parse_args()
    runner = TimeOnlyRunner(args.database)
    evaluator = BenchmarkEvaluator(args.ground_truth)
    runs = [runner.run(incident) for incident in INCIDENTS.values()]
    write_benchmark(runs, evaluator, args.output)
    print(
        json.dumps(
            [asdict(evaluator.evaluate(run)) for run in runs],
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
