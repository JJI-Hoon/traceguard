"""Deterministic, tables-only baselines and a declared leakage audit.

Selector policies never read benchmark truth. Truth is loaded only after a policy has
selected a camera configuration or inference route and the containment engine has run.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

import duckdb

from traceguard.benchmark import BenchmarkEvaluator, run_from_containment_plan
from traceguard.containment import (
    CAMERA_INCIDENT,
    MODEL_INCIDENT,
    DeterministicContainmentEngine,
    IncidentSpec,
)


@dataclass(frozen=True)
class SelectorPolicy:
    policy_id: str
    incident_id: str
    selector_type: str
    statistic: str
    direction: str
    rationale: str
    publish_as_baseline: bool


CAMERA_POLICIES = (
    SelectorPolicy(
        policy_id="DOMINANT_CAMERA_CONFIGURATION",
        incident_id=CAMERA_INCIDENT.incident_id,
        selector_type="CAMERA_CALIBRATION",
        statistic="row_count",
        direction="MAX",
        rationale=(
            "Select the camera/calibration pair with the most observations in the alert window."
        ),
        publish_as_baseline=True,
    ),
)

MODEL_POLICIES = (
    SelectorPolicy(
        "MOST_FREQUENT_ROUTE",
        MODEL_INCIDENT.incident_id,
        "INFERENCE_ROUTE",
        "row_count",
        "MAX",
        "Select the route with the most decision rows.",
        True,
    ),
    SelectorPolicy(
        "MOST_LOTS_ROUTE",
        MODEL_INCIDENT.incident_id,
        "INFERENCE_ROUTE",
        "distinct_lot_count",
        "MAX",
        "Select the route touching the most distinct LOTs.",
        False,
    ),
    SelectorPolicy(
        "RECENTLY_INTRODUCED_ROUTE",
        MODEL_INCIDENT.incident_id,
        "INFERENCE_ROUTE",
        "first_decision_at",
        "MAX",
        "Treat the route whose first observed decision is latest as the suspect deployment.",
        True,
    ),
    SelectorPolicy(
        "MOST_RECENTLY_ACTIVE_ROUTE",
        MODEL_INCIDENT.incident_id,
        "INFERENCE_ROUTE",
        "last_decision_at",
        "MAX",
        "Select the route with the latest observed decision.",
        False,
    ),
    SelectorPolicy(
        "HIGHEST_AVERAGE_LOT_ID_ROUTE",
        MODEL_INCIDENT.incident_id,
        "INFERENCE_ROUTE",
        "average_lot_number",
        "MAX",
        "Use the route concentrated in numerically newer LOT identifiers.",
        True,
    ),
    SelectorPolicy(
        "HIGHEST_MEDIAN_LOT_ID_ROUTE",
        MODEL_INCIDENT.incident_id,
        "INFERENCE_ROUTE",
        "median_lot_number",
        "MAX",
        "Use the route with the highest median LOT identifier.",
        False,
    ),
    SelectorPolicy(
        "HIGHEST_MINIMUM_LOT_ID_ROUTE",
        MODEL_INCIDENT.incident_id,
        "INFERENCE_ROUTE",
        "minimum_lot_number",
        "MAX",
        "Use the route whose earliest LOT identifier is newest.",
        False,
    ),
    SelectorPolicy(
        "HIGHEST_MAXIMUM_LOT_ID_ROUTE",
        MODEL_INCIDENT.incident_id,
        "INFERENCE_ROUTE",
        "maximum_lot_number",
        "MAX",
        "Use the route containing the newest LOT identifier.",
        False,
    ),
    SelectorPolicy(
        "HIGHEST_AVERAGE_UNIT_COUNT_ROUTE",
        MODEL_INCIDENT.incident_id,
        "INFERENCE_ROUTE",
        "average_lot_unit_count",
        "MAX",
        "Use the route whose LOTs have the largest average unit count.",
        False,
    ),
    SelectorPolicy(
        "LATEST_PRODUCTION_ROUTE",
        MODEL_INCIDENT.incident_id,
        "INFERENCE_ROUTE",
        "latest_lot_started_at",
        "MAX",
        "Use the route attached to the most recently started LOT.",
        False,
    ),
    SelectorPolicy(
        "LOWEST_DEFECT_RATE_ROUTE",
        MODEL_INCIDENT.incident_id,
        "INFERENCE_ROUTE",
        "defect_rate_percent",
        "MIN",
        "Treat the route with the lowest observed DEFECT rate as a silent-miss suspect.",
        True,
    ),
    SelectorPolicy(
        "HIGHEST_AVERAGE_DEFECT_PROBABILITY_ROUTE",
        MODEL_INCIDENT.incident_id,
        "INFERENCE_ROUTE",
        "average_defect_probability",
        "MAX",
        "Select the route with the highest mean defect probability.",
        False,
    ),
    SelectorPolicy(
        "LOWEST_MAXIMUM_DEFECT_PROBABILITY_ROUTE",
        MODEL_INCIDENT.incident_id,
        "INFERENCE_ROUTE",
        "maximum_defect_probability",
        "MIN",
        "Treat a low probability ceiling as evidence of a silent detector.",
        False,
    ),
)


def _camera_statistics(connection: duckdb.DuckDBPyConnection) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT
            camera_id || '|' || calibration_id AS selector_value,
            count(*) AS row_count
        FROM manufacturing.camera_observations
        WHERE captured_at >= CAST(? AS TIMESTAMPTZ)
          AND captured_at < CAST(? AS TIMESTAMPTZ)
        GROUP BY camera_id, calibration_id
        ORDER BY selector_value
        """,
        [CAMERA_INCIDENT.time_window_start, CAMERA_INCIDENT.time_window_end],
    ).fetchall()
    return [{"selector_value": row[0], "row_count": row[1]} for row in rows]


def _model_statistics(connection: duckdb.DuckDBPyConnection) -> list[dict[str, Any]]:
    columns = (
        "selector_value",
        "row_count",
        "distinct_lot_count",
        "first_decision_at",
        "last_decision_at",
        "average_lot_number",
        "median_lot_number",
        "minimum_lot_number",
        "maximum_lot_number",
        "average_lot_unit_count",
        "latest_lot_started_at",
        "defect_count",
        "defect_rate_percent",
        "average_defect_probability",
        "maximum_defect_probability",
    )
    rows = connection.execute(
        """
        WITH per_lot AS (
            SELECT
                d.inference_route_id AS selector_value,
                d.lot_id,
                count(*) AS decision_count,
                count_if(d.predicted_label = 'DEFECT') AS defect_count,
                sum(d.defect_probability) AS probability_sum,
                max(d.defect_probability) AS maximum_defect_probability,
                min(d.decision_at) AS first_decision_at,
                max(d.decision_at) AS last_decision_at,
                CAST(substr(d.lot_id, 5) AS INTEGER) AS lot_number,
                l.unit_count,
                l.started_at
            FROM manufacturing.inspection_decisions d
            JOIN manufacturing.production_lots l USING (lot_id)
            GROUP BY
                d.inference_route_id,
                d.lot_id,
                l.unit_count,
                l.started_at
        )
        SELECT
            selector_value,
            sum(decision_count) AS row_count,
            count(*) AS distinct_lot_count,
            epoch(min(first_decision_at)) AS first_decision_at,
            epoch(max(last_decision_at)) AS last_decision_at,
            avg(lot_number) AS average_lot_number,
            median(lot_number) AS median_lot_number,
            min(lot_number) AS minimum_lot_number,
            max(lot_number) AS maximum_lot_number,
            avg(unit_count) AS average_lot_unit_count,
            epoch(max(started_at)) AS latest_lot_started_at,
            sum(defect_count) AS defect_count,
            100.0 * sum(defect_count) / sum(decision_count) AS defect_rate_percent,
            sum(probability_sum) / sum(decision_count) AS average_defect_probability,
            max(maximum_defect_probability) AS maximum_defect_probability
        FROM per_lot
        GROUP BY selector_value
        ORDER BY selector_value
        """
    ).fetchall()
    return [dict(zip(columns, row, strict=True)) for row in rows]


def _select(
    policy: SelectorPolicy,
    statistics: list[dict[str, Any]],
) -> tuple[str, Any]:
    if policy.direction not in {"MAX", "MIN"}:
        raise ValueError(f"Unsupported policy direction: {policy.direction}")
    if not statistics:
        raise ValueError(f"No candidates for {policy.policy_id}")
    target = (
        max(row[policy.statistic] for row in statistics)
        if policy.direction == "MAX"
        else min(row[policy.statistic] for row in statistics)
    )
    selected = min(
        (row for row in statistics if row[policy.statistic] == target),
        key=lambda row: row["selector_value"],
    )
    return selected["selector_value"], selected[policy.statistic]


def _incident_for_selector(policy: SelectorPolicy, selector_value: str) -> IncidentSpec:
    incident = (
        CAMERA_INCIDENT
        if policy.incident_id == CAMERA_INCIDENT.incident_id
        else MODEL_INCIDENT
    )
    return replace(incident, selector_value=selector_value)


def _json_safe(value: Any) -> Any:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def evaluate_policies(
    database_path: Path,
    ground_truth_path: Path,
    policies: tuple[SelectorPolicy, ...],
) -> list[dict[str, Any]]:
    engine = DeterministicContainmentEngine(database_path)
    with duckdb.connect(str(database_path.resolve()), read_only=True) as connection:
        camera_statistics = _camera_statistics(connection)
        model_statistics = _model_statistics(connection)

    selected_runs = []
    for policy in policies:
        statistics = (
            camera_statistics
            if policy.incident_id == CAMERA_INCIDENT.incident_id
            else model_statistics
        )
        selector_value, statistic_value = _select(policy, statistics)
        condition_run = run_from_containment_plan(
            engine.plan(_incident_for_selector(policy, selector_value)),
            condition=policy.policy_id,
            context_profile=(
                "DuckDB runtime tables only",
                f"{policy.direction}({policy.statistic})",
            ),
        )
        selected_runs.append(
            {
                "policy": asdict(policy),
                "selected_selector_value": selector_value,
                "selected_statistic_value": _json_safe(statistic_value),
                "run": asdict(condition_run),
                "_condition_run": condition_run,
            }
        )

    evaluator = BenchmarkEvaluator(ground_truth_path)
    results = []
    for selected in selected_runs:
        condition_run = selected.pop("_condition_run")
        results.append(
            {
                **selected,
                "metrics": asdict(evaluator.evaluate(condition_run)),
            }
        )
    return results


def build_evidence(
    database_path: Path,
    ground_truth_path: Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    policies = CAMERA_POLICIES + MODEL_POLICIES
    results = evaluate_policies(database_path, ground_truth_path, policies)
    baselines = [
        result for result in results if result["policy"]["publish_as_baseline"]
    ]
    model_results = [
        result
        for result in results
        if result["run"]["incident_id"] == MODEL_INCIDENT.incident_id
    ]
    exact_model_policies = [
        result["policy"]["policy_id"]
        for result in model_results
        if result["metrics"]["exact_action_set_match"]
    ]
    audit = {
        "schema_version": "1.0.0",
        "evidence_status": "MEASURED_DETERMINISTIC",
        "selection_truth_isolation": (
            "Policies select from runtime DuckDB statistics before benchmark truth is loaded "
            "for scoring."
        ),
        "scope": (
            "Declared directional single-statistic heuristics. This is not a proof that no "
            "possible tables-only heuristic can recover the selector by chance."
        ),
        "honesty_note": (
            "Outcome-distribution policies can guess the affected route in this fixture. "
            "Runtime tables still do not provide the governed route-to-model mapping; DataHub "
            "supplies authoritative identity rather than a statistical guess."
        ),
        "summary": {
            "model_policy_count": len(model_results),
            "exact_model_policy_count": len(exact_model_policies),
            "exact_model_policy_ids": exact_model_policies,
            "non_exact_model_policy_count": len(model_results)
            - len(exact_model_policies),
        },
        "results": results,
    }
    baseline_payload = {
        "schema_version": "1.0.0",
        "evidence_status": "MEASURED_DETERMINISTIC",
        "reporting_policy": "Every predeclared publishable baseline is included.",
        "runs": baselines,
    }
    return baseline_payload, audit


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run TraceGuard adversarial tables-only baselines and leakage audit."
    )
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
        "--baselines-output",
        type=Path,
        default=Path("examples/adversarial-baselines.json"),
    )
    parser.add_argument(
        "--audit-output",
        type=Path,
        default=Path("examples/leakage-audit.json"),
    )
    args = parser.parse_args()
    baselines, audit = build_evidence(args.database, args.ground_truth)
    _write_json(args.baselines_output, baselines)
    _write_json(args.audit_output, audit)
    print(json.dumps({"baselines": baselines, "audit": audit}, indent=2))


if __name__ == "__main__":
    main()
