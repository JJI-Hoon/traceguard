import json
from datetime import datetime
from pathlib import Path

import pytest

from traceguard.agent import (
    INCIDENT_ALERTS,
    UNRESOLVED_MODEL_ROUTE,
    AgentConditionRunner,
    BackendTurn,
    DataHubMCPGateway,
    DataHubModelContextGateway,
    InvestigationAgent,
    ReadOnlyDuckDBTools,
    ToolCall,
    build_tool_profile,
    normalize_mcp_result,
)
from traceguard.benchmark import BenchmarkEvaluator
from traceguard.containment import CAMERA_INCIDENT, MODEL_INCIDENT
from traceguard.synthetic_factory import generate_factory_data


class FakeCatalog:
    def __init__(self):
        self.calls: list[str] = []

    def call(self, name, arguments):
        self.calls.append(name)
        return {"tool": name, "arguments": arguments, "evidence": "synthetic catalog response"}


class FakeModelContext:
    def __init__(self):
        self.calls: list[str] = []

    def get_model_deployment_context(self, model_urn):
        self.calls.append(model_urn)
        return {
            "model_urn": model_urn,
            "deployment_stage": "PRODUCTION",
            "inference_route_id": MODEL_INCIDENT.selector_value,
            "source": "synthetic DataHub MLModelProperties",
        }


class ScriptedBackend:
    name = "SCRIPTED_TEST_BACKEND"
    model = "scripted"
    reasoning_effort = "medium"

    def __init__(self, script):
        self.script = iter(script)
        self.seen_tool_names: list[set[str]] = []

    def respond(self, *, instructions, input_items, tools):
        self.seen_tool_names.append({tool["name"] for tool in tools})
        call = next(self.script)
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
            usage={
                "input_tokens": 10,
                "output_tokens": 4,
                "total_tokens": 14,
                "output_tokens_details": {"reasoning_tokens": 2},
            },
        )


class FakeTextContent:
    def __init__(self, text: str):
        self.text = text


class FakeMCPResult:
    def __init__(
        self,
        *,
        data=None,
        structured_content=None,
        content=None,
        is_error: bool = False,
    ):
        self.data = data
        self.structured_content = structured_content
        self.content = content
        self.is_error = is_error


def _submission(incident):
    return ToolCall(
        call_id="submit",
        name="submit_investigation",
        arguments={
            "selector_type": incident.selector_type,
            "selector_value": incident.selector_value,
            "evidence": ["runtime evidence"],
            "summary": "Selector resolved from available evidence.",
        },
    )


def test_profiles_share_table_access_and_only_datahub_profile_adds_catalog(tmp_path: Path):
    database_path = generate_factory_data(tmp_path / "factory.duckdb").database_path
    catalog = FakeCatalog()
    with_datahub = {
        tool.name
        for tool in build_tool_profile(
            "DATAHUB_CONTEXT",
            database_path=database_path,
            catalog=catalog,
        )
    }
    tables_only = {
        tool.name for tool in build_tool_profile("TABLES_ONLY", database_path=database_path)
    }

    assert tables_only == {
        "list_factory_tables",
        "describe_factory_table",
        "query_factory_readonly",
    }
    assert with_datahub - tables_only == {
        "datahub_search",
        "datahub_get_lineage",
        "datahub_get_entities",
        "datahub_get_model_deployment_context",
    }


def test_model_context_tool_returns_only_bounded_governed_metadata(tmp_path: Path):
    class FakeProperties:
        customProperties = {
            "traceguard.deployment_stage": "PRODUCTION",
            "traceguard.inference_route_id": "route-c91e",
            "traceguard.deployed_from": "2026-07-28T02:00:00Z",
            "traceguard.deployed_until": "2026-07-28T14:00:00Z",
            "secret.unrelated_property": "must-not-leak",
        }
        trainingJobs = ["urn:li:dataJob:train"]
        downstreamJobs = ["urn:li:dataJob:infer"]

    class FakeGraph:
        def get_aspect(self, _urn, _aspect_type):
            return FakeProperties()

    gateway = DataHubModelContextGateway(graph=FakeGraph())
    context = gateway.get_model_deployment_context(
        "urn:li:mlModel:(urn:li:dataPlatform:traceguard,quality_detector_v2,PROD)"
    )

    assert context["deployment_stage"] == "PRODUCTION"
    assert context["inference_route_id"] == "route-c91e"
    assert context["source"] == "DataHub MLModelProperties.customProperties"
    assert "secret.unrelated_property" not in context


def test_model_context_tool_rejects_non_model_urn():
    gateway = DataHubModelContextGateway(graph=object())

    with pytest.raises(ValueError, match="MLModel URN"):
        gateway.get_model_deployment_context("urn:li:dataset:test")


def test_readonly_sql_guard_rejects_mutation_and_multiple_statements(tmp_path: Path):
    database_path = generate_factory_data(tmp_path / "factory.duckdb").database_path
    tools = ReadOnlyDuckDBTools(database_path)

    with pytest.raises(ValueError, match="Only SELECT"):
        tools.query_readonly({"sql": "DELETE FROM manufacturing.production_lots"})
    with pytest.raises(ValueError, match="one SQL statement"):
        tools.query_readonly({"sql": "SELECT * FROM manufacturing.production_lots; DROP TABLE x"})


def test_readonly_query_serializes_timezone_aware_timestamps(tmp_path: Path):
    database_path = generate_factory_data(tmp_path / "factory.duckdb").database_path
    tools = ReadOnlyDuckDBTools(database_path)

    result = tools.query_readonly(
        {
            "sql": (
                "SELECT started_at FROM manufacturing.production_lots "
                "ORDER BY lot_id LIMIT 1"
            )
        }
    )

    serialized = result["rows"][0]["started_at"]
    parsed = datetime.fromisoformat(serialized)
    assert parsed.tzinfo is not None
    assert parsed.utcoffset() is not None
    json.dumps(result)


def test_tables_only_decisions_do_not_reveal_model_version_mapping(tmp_path: Path):
    database_path = generate_factory_data(tmp_path / "factory.duckdb").database_path
    tools = ReadOnlyDuckDBTools(database_path)

    description = tools.describe_table({"table": "inspection_decisions"})
    column_names = {row["column_name"] for row in description["rows"]}

    assert "inference_route_id" in column_names
    assert "model_version" not in column_names
    assert "route-c91e" not in INCIDENT_ALERTS["INC-MODEL-001"]


def test_mcp_result_normalization_prefers_data_and_parses_text_json():
    payload = {"searchResults": [{"urn": "urn:li:dataset:test"}]}

    assert (
        normalize_mcp_result(
            FakeMCPResult(
                data=payload,
                structured_content={"wrapped": payload},
                content=[FakeTextContent(json.dumps(payload))],
            )
        )
        == payload
    )
    assert (
        normalize_mcp_result(FakeMCPResult(content=[FakeTextContent(json.dumps(payload))]))
        == payload
    )


def test_mcp_result_normalization_raises_tool_errors():
    with pytest.raises(RuntimeError, match="catalog unavailable"):
        normalize_mcp_result(
            FakeMCPResult(
                content=[FakeTextContent("catalog unavailable")],
                is_error=True,
            )
        )


def test_mcp_gateway_converts_tool_errors_into_agent_observations(monkeypatch):
    from fastmcp.exceptions import ToolError

    gateway = DataHubMCPGateway()

    async def failing_call(_name, _arguments):
        raise ToolError("invalid search syntax")

    monkeypatch.setattr(gateway, "_call", failing_call)

    with pytest.raises(RuntimeError, match="invalid search syntax"):
        gateway.call("search", {"query": "bad filter"})


def test_same_agent_loop_runs_both_profiles_and_engine_evaluates_after_submission(
    tmp_path: Path,
):
    truth_path = tmp_path / "truth.json"
    database_path = generate_factory_data(
        tmp_path / "factory.duckdb",
        ground_truth_path=truth_path,
    ).database_path
    evaluator = BenchmarkEvaluator(truth_path)

    for profile in ("DATAHUB_CONTEXT", "TABLES_ONLY"):
        backend = ScriptedBackend([_submission(MODEL_INCIDENT)])
        execution = AgentConditionRunner(
            database_path=database_path,
            backend_factory=lambda backend=backend: backend,
            profile=profile,
            catalog=FakeCatalog(),
        ).run(MODEL_INCIDENT)
        metrics = evaluator.evaluate(execution.condition_run)

        assert metrics.exact_action_set_match is True
        assert execution.investigation.backend == "SCRIPTED_TEST_BACKEND"
        assert execution.condition_run.execution_backend == "SCRIPTED_TEST_BACKEND"
        assert execution.investigation.execution_metadata["reasoning_effort"] == "medium"
        assert execution.investigation.execution_metadata["usage"]["totals"] == {
            "input_tokens": 10,
            "output_tokens": 4,
            "total_tokens": 14,
            "cached_input_tokens": 0,
            "cache_write_input_tokens": 0,
            "reasoning_output_tokens": 2,
        }
        assert len(
            execution.investigation.execution_metadata["system_prompt_sha256"]
        ) == 64
        assert backend.seen_tool_names[0] >= {"submit_investigation"}


def test_agent_executes_catalog_call_then_accepts_structured_submission(tmp_path: Path):
    database_path = generate_factory_data(tmp_path / "factory.duckdb").database_path
    catalog = FakeCatalog()
    backend = ScriptedBackend(
        [
            ToolCall(
                call_id="search",
                name="datahub_search",
                arguments={
                    "query": "/q inspection+decisions",
                    "filter": None,
                    "num_results": 5,
                },
            ),
            _submission(CAMERA_INCIDENT),
        ]
    )
    agent = InvestigationAgent(
        backend=backend,
        tools=build_tool_profile(
            "DATAHUB_CONTEXT",
            database_path=database_path,
            catalog=catalog,
        ),
        profile="DATAHUB_CONTEXT",
    )

    result = agent.investigate(CAMERA_INCIDENT)

    assert catalog.calls == ["search"]
    assert result.selector_value == CAMERA_INCIDENT.selector_value
    assert [call["name"] for call in result.tool_calls] == [
        "datahub_search",
        "submit_investigation",
    ]


def test_agent_can_resolve_model_route_from_bounded_datahub_context(tmp_path: Path):
    database_path = generate_factory_data(tmp_path / "factory.duckdb").database_path
    catalog = FakeCatalog()
    model_context = FakeModelContext()
    model_urn = (
        "urn:li:mlModel:(urn:li:dataPlatform:traceguard,quality_detector_v2,PROD)"
    )
    backend = ScriptedBackend(
        [
            ToolCall(
                call_id="model-context",
                name="datahub_get_model_deployment_context",
                arguments={"model_urn": model_urn},
            ),
            _submission(MODEL_INCIDENT),
        ]
    )
    agent = InvestigationAgent(
        backend=backend,
        tools=build_tool_profile(
            "DATAHUB_CONTEXT",
            database_path=database_path,
            catalog=catalog,
            model_context=model_context,
        ),
        profile="DATAHUB_CONTEXT",
    )

    result = agent.investigate(MODEL_INCIDENT)

    assert model_context.calls == [model_urn]
    assert result.selector_value == MODEL_INCIDENT.selector_value
    assert [call["name"] for call in result.tool_calls] == [
        "datahub_get_model_deployment_context",
        "submit_investigation",
    ]


def test_unresolved_governed_model_mapping_fails_safe_without_actions(tmp_path: Path):
    truth_path = tmp_path / "truth.json"
    database_path = generate_factory_data(
        tmp_path / "factory.duckdb",
        ground_truth_path=truth_path,
    ).database_path
    backend = ScriptedBackend(
        [
            ToolCall(
                call_id="submit",
                name="submit_investigation",
                arguments={
                    "selector_type": "INFERENCE_ROUTE",
                    "selector_value": UNRESOLVED_MODEL_ROUTE,
                    "evidence": ["Governed route-to-model mapping unavailable."],
                    "summary": "Safe abstention instead of guessing model identity.",
                },
            )
        ]
    )

    execution = AgentConditionRunner(
        database_path=database_path,
        backend_factory=lambda: backend,
        profile="TABLES_ONLY",
    ).run(MODEL_INCIDENT)
    metrics = BenchmarkEvaluator(truth_path).evaluate(execution.condition_run)

    assert execution.investigation.selector_value == UNRESOLVED_MODEL_ROUTE
    assert execution.condition_run.predictions == ()
    assert metrics.false_negative_lot_count == 7
    assert metrics.exact_action_set_match is False
