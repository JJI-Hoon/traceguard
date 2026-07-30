from __future__ import annotations

import argparse
import asyncio
import os
import sys

from dotenv import load_dotenv
from fastmcp import Client

from traceguard.datahub_graphql import DataHubGraphQLClient
from traceguard.day0_assets import build_day0_assets
from traceguard.day0_seed import CONTAINMENT_STATE_URN, seed
from traceguard.mcp_contract import (
    missing_tools,
    unexpectedly_present_tools,
)

DAY0_DOCUMENT_URN = "urn:li:document:shared-d044ff54-a78a-434f-b250-500f2b31d8db"


async def run_mcp_smoke(server: str, token: str | None) -> None:
    assets = build_day0_assets()
    server_env = {
        "DATAHUB_GMS_URL": server,
        "TOOLS_IS_MUTATION_ENABLED": "true",
        "SAVE_DOCUMENT_TOOL_ENABLED": "true",
        "SAVE_DOCUMENT_PARENT_TITLE": "TraceGuard",
        "SAVE_DOCUMENT_ORGANIZE_BY_USER": "false",
        "SAVE_DOCUMENT_RESTRICT_UPDATES": "true",
        "PYTHONUTF8": "1",
    }
    if token:
        server_env["DATAHUB_GMS_TOKEN"] = token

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
        tools = await client.list_tools()
        tool_names = frozenset(tool.name for tool in tools)
        missing = missing_tools(tool_names)
        unexpected = unexpectedly_present_tools(tool_names)
        if missing or unexpected:
            raise RuntimeError(
                f"MCP contract mismatch: missing={sorted(missing)}, "
                f"unexpectedly_present={sorted(unexpected)}"
            )

        property_result = await client.call_tool(
            "add_structured_properties",
            {
                "property_values": {
                    CONTAINMENT_STATE_URN: ["PENDING_APPROVAL"],
                },
                "entity_urns": [assets.decision_dataset_urn],
            },
        )
        print(f"MCP add_structured_properties: {property_result}")

        document_result = await client.call_tool(
            "save_document",
            {
                "document_type": "Analysis",
                "title": "TraceGuard Day-0 Core Capability Spike",
                "urn": DAY0_DOCUMENT_URN,
                "content": (
                    "# TraceGuard Day-0 Core Capability Spike\n\n"
                    "Verified against DataHub Core 1.6.0 with the public OSS MCP server 0.6.0.\n\n"
                    "- MCP mutations were explicitly enabled.\n"
                    "- The inspection decision asset accepted a governed containment state.\n"
                    "- Incident creation is handled through a narrow GraphQL wrapper, not MCP.\n"
                    "- Agent Registry and Change Proposals are outside the Core 1.6 MVP.\n"
                ),
                "topics": ["TraceGuard", "Governed AI", "Quality Containment"],
                "related_assets": [
                    assets.decision_dataset_urn,
                    str(assets.models[1].urn),
                ],
            },
        )
        print(f"MCP save_document: {document_result}")


def run_incident_smoke(endpoint: str) -> str:
    assets = build_day0_assets()
    incident_urn = DataHubGraphQLClient(
        endpoint=endpoint,
        token=os.getenv("DATAHUB_GMS_TOKEN") or None,
    ).raise_incident(
        resource_urn=assets.decision_dataset_urn,
        title="TraceGuard Day-0 silent model failure",
        description=(
            "Capability spike incident for a synthetic inspection-model failure. "
            "No real production data or action is involved."
        ),
    )
    print(f"GraphQL raiseIncident: {incident_urn}")
    return incident_urn


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Run live TraceGuard Day-0 DataHub probes.")
    parser.add_argument(
        "--server",
        default=os.getenv("DATAHUB_GMS_URL", "http://localhost:8080"),
    )
    parser.add_argument(
        "--graphql-endpoint",
        default=os.getenv("DATAHUB_GRAPHQL_URL", "http://localhost:8080/api/graphql"),
    )
    parser.add_argument(
        "--step",
        choices=("all", "seed", "mcp", "incident"),
        default="all",
        help="Run one isolated step while debugging, or the complete smoke sequence.",
    )
    args = parser.parse_args()
    token = os.getenv("DATAHUB_GMS_TOKEN") or None

    if args.step in {"all", "seed"}:
        seed(args.server, token)
    if args.step in {"all", "mcp"}:
        asyncio.run(run_mcp_smoke(args.server, token))
    if args.step in {"all", "incident"}:
        run_incident_smoke(args.graphql_endpoint)


if __name__ == "__main__":
    main()
