"""Build a benchmark report that never suppresses completed results."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import mean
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
CONTROL_FIELDS = (
    "model",
    "reasoning_effort",
    "system_prompt_sha256",
    "incident_prompt_sha256",
)


def _load_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return payload


def _metric_summary(runs: list[dict[str, Any]]) -> dict[str, Any]:
    snapshots = [{field: run["metrics"][field] for field in METRIC_FIELDS} for run in runs]
    summary: dict[str, Any] = {}
    for field in METRIC_FIELDS:
        values = [snapshot[field] for snapshot in snapshots]
        if all(value == values[0] for value in values):
            summary[field] = values[0]
        elif field == "exact_action_set_match":
            summary[field] = {
                "true_runs": sum(bool(value) for value in values),
                "total_runs": len(values),
            }
        else:
            summary[field] = {
                "min": min(values),
                "max": max(values),
                "mean": round(mean(values), 3),
            }
    return summary


def _agent_rows(
    payload: dict[str, Any],
    *,
    expected_condition: str,
    display_condition: str,
) -> list[dict[str, Any]]:
    gates = payload.get("gates")
    if not isinstance(gates, list):
        raise ValueError(f"{display_condition} gates must be a list")
    if {gate.get("incident_id") for gate in gates} != set(INCIDENTS):
        raise ValueError(f"{display_condition} must contain both incident fixtures")

    rows = []
    for gate in gates:
        if gate.get("condition") != expected_condition:
            raise ValueError(f"Unexpected condition in {display_condition}")
        runs = gate.get("runs")
        if not isinstance(runs, list) or not runs:
            raise ValueError(f"{display_condition} contains a gate with no completed runs")
        completed_runs = len(runs)
        required_runs = gate.get("required_runs", completed_runs)
        exact_run_count = sum(
            bool(run["metrics"]["exact_action_set_match"]) for run in runs
        )
        identical_count = gate.get("identical_action_set_count", 0)
        action_sets_stable = gate.get(
            "action_sets_stable",
            identical_count == completed_runs,
        )
        selectors_stable = gate.get("selectors_stable", False)
        evidence_status = gate.get("evidence_status", payload.get("evidence_status"))
        strong_claim_eligible = (
            evidence_status == "MEASURED"
            and completed_runs == required_runs == 5
            and action_sets_stable
            and selectors_stable
            and exact_run_count == completed_runs
        )
        rows.append(
            {
                "incident_id": gate["incident_id"],
                "condition": display_condition,
                "execution_backend": gate["execution_backend"],
                "model": gate.get("model"),
                "evidence_status": evidence_status,
                "runs_completed": completed_runs,
                "runs_required": required_runs,
                "action_set_stability": f"{identical_count}/{completed_runs}",
                "selector_stability": selectors_stable,
                "exact_run_count": exact_run_count,
                "all_runs_exact_against_truth": exact_run_count == completed_runs,
                "strong_claim_eligible": strong_claim_eligible,
                "metrics_consistent_across_runs": all(
                    run["metrics"] == runs[0]["metrics"] for run in runs[1:]
                ),
                "metric_summary": _metric_summary(runs),
                "run_metrics": [run["metrics"] for run in runs],
                "execution_metadata": [
                    run.get("execution_metadata", {}) for run in runs
                ],
            }
        )
    return rows


def _deterministic_rows(
    payload: dict[str, Any],
    *,
    default_condition: str | None = None,
) -> list[dict[str, Any]]:
    runs = payload.get("runs")
    if not isinstance(runs, list):
        raise ValueError("Deterministic baseline runs must be a list")
    rows = []
    for item in runs:
        run = item["run"]
        metrics = item["metrics"]
        condition = default_condition or run["condition"]
        rows.append(
            {
                "incident_id": run["incident_id"],
                "condition": condition,
                "execution_backend": run["execution_backend"],
                "model": None,
                "evidence_status": payload.get(
                    "evidence_status",
                    "MEASURED_DETERMINISTIC",
                ),
                "runs_completed": 1,
                "runs_required": 1,
                "action_set_stability": "DETERMINISTIC",
                "selector_stability": True,
                "exact_run_count": int(bool(metrics["exact_action_set_match"])),
                "all_runs_exact_against_truth": metrics["exact_action_set_match"],
                "strong_claim_eligible": False,
                "metrics_consistent_across_runs": True,
                "metric_summary": {
                    field: metrics[field] for field in METRIC_FIELDS
                },
                "run_metrics": [metrics],
                "execution_metadata": [],
                **(
                    {
                        "policy": item["policy"],
                        "selected_selector_value": item["selected_selector_value"],
                        "selected_statistic_value": item["selected_statistic_value"],
                    }
                    if "policy" in item
                    else {}
                ),
            }
        )
    return rows


def _control_signature(row: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {field: metadata.get(field) for field in CONTROL_FIELDS}
        for metadata in row["execution_metadata"]
    ]


def _audit_controls(
    datahub_rows: list[dict[str, Any]],
    tables_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    comparisons = []
    for incident_id in INCIDENTS:
        datahub = next(row for row in datahub_rows if row["incident_id"] == incident_id)
        tables = next(row for row in tables_rows if row["incident_id"] == incident_id)
        datahub_signatures = _control_signature(datahub)
        tables_signatures = _control_signature(tables)
        metadata_complete = bool(datahub_signatures and tables_signatures) and all(
            all(signature.get(field) is not None for field in CONTROL_FIELDS)
            for signature in datahub_signatures + tables_signatures
        )
        held_constant = metadata_complete and datahub_signatures == tables_signatures
        comparisons.append(
            {
                "incident_id": incident_id,
                "metadata_complete": metadata_complete,
                "held_constant": held_constant,
                "datahub_signatures": datahub_signatures,
                "tables_only_signatures": tables_signatures,
            }
        )
    return {
        "passed": all(item["held_constant"] for item in comparisons),
        "compared_fields": list(CONTROL_FIELDS),
        "comparisons": comparisons,
    }


def build_three_condition_report(
    *,
    datahub_stability_path: Path,
    tables_only_stability_path: Path,
    time_baseline_path: Path,
    adversarial_baselines_path: Path | None = None,
) -> dict[str, Any]:
    datahub_rows = _agent_rows(
        _load_json(datahub_stability_path),
        expected_condition="AGENT_DATAHUB_CONTEXT",
        display_condition="AGENT_WITH_DATAHUB",
    )
    tables_rows = _agent_rows(
        _load_json(tables_only_stability_path),
        expected_condition="AGENT_TABLES_ONLY",
        display_condition="AGENT_TABLES_ONLY",
    )
    rows = [
        *datahub_rows,
        *tables_rows,
        *_deterministic_rows(
            _load_json(time_baseline_path),
            default_condition="TIME_FILTER_HEURISTIC",
        ),
    ]
    if adversarial_baselines_path is not None:
        rows.extend(_deterministic_rows(_load_json(adversarial_baselines_path)))

    control_audit = _audit_controls(datahub_rows, tables_rows)
    datahub_claim_ready = all(
        row["strong_claim_eligible"] for row in datahub_rows
    )
    strong_claim_eligible = datahub_claim_ready and control_audit["passed"]
    rows.sort(key=lambda row: (row["incident_id"], row["condition"]))
    evidence_statuses = sorted({row["evidence_status"] for row in rows})
    normalized_statuses = {
        "MEASURED" if status.startswith("MEASURED") else status
        for status in evidence_statuses
    }
    return {
        "schema_version": "1.1.0",
        "evidence_status": (
            normalized_statuses.pop() if len(normalized_statuses) == 1 else "MIXED"
        ),
        "reporting_policy": (
            "Every completed condition is reported, including unstable or inaccurate runs."
        ),
        "claim_gate": {
            "strong_datahub_claim_eligible": strong_claim_eligible,
            "rule": (
                "Strong comparative wording requires measured DataHub runs with exact 5/5 "
                "accuracy, stable selectors and action sets, plus a passing control audit."
            ),
            "effect": (
                "The gate changes public wording only. It never removes benchmark rows."
            ),
        },
        "control_contract": {
            "held_constant": [
                "LLM",
                "reasoning effort",
                "agent code and system instructions",
                "incident prompt",
                "DuckDB database",
                "DuckDB tool permissions",
            ],
            "removed_in_tables_only": [
                "DataHub catalog search",
                "DataHub lineage",
                "DataHub entity context",
                "bounded DataHub MLModel deployment context",
            ],
            "audit": control_audit,
        },
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build the complete TraceGuard benchmark report."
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
        "--adversarial-baselines",
        type=Path,
        default=Path("examples/adversarial-baselines.json"),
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
        adversarial_baselines_path=args.adversarial_baselines,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
