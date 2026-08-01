"""Repeated-run stability gate for nondeterministic investigation backends."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import duckdb
from dotenv import load_dotenv

from traceguard.agent import AgentConditionRunner, OpenAIResponsesBackend
from traceguard.benchmark import BenchmarkEvaluator, BenchmarkMetrics
from traceguard.containment import INCIDENTS, IncidentSpec


@dataclass(frozen=True)
class StabilityRun:
    run_index: int
    selector_type: str
    selector_value: str
    evidence: tuple[str, ...]
    summary: str
    context_profile: tuple[str, ...]
    tool_calls: tuple[dict[str, Any], ...]
    action_lot_ids: tuple[str, ...]
    metrics: BenchmarkMetrics
    execution_metadata: dict[str, Any]


@dataclass(frozen=True)
class StabilityGate:
    condition: str
    incident_id: str
    execution_backend: str
    model: str | None
    required_runs: int
    completed_runs: int
    identical_action_set_count: int
    unique_action_sets: tuple[tuple[str, ...], ...]
    unique_selectors: tuple[str, ...]
    action_sets_stable: bool
    selectors_stable: bool
    all_runs_exact_against_truth: bool
    exact_run_count: int
    stability_passed: bool
    strong_claim_eligible: bool
    evidence_status: str
    runs: tuple[StabilityRun, ...]


def assert_pristine_benchmark_database(database_path: Path) -> None:
    """Fail closed when post-investigation outputs could leak benchmark truth."""
    with duckdb.connect(str(database_path.resolve()), read_only=True) as connection:
        action_count = connection.execute(
            "SELECT count(*) FROM manufacturing.containment_actions"
        ).fetchone()[0]
    if action_count:
        raise RuntimeError(
            "Benchmark database is contaminated: manufacturing.containment_actions "
            f"contains {action_count} post-investigation rows. Generate a pristine fixture."
        )


def run_stability_gate(
    runner: AgentConditionRunner,
    incident: IncidentSpec,
    evaluator: BenchmarkEvaluator,
    *,
    repeat_count: int = 5,
) -> StabilityGate:
    if repeat_count < 2:
        raise ValueError("repeat_count must be at least 2")

    executions = [runner.run(incident, run_index=index) for index in range(1, repeat_count + 1)]
    runs = []
    for execution in executions:
        action_set = tuple(
            sorted(prediction.lot_id for prediction in execution.condition_run.predictions)
        )
        runs.append(
            StabilityRun(
                run_index=execution.condition_run.run_index,
                selector_type=execution.investigation.selector_type,
                selector_value=execution.investigation.selector_value,
                evidence=execution.investigation.evidence,
                summary=execution.investigation.summary,
                context_profile=execution.condition_run.context_profile,
                tool_calls=execution.investigation.tool_calls,
                action_lot_ids=action_set,
                metrics=evaluator.evaluate(execution.condition_run),
                execution_metadata=execution.investigation.execution_metadata,
            )
        )

    unique_action_sets = tuple(sorted({run.action_lot_ids for run in runs}))
    unique_selectors = tuple(sorted({f"{run.selector_type}:{run.selector_value}" for run in runs}))
    reference_set = runs[0].action_lot_ids
    identical_count = sum(run.action_lot_ids == reference_set for run in runs)
    action_sets_stable = len(unique_action_sets) == 1
    selectors_stable = len(unique_selectors) == 1
    all_exact = all(run.metrics.exact_action_set_match for run in runs)
    exact_run_count = sum(run.metrics.exact_action_set_match for run in runs)
    backend = executions[0].investigation.backend
    model = executions[0].investigation.model
    test_only = backend.startswith(("SCRIPTED", "FAKE", "TEST"))
    return StabilityGate(
        condition=executions[0].condition_run.condition,
        incident_id=incident.incident_id,
        execution_backend=backend,
        model=model,
        required_runs=repeat_count,
        completed_runs=len(runs),
        identical_action_set_count=identical_count,
        unique_action_sets=unique_action_sets,
        unique_selectors=unique_selectors,
        action_sets_stable=action_sets_stable,
        selectors_stable=selectors_stable,
        all_runs_exact_against_truth=all_exact,
        exact_run_count=exact_run_count,
        stability_passed=action_sets_stable and selectors_stable,
        strong_claim_eligible=(
            not test_only and action_sets_stable and selectors_stable and all_exact
        ),
        evidence_status="TEST_ONLY" if test_only else "MEASURED",
        runs=tuple(runs),
    )


def write_stability_report(gates: list[StabilityGate], output_path: Path) -> None:
    payload = {
        "schema_version": "1.1.0",
        "evidence_status": (
            "MEASURED"
            if gates and all(gate.evidence_status == "MEASURED" for gate in gates)
            else "TEST_ONLY"
        ),
        "reporting_policy": (
            "All completed runs are reported. Accuracy and stability affect claims, "
            "never row inclusion."
        ),
        "all_stability_gates_passed": bool(gates)
        and all(gate.stability_passed for gate in gates),
        "all_accuracy_checks_passed": bool(gates)
        and all(gate.all_runs_exact_against_truth for gate in gates),
        "strong_claim_eligible": bool(gates)
        and all(gate.strong_claim_eligible for gate in gates)
        and all(gate.evidence_status == "MEASURED" for gate in gates),
        "gates": [asdict(gate) for gate in gates],
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Run TraceGuard 5x stability gates.")
    parser.add_argument(
        "--profile",
        choices=("DATAHUB_CONTEXT", "TABLES_ONLY"),
        required=True,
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
    parser.add_argument("--repeat-count", type=int, default=5)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    assert_pristine_benchmark_database(args.database)
    evaluator = BenchmarkEvaluator(args.ground_truth)
    runner = AgentConditionRunner(
        database_path=args.database,
        backend_factory=OpenAIResponsesBackend,
        profile=args.profile,
    )
    gates = []
    for incident in INCIDENTS.values():
        gates.append(
            run_stability_gate(
                runner,
                incident,
                evaluator,
                repeat_count=args.repeat_count,
            )
        )
        # Persist each completed incident so a later runtime failure cannot discard it.
        write_stability_report(gates, args.output)
    print(json.dumps([asdict(gate) for gate in gates], indent=2))


if __name__ == "__main__":
    main()
