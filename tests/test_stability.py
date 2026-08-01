import json
from pathlib import Path

import duckdb
import pytest

from traceguard.agent import AgentConditionRunner, BackendTurn, ToolCall
from traceguard.benchmark import BenchmarkEvaluator
from traceguard.containment import CAMERA_INCIDENT
from traceguard.stability import (
    assert_pristine_benchmark_database,
    run_stability_gate,
    write_stability_report,
)
from traceguard.synthetic_factory import generate_factory_data


class StableBackend:
    name = "SCRIPTED_STABILITY_TEST"
    model = "scripted"

    def respond(self, *, instructions, input_items, tools):
        call = ToolCall(
            call_id="submit",
            name="submit_investigation",
            arguments={
                "selector_type": CAMERA_INCIDENT.selector_type,
                "selector_value": CAMERA_INCIDENT.selector_value,
                "evidence": ["runtime evidence"],
                "summary": "Stable scripted selector.",
            },
        )
        return BackendTurn(
            output_items=(
                {
                    "type": "function_call",
                    "call_id": call.call_id,
                    "name": call.name,
                    "arguments": json.dumps(call.arguments),
                },
            ),
            tool_calls=(call,),
        )


def test_benchmark_rejects_post_investigation_action_leakage(tmp_path: Path):
    database_path = generate_factory_data(tmp_path / "factory.duckdb").database_path
    with duckdb.connect(str(database_path)) as connection:
        connection.execute(
            """
            INSERT INTO manufacturing.containment_actions
            VALUES (
                'leak-1', 'INC-MODEL-001', 'LOT-002', 'RED',
                'RECALL', 'APPROVED', current_timestamp
            )
            """
        )

    with pytest.raises(RuntimeError, match="post-investigation rows"):
        assert_pristine_benchmark_database(database_path)


def test_five_run_gate_requires_identical_selector_and_action_set(tmp_path: Path):
    truth_path = tmp_path / "truth.json"
    database_path = generate_factory_data(
        tmp_path / "factory.duckdb",
        ground_truth_path=truth_path,
    ).database_path
    runner = AgentConditionRunner(
        database_path=database_path,
        backend_factory=StableBackend,
        profile="TABLES_ONLY",
    )

    gate = run_stability_gate(
        runner,
        CAMERA_INCIDENT,
        BenchmarkEvaluator(truth_path),
        repeat_count=5,
    )

    assert gate.completed_runs == 5
    assert gate.identical_action_set_count == 5
    assert gate.unique_selectors == (
        f"{CAMERA_INCIDENT.selector_type}:{CAMERA_INCIDENT.selector_value}",
    )
    assert gate.runs[0].evidence == ("runtime evidence",)
    assert gate.runs[0].context_profile == (
        "list_factory_tables",
        "describe_factory_table",
        "query_factory_readonly",
    )
    assert gate.runs[0].tool_calls[-1]["name"] == "submit_investigation"
    assert gate.stability_passed is True
    assert gate.exact_run_count == 5
    assert gate.strong_claim_eligible is False
    assert gate.evidence_status == "TEST_ONLY"


def test_scripted_stability_output_is_marked_test_only(tmp_path: Path):
    truth_path = tmp_path / "truth.json"
    database_path = generate_factory_data(
        tmp_path / "factory.duckdb",
        ground_truth_path=truth_path,
    ).database_path
    gate = run_stability_gate(
        AgentConditionRunner(
            database_path=database_path,
            backend_factory=StableBackend,
            profile="TABLES_ONLY",
        ),
        CAMERA_INCIDENT,
        BenchmarkEvaluator(truth_path),
        repeat_count=5,
    )
    output_path = tmp_path / "stability.json"

    write_stability_report([gate], output_path)
    payload = json.loads(output_path.read_text(encoding="utf-8"))

    assert payload["evidence_status"] == "TEST_ONLY"
    assert payload["all_stability_gates_passed"] is True
    assert payload["all_accuracy_checks_passed"] is True
    assert payload["strong_claim_eligible"] is False
