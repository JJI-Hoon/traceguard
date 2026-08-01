"""One investigation loop with swappable DataHub context profiles.

The LLM resolves an incident-specific exposure selector and cites evidence. It never
classifies LOT risk or executes containment actions; those remain deterministic stages.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

import duckdb
from dotenv import load_dotenv

from traceguard.benchmark import ConditionRun, run_from_containment_plan
from traceguard.containment import (
    INCIDENTS,
    DeterministicContainmentEngine,
    IncidentSpec,
)

ProfileName = Literal["DATAHUB_CONTEXT", "TABLES_ONLY"]
SelectorType = Literal["CAMERA_CALIBRATION", "INFERENCE_ROUTE"]
UNRESOLVED_MODEL_ROUTE = "UNRESOLVED_NO_GOVERNED_MAPPING"

SYSTEM_INSTRUCTIONS = """\
You investigate silent production ML quality failures.

Find the exact exposure selector supported by available evidence. Use read-only tools to
inspect catalog context and factory tables. Do not classify risk, invent LOTs, or recommend
actions. Do not use production time alone as exposure evidence when a camera calibration or
governed inference route can be resolved.

For a model incident, do not treat route frequency, prediction distributions, decision timing,
delay/backfill patterns, or LOT patterns as model identity.
When DataHub tools are available, search for candidate MLModel URNs and use the bounded deployment
context tool to select the model explicitly marked PRODUCTION. When DataHub tools are absent,
do not guess a route from runtime statistics. Submit UNRESOLVED_NO_GOVERNED_MAPPING as the
selector_value and explain that the governed route-to-model mapping is unavailable. This safe
abstention is preferable to containment against an unverified route.

Finish by calling submit_investigation exactly once with:
- selector_type: CAMERA_CALIBRATION or INFERENCE_ROUTE
- selector_value: camera_id|calibration_id for camera incidents, or the opaque inference route
  mapped to the affected production model in DataHub, or UNRESOLVED_NO_GOVERNED_MAPPING when
  that authoritative mapping is unavailable
- evidence: concise evidence references, including DataHub URNs when DataHub tools are available
- summary: a short factual explanation
"""

INCIDENT_ALERTS = {
    "INC-CAMERA-001": (
        "A lighting and calibration drift alert fired for camera CAM-WELD-01 during "
        "2026-07-28 02:15 to 13:30 UTC. Determine which recorded camera calibration fed the "
        "AI inspection decisions. Other cameras were active in the same period."
    ),
    "INC-MODEL-001": (
        "A silent miss-rate alert fired for the production quality detector. Determine the "
        "exact inference_route_id mapped to the affected PRODUCTION model in governed metadata. "
        "Include delayed or backfilled decisions; production timestamps are not sufficient."
    ),
}


@dataclass(frozen=True)
class ToolCall:
    call_id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class BackendTurn:
    output_items: tuple[dict[str, Any], ...]
    tool_calls: tuple[ToolCall, ...]
    output_text: str = ""
    usage: dict[str, Any] | None = None


class ModelBackend(Protocol):
    name: str

    def respond(
        self,
        *,
        instructions: str,
        input_items: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> BackendTurn: ...


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[[dict[str, Any]], Any]

    def responses_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
            "strict": True,
        }


@dataclass(frozen=True)
class InvestigationResult:
    incident_id: str
    profile: ProfileName
    selector_type: SelectorType
    selector_value: str
    evidence: tuple[str, ...]
    summary: str
    backend: str
    model: str | None
    execution_metadata: dict[str, Any]
    tool_calls: tuple[dict[str, Any], ...]


@dataclass(frozen=True)
class AgentExecution:
    investigation: InvestigationResult
    condition_run: ConditionRun


class ReadOnlyDuckDBTools:
    """Bounded DuckDB access shared identically by both benchmark profiles."""

    _FORBIDDEN = re.compile(
        r"\b(ATTACH|COPY|CREATE|DELETE|DROP|EXPORT|IMPORT|INSERT|INSTALL|LOAD|"
        r"MERGE|PRAGMA|SET|TRUNCATE|UPDATE|VACUUM)\b",
        re.IGNORECASE,
    )

    def __init__(self, database_path: Path, max_rows: int = 100):
        self.database_path = database_path.resolve()
        self.max_rows = max_rows

    def list_tables(self, _arguments: dict[str, Any]) -> dict[str, Any]:
        return self._query(
            """
            SELECT table_schema, table_name
            FROM information_schema.tables
            WHERE table_schema = 'manufacturing'
            ORDER BY table_name
            """
        )

    def describe_table(self, arguments: dict[str, Any]) -> dict[str, Any]:
        table = self._validated_table(arguments["table"])
        return self._query(
            """
            SELECT column_name, data_type, is_nullable
            FROM information_schema.columns
            WHERE table_schema = 'manufacturing' AND table_name = ?
            ORDER BY ordinal_position
            """,
            [table],
        )

    def query_readonly(self, arguments: dict[str, Any]) -> dict[str, Any]:
        return self._query(self._validated_select(arguments["sql"]))

    def _query(
        self,
        sql: str,
        parameters: list[str] | None = None,
    ) -> dict[str, Any]:
        with duckdb.connect(str(self.database_path), read_only=True) as connection:
            cursor = connection.execute(sql, parameters or [])
            columns = [item[0] for item in cursor.description]
            rows = cursor.fetchmany(self.max_rows + 1)
        truncated = len(rows) > self.max_rows
        json_safe_rows = json.loads(
            json.dumps(
                [dict(zip(columns, row, strict=True)) for row in rows[: self.max_rows]],
                default=str,
            )
        )
        return {
            "columns": columns,
            "rows": json_safe_rows,
            "truncated": truncated,
        }

    @classmethod
    def _validated_select(cls, sql: str) -> str:
        normalized = sql.strip()
        if not normalized:
            raise ValueError("sql must not be empty")
        if ";" in normalized.rstrip(";"):
            raise ValueError("Only one SQL statement is allowed")
        normalized = normalized.rstrip(";").strip()
        if not re.match(r"^(SELECT|WITH)\b", normalized, re.IGNORECASE):
            raise ValueError("Only SELECT or WITH queries are allowed")
        if cls._FORBIDDEN.search(normalized):
            raise ValueError("SQL contains a forbidden operation")
        return normalized

    @staticmethod
    def _validated_table(table: str) -> str:
        normalized = table.removeprefix("manufacturing.")
        if not re.fullmatch(r"[a-z][a-z0-9_]*", normalized):
            raise ValueError("table must be a manufacturing table name")
        return normalized


class CatalogGateway(Protocol):
    def call(self, name: str, arguments: dict[str, Any]) -> Any: ...


class ModelContextGateway(Protocol):
    def get_model_deployment_context(self, model_urn: str) -> dict[str, Any]: ...


class DataHubModelContextGateway:
    """Read one allow-listed MLModel deployment context from DataHub.

    The public OSS MCP ``get_entities`` response does not currently expose the
    MLModel custom properties that bind an opaque inference route to the
    governed production model. This wrapper reads only that bounded aspect; it
    does not expose arbitrary SDK or GraphQL access to the agent.
    """

    _ALLOWED_CUSTOM_PROPERTIES = (
        "traceguard.deployment_stage",
        "traceguard.inference_route_id",
        "traceguard.deployed_from",
        "traceguard.deployed_until",
    )

    def __init__(
        self,
        server: str | None = None,
        token: str | None = None,
        *,
        graph: Any | None = None,
    ):
        self.server = server or os.getenv("DATAHUB_GMS_URL", "http://localhost:8080")
        self.token = token if token is not None else os.getenv("DATAHUB_GMS_TOKEN") or None
        self._graph = graph

    def get_model_deployment_context(self, model_urn: str) -> dict[str, Any]:
        if not model_urn.startswith("urn:li:mlModel:"):
            raise ValueError("model_urn must be a DataHub MLModel URN")

        from datahub.ingestion.graph.client import DataHubGraph
        from datahub.ingestion.graph.config import DatahubClientConfig
        from datahub.metadata.schema_classes import MLModelPropertiesClass

        graph = self._graph or DataHubGraph(
            config=DatahubClientConfig(server=self.server, token=self.token)
        )
        properties = graph.get_aspect(model_urn, MLModelPropertiesClass)
        if properties is None:
            raise RuntimeError(f"DataHub MLModel properties are missing for {model_urn}")

        custom_properties = properties.customProperties or {}
        bounded_properties = {
            key: custom_properties[key]
            for key in self._ALLOWED_CUSTOM_PROPERTIES
            if key in custom_properties
        }
        route_id = bounded_properties.get("traceguard.inference_route_id")
        deployment_stage = bounded_properties.get("traceguard.deployment_stage")
        if not route_id or not deployment_stage:
            raise RuntimeError(
                "DataHub MLModel is missing governed route or deployment-stage metadata"
            )

        return {
            "model_urn": model_urn,
            "deployment_stage": deployment_stage,
            "inference_route_id": route_id,
            "deployed_from": bounded_properties.get("traceguard.deployed_from"),
            "deployed_until": bounded_properties.get("traceguard.deployed_until"),
            "training_jobs": list(properties.trainingJobs or ()),
            "downstream_jobs": list(properties.downstreamJobs or ()),
            "source": "DataHub MLModelProperties.customProperties",
        }


def normalize_mcp_result(result: Any) -> Any:
    """Return the tool payload instead of a verbose FastMCP result representation."""
    is_error = bool(getattr(result, "is_error", False))
    data = getattr(result, "data", None)
    structured = getattr(result, "structured_content", None)
    content = getattr(result, "content", None)

    if is_error:
        error_text = "DataHub MCP tool returned an error"
        if content:
            texts = [item.text for item in content if isinstance(getattr(item, "text", None), str)]
            if texts:
                error_text = "\n".join(texts)
        raise RuntimeError(error_text)
    if data is not None:
        return data
    if structured is not None:
        return structured
    if content:
        texts = [item.text for item in content if isinstance(getattr(item, "text", None), str)]
        if len(texts) == 1:
            try:
                return json.loads(texts[0])
            except json.JSONDecodeError:
                return texts[0]
        if texts:
            return texts
    if hasattr(result, "model_dump"):
        return result.model_dump(mode="json", exclude_none=True)
    return str(result)


class DataHubMCPGateway:
    """Synchronous adapter around the public OSS DataHub MCP server."""

    def __init__(
        self,
        server: str | None = None,
        token: str | None = None,
        *,
        mutation_enabled: bool = False,
    ):
        self.server = server or os.getenv("DATAHUB_GMS_URL", "http://localhost:8080")
        self.token = token if token is not None else os.getenv("DATAHUB_GMS_TOKEN") or None
        self.mutation_enabled = mutation_enabled

    def call(self, name: str, arguments: dict[str, Any]) -> Any:
        from fastmcp.exceptions import ToolError

        try:
            return asyncio.run(self._call(name, arguments))
        except ToolError as exc:
            raise RuntimeError(f"DataHub MCP tool {name!r} failed: {exc}") from exc

    async def _call(self, name: str, arguments: dict[str, Any]) -> Any:
        from fastmcp import Client

        server_env = {
            "DATAHUB_GMS_URL": self.server,
            "TOOLS_IS_MUTATION_ENABLED": ("true" if self.mutation_enabled else "false"),
            "SAVE_DOCUMENT_TOOL_ENABLED": ("true" if self.mutation_enabled else "false"),
            "SAVE_DOCUMENT_PARENT_TITLE": "TraceGuard",
            "SAVE_DOCUMENT_ORGANIZE_BY_USER": "false",
            "SAVE_DOCUMENT_RESTRICT_UPDATES": "true",
            "PYTHONUTF8": "1",
        }
        if self.token:
            server_env["DATAHUB_GMS_TOKEN"] = self.token
        config = {
            "mcpServers": {
                "datahub": {
                    "command": sys.executable,
                    "args": ["-m", "mcp_server_datahub"],
                    "env": server_env,
                }
            }
        }
        async with Client(config, timeout=60) as client:
            result = await client.call_tool(name, arguments)
        return normalize_mcp_result(result)


def _object_schema(
    properties: dict[str, Any],
    required: list[str],
) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


def build_tool_profile(
    profile: ProfileName,
    *,
    database_path: Path,
    catalog: CatalogGateway | None = None,
    model_context: ModelContextGateway | None = None,
) -> tuple[ToolDefinition, ...]:
    tables = ReadOnlyDuckDBTools(database_path)
    common = [
        ToolDefinition(
            name="list_factory_tables",
            description="List runtime manufacturing tables. Returns table_schema and table_name.",
            parameters=_object_schema({}, []),
            handler=tables.list_tables,
        ),
        ToolDefinition(
            name="describe_factory_table",
            description="Describe columns for one manufacturing table.",
            parameters=_object_schema(
                {"table": {"type": "string", "description": "Table name without schema."}},
                ["table"],
            ),
            handler=tables.describe_table,
        ),
        ToolDefinition(
            name="query_factory_readonly",
            description=(
                "Run one bounded, read-only SELECT/WITH query against the DuckDB runtime. "
                "Use the manufacturing schema explicitly."
            ),
            parameters=_object_schema(
                {"sql": {"type": "string", "description": "One read-only SQL query."}},
                ["sql"],
            ),
            handler=tables.query_readonly,
        ),
    ]
    if profile == "TABLES_ONLY":
        return tuple(common)
    if profile != "DATAHUB_CONTEXT":
        raise ValueError(f"Unsupported profile: {profile}")
    gateway = catalog or DataHubMCPGateway()
    deployment_context = model_context or DataHubModelContextGateway()
    catalog_tools = [
        ToolDefinition(
            name="datahub_search",
            description=(
                "Search DataHub metadata. Start full-text queries with /q and set filter to null. "
                "Returns entity URNs and catalog metadata."
            ),
            parameters=_object_schema(
                {
                    "query": {"type": "string"},
                    "filter": {
                        "type": "null",
                        "description": "Always null; this bounded tool does not expose filter DSL.",
                    },
                    "num_results": {"type": "integer", "minimum": 1, "maximum": 20},
                },
                ["query", "filter", "num_results"],
            ),
            handler=lambda arguments: gateway.call("search", arguments),
        ),
        ToolDefinition(
            name="datahub_get_lineage",
            description=(
                "Get DataHub upstream or downstream lineage for an entity URN. Returns bounded "
                "graph context and entity metadata."
            ),
            parameters=_object_schema(
                {
                    "urn": {"type": "string"},
                    "upstream": {"type": "boolean"},
                    "max_hops": {"type": "integer", "minimum": 1, "maximum": 3},
                    "max_results": {"type": "integer", "minimum": 1, "maximum": 50},
                },
                ["urn", "upstream", "max_hops", "max_results"],
            ),
            handler=lambda arguments: gateway.call("get_lineage", arguments),
        ),
        ToolDefinition(
            name="datahub_get_entities",
            description="Get detailed DataHub metadata for one or more exact entity URNs.",
            parameters=_object_schema(
                {
                    "urns": {
                        "type": "array",
                        "items": {"type": "string"},
                        "minItems": 1,
                        "maxItems": 10,
                    }
                },
                ["urns"],
            ),
            handler=lambda arguments: gateway.call("get_entities", arguments),
        ),
        ToolDefinition(
            name="datahub_get_model_deployment_context",
            description=(
                "Read the bounded deployment context for one exact DataHub MLModel URN. "
                "Use this after catalog search identifies a candidate model. Returns the "
                "governed deployment stage, opaque inference route, deployment interval, "
                "and linked jobs. It is the authoritative route mapping for model incidents."
            ),
            parameters=_object_schema(
                {
                    "model_urn": {
                        "type": "string",
                        "description": "One exact urn:li:mlModel:... value from DataHub search.",
                    }
                },
                ["model_urn"],
            ),
            handler=lambda arguments: deployment_context.get_model_deployment_context(
                arguments["model_urn"]
            ),
        ),
    ]
    return tuple([*common, *catalog_tools])


SUBMIT_TOOL = ToolDefinition(
    name="submit_investigation",
    description="Submit the resolved exposure selector and its evidence. This ends investigation.",
    parameters=_object_schema(
        {
            "selector_type": {
                "type": "string",
                "enum": ["CAMERA_CALIBRATION", "INFERENCE_ROUTE"],
            },
            "selector_value": {"type": "string", "minLength": 1},
            "evidence": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 1,
            },
            "summary": {"type": "string", "minLength": 1},
        },
        ["selector_type", "selector_value", "evidence", "summary"],
    ),
    handler=lambda arguments: arguments,
)


class OpenAIResponsesBackend:
    """OpenAI Responses API function-calling adapter."""

    name = "OPENAI_RESPONSES_API"

    def __init__(self, model: str | None = None):
        from openai import OpenAI

        self.model = model or os.getenv("OPENAI_MODEL", "gpt-5.6-sol")
        self.reasoning_effort = os.getenv("OPENAI_REASONING_EFFORT", "medium")
        if self.reasoning_effort not in {
            "none",
            "low",
            "medium",
            "high",
            "xhigh",
            "max",
        }:
            raise ValueError("OPENAI_REASONING_EFFORT is not supported")
        self.min_request_interval_seconds = float(
            os.getenv("OPENAI_MIN_REQUEST_INTERVAL_SECONDS", "0")
        )
        if self.min_request_interval_seconds < 0:
            raise ValueError("OPENAI_MIN_REQUEST_INTERVAL_SECONDS must be non-negative")
        self._last_request_started_at: float | None = None
        self.client = OpenAI()

    def _pace_request(self) -> None:
        if self._last_request_started_at is not None:
            elapsed = time.monotonic() - self._last_request_started_at
            remaining = self.min_request_interval_seconds - elapsed
            if remaining > 0:
                time.sleep(remaining)
        self._last_request_started_at = time.monotonic()

    def respond(
        self,
        *,
        instructions: str,
        input_items: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> BackendTurn:
        self._pace_request()
        response = self.client.responses.create(
            model=self.model,
            instructions=instructions,
            input=input_items,
            tools=tools,
            reasoning={"effort": self.reasoning_effort},
            text={"verbosity": "low"},
            store=False,
        )
        output_items = tuple(
            item.model_dump(mode="json", exclude_none=True) for item in response.output
        )
        calls = tuple(
            ToolCall(
                call_id=item.call_id,
                name=item.name,
                arguments=json.loads(item.arguments),
            )
            for item in response.output
            if item.type == "function_call"
        )
        return BackendTurn(
            output_items=output_items,
            tool_calls=calls,
            output_text=response.output_text,
            usage=(
                response.usage.model_dump(mode="json", exclude_none=True)
                if response.usage is not None
                else None
            ),
        )


def _canonical_sha256(payload: Any) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _aggregate_usage(turns: list[dict[str, Any]]) -> dict[str, Any]:
    total_fields = ("input_tokens", "output_tokens", "total_tokens")
    detail_fields = {
        "cached_input_tokens": ("input_tokens_details", "cached_tokens"),
        "cache_write_input_tokens": ("input_tokens_details", "cache_write_tokens"),
        "reasoning_output_tokens": ("output_tokens_details", "reasoning_tokens"),
    }
    totals = {
        field: sum(int(turn.get(field, 0) or 0) for turn in turns)
        for field in total_fields
    }
    for output_field, (section, field) in detail_fields.items():
        totals[output_field] = sum(
            int((turn.get(section) or {}).get(field, 0) or 0) for turn in turns
        )
    return {"turns": turns, "totals": totals}


class InvestigationAgent:
    """Profile-neutral loop: only the supplied tool registry differs between conditions."""

    def __init__(
        self,
        backend: ModelBackend,
        tools: tuple[ToolDefinition, ...],
        profile: ProfileName,
        max_turns: int = 12,
    ):
        self.backend = backend
        self.tools = tools
        self.profile = profile
        self.max_turns = max_turns

    def investigate(self, incident: IncidentSpec) -> InvestigationResult:
        registry = {tool.name: tool for tool in self.tools}
        schemas = [tool.responses_schema() for tool in (*self.tools, SUBMIT_TOOL)]
        incident_prompt = (
            f"Incident ID: {incident.incident_id}\n"
            f"Scenario: {incident.scenario_type}\n"
            f"Alert: {INCIDENT_ALERTS[incident.incident_id]}"
        )
        input_items: list[dict[str, Any]] = [
            {
                "role": "user",
                "content": incident_prompt,
            }
        ]
        trace: list[dict[str, Any]] = []
        usage_turns: list[dict[str, Any]] = []
        for _turn_index in range(1, self.max_turns + 1):
            turn = self.backend.respond(
                instructions=SYSTEM_INSTRUCTIONS,
                input_items=input_items,
                tools=schemas,
            )
            if turn.usage is not None:
                usage_turns.append(turn.usage)
            input_items.extend(turn.output_items)
            if not turn.tool_calls:
                raise RuntimeError("Agent returned no tool call before submitting investigation")
            for call in turn.tool_calls:
                if call.name == SUBMIT_TOOL.name:
                    result = self._validate_submission(incident, call.arguments)
                    trace.append(
                        {"name": call.name, "arguments": call.arguments, "result": "accepted"}
                    )
                    return InvestigationResult(
                        incident_id=incident.incident_id,
                        profile=self.profile,
                        selector_type=result["selector_type"],
                        selector_value=result["selector_value"],
                        evidence=tuple(result["evidence"]),
                        summary=result["summary"],
                        backend=self.backend.name,
                        model=getattr(self.backend, "model", None),
                        execution_metadata={
                            "model": getattr(self.backend, "model", None),
                            "reasoning_effort": getattr(
                                self.backend,
                                "reasoning_effort",
                                None,
                            ),
                            "min_request_interval_seconds": getattr(
                                self.backend,
                                "min_request_interval_seconds",
                                None,
                            ),
                            "system_prompt_sha256": _canonical_sha256(
                                SYSTEM_INSTRUCTIONS
                            ),
                            "incident_prompt_sha256": _canonical_sha256(
                                incident_prompt
                            ),
                            "tool_schema_sha256": _canonical_sha256(schemas),
                            "tool_names": [schema["name"] for schema in schemas],
                            "max_turns": self.max_turns,
                            "completed_turns": _turn_index,
                            "usage": _aggregate_usage(usage_turns),
                        },
                        tool_calls=tuple(trace),
                    )
                tool = registry.get(call.name)
                if tool is None:
                    raise RuntimeError(f"Agent requested unavailable tool: {call.name}")
                try:
                    output = tool.handler(call.arguments)
                    trace_output: Any = output
                except (RuntimeError, ValueError) as exc:
                    output = {"error": str(exc)}
                    trace_output = output
                trace.append(
                    {
                        "name": call.name,
                        "arguments": call.arguments,
                        "result": trace_output,
                    }
                )
                input_items.append(
                    {
                        "type": "function_call_output",
                        "call_id": call.call_id,
                        "output": json.dumps(output, default=str),
                    }
                )
        raise RuntimeError(f"Agent exceeded max_turns={self.max_turns}")

    @staticmethod
    def _validate_submission(
        incident: IncidentSpec,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        selector_type = arguments.get("selector_type")
        selector_value = str(arguments.get("selector_value", "")).strip()
        evidence = arguments.get("evidence")
        summary = str(arguments.get("summary", "")).strip()
        if selector_type not in {"CAMERA_CALIBRATION", "INFERENCE_ROUTE"}:
            raise ValueError("Invalid selector_type")
        if selector_type != incident.selector_type:
            raise ValueError("Submitted selector_type does not match the incident class")
        if not selector_value:
            raise ValueError("selector_value must not be empty")
        if selector_type == "CAMERA_CALIBRATION" and selector_value.count("|") != 1:
            raise ValueError("Camera selector_value must be camera_id|calibration_id")
        if (
            not isinstance(evidence, list)
            or not evidence
            or not all(isinstance(item, str) and item.strip() for item in evidence)
        ):
            raise ValueError("evidence must contain at least one non-empty string")
        if not summary:
            raise ValueError("summary must not be empty")
        return {
            "selector_type": selector_type,
            "selector_value": selector_value,
            "evidence": evidence,
            "summary": summary,
        }


class AgentConditionRunner:
    """Resolve context with an LLM, then delegate classification to the fixed engine."""

    def __init__(
        self,
        *,
        database_path: Path,
        backend_factory: Callable[[], ModelBackend],
        profile: ProfileName,
        catalog: CatalogGateway | None = None,
        model_context: ModelContextGateway | None = None,
    ):
        self.database_path = database_path.resolve()
        self.backend_factory = backend_factory
        self.profile = profile
        self.catalog = catalog
        self.model_context = model_context

    def run(self, incident: IncidentSpec, run_index: int = 1) -> AgentExecution:
        tools = build_tool_profile(
            self.profile,
            database_path=self.database_path,
            catalog=self.catalog,
            model_context=self.model_context,
        )
        agent = InvestigationAgent(
            backend=self.backend_factory(),
            tools=tools,
            profile=self.profile,
        )
        investigation = agent.investigate(incident)
        resolved_incident = IncidentSpec(
            incident_id=incident.incident_id,
            scenario_type=incident.scenario_type,
            selector_type=investigation.selector_type,
            selector_value=investigation.selector_value,
            time_window_start=incident.time_window_start,
            time_window_end=incident.time_window_end,
        )
        plan = DeterministicContainmentEngine(self.database_path).plan(resolved_incident)
        condition_run = run_from_containment_plan(
            plan,
            condition=f"AGENT_{self.profile}",
            run_index=run_index,
            context_profile=tuple(tool.name for tool in tools),
            execution_backend=investigation.backend,
        )
        return AgentExecution(investigation=investigation, condition_run=condition_run)


def write_execution(execution: AgentExecution, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(asdict(execution), indent=2) + "\n",
        encoding="utf-8",
    )


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Run one TraceGuard LLM investigation.")
    parser.add_argument("incident_id", choices=tuple(INCIDENTS))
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
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    execution = AgentConditionRunner(
        database_path=args.database,
        backend_factory=OpenAIResponsesBackend,
        profile=args.profile,
    ).run(INCIDENTS[args.incident_id])
    write_execution(execution, args.output)
    print(json.dumps(asdict(execution), indent=2))


if __name__ == "__main__":
    main()
