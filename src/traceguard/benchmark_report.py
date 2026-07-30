"""Build the publishable three-condition benchmark from measured evidence only."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from traceguard.containment import INCIDENTS

METRIC_FIELDS = (
    "truth_action_lot_count",
    "predicted_action_lot_count",
    "true_positive_lot_count",
    "false_positive_lot_count",
    "false_negative_lot_count",
    "action_lot_recall_percent",
    "action_lot_precision_percent",
    "exact_action_set_match",
    "predicted_action_unit_count",
)


def _load_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return payload


def _stable_metrics(gate: dict[str, Any]) -> dict[str, Any]:
    runs = gate.get("runs")
    if not isinstance(runs, list) or len(runs) != 5:
        raise ValueError("Each measured stability gate must contain exactly five runs")
    snapshots = [{field: run["metrics"][field] for field in METRIC_FIELDS} for run in runs]
    if any(snapshot != snapshots[0] for snapshot in snapshots[1:]):
        raise ValueError("Measured stability runs disagree on benchmark metrics")
    return snapshots[0]


def _agent_rows(
    payload: dict[str, Any],
    *,
    expected_condition: str,
    display_condition: str,
) -> list[dict[str, Any]]:
    if payload.get("evidence_status") != "MEASURED":
        raise ValueError(f"{display_condition} evidence is not MEASURED")
    if payload.get("all_gates_passed") is not True:
        raise ValueError(f"{display_condition} did not pass every stability gate")
    gates = payload.get("gates")
    if not isinstance(gates, list):
        raise ValueError(f"{display_condition} gates must be a list")
    if {gate.get("incident_id") for gate in gates} != set(INCIDENTS):
        raise ValueError(f"{display_condition} must contain both incident fixtures")

    rows = []
    for gate in gates:
        if gate.get("condition") != expected_condition:
            raise ValueError(f"Unexpected condition in {display_condition}")
        if gate.get("evidence_status") != "MEASURED":
            raise ValueError(f"{display_condition} contains non-measured gate evidence")
        if gate.get("passed") is not True:
            raise ValueError(f"{display_condition} contains a failed gate")
        if (
            gate.get("required_runs") != 5
            or gate.get("completed_runs") != 5
            or gate.get("identical_action_set_count") != 5
        ):
            raise ValueError(f"{display_condition} must reproduce the action set 5/5")
        rows.append(
            {
                "incident_id": gate["incident_id"],
                "condition": display_condition,
                "execution_backend": gate["execution_backend"],
                "model": gate.get("model"),
                "five_run_stability": "5/5",
                **_stable_metrics(gate),
            }
        )
    return rows


def _time_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    runs = payload.get("runs")
    if not isinstance(runs, list):
        raise ValueError("Time baseline runs must be a list")
    if {item["run"]["incident_id"] for item in runs} != set(INCIDENTS):
        raise ValueError("Time baseline must contain both incident fixtures")
    return [
        {
            "incident_id": item["run"]["incident_id"],
            "condition": "TIME_FILTER_HEURISTIC",
            "execution_backend": item["run"]["execution_backend"],
            "model": None,
            "five_run_stability": "DETERMINISTIC",
            **{field: item["metrics"][field] for field in METRIC_FIELDS},
        }
        for item in runs
    ]


def build_three_condition_report(
    *,
    datahub_stability_path: Path,
    tables_only_stability_path: Path,
    time_baseline_path: Path,
) -> dict[str, Any]:
    rows = [
        *_agent_rows(
            _load_json(datahub_stability_path),
            expected_condition="AGENT_DATAHUB_CONTEXT",
            display_condition="AGENT_WITH_DATAHUB",
        ),
        *_agent_rows(
            _load_json(tables_only_stability_path),
            expected_condition="AGENT_TABLES_ONLY",
            display_condition="AGENT_TABLES_ONLY",
        ),
        *_time_rows(_load_json(time_baseline_path)),
    ]
    rows.sort(key=lambda row: (row["incident_id"], row["condition"]))
    return {
        "schema_version": "1.0.0",
        "evidence_status": "MEASURED",
        "control_contract": {
            "held_constant": [
                "LLM",
                "agent code",
                "system instructions",
                "DuckDB database",
                "DuckDB tool permissions",
            ],
            "removed_in_tables_only": [
                "DataHub catalog search",
                "DataHub lineage",
                "DataHub entity context",
            ],
            "publication_gate": "Both agent conditions pass identical action sets 5/5.",
        },
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build the measured TraceGuard three-condition benchmark."
    )
    parser.add_argument(
        "--datahub",
        type=Path,
        default=Path("examples/stability-datahub.json"),
    )
    parser.add_argument(
        "--tables-only",
        type=Path,
        default=Path("examples/stability-tables-only.json"),
    )
    parser.add_argument(
        "--time-baseline",
        type=Path,
        default=Path("examples/time-only-baseline.json"),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("examples/three-condition-benchmark.json"),
    )
    args = parser.parse_args()
    report = build_three_condition_report(
        datahub_stability_path=args.datahub,
        tables_only_stability_path=args.tables_only,
        time_baseline_path=args.time_baseline,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
