from __future__ import annotations

import argparse
import os

from datahub.api.entities.structuredproperties.structuredproperties import (
    AllowedValue,
    StructuredProperties,
)
from datahub.ingestion.graph.client import DataHubGraph
from datahub.ingestion.graph.config import DatahubClientConfig
from datahub.sdk import DataHubClient, GlossaryTerm, Tag
from dotenv import load_dotenv

from traceguard.day0_assets import build_day0_assets

CONTAINMENT_STATE_URN = "urn:li:structuredProperty:traceguard.containmentState"
TRACEGUARD_TAGS = (
    ("TRACEGUARD_RED", "Immediate hold or recall required.", "#D32F2F"),
    ("TRACEGUARD_AMBER", "Human-reviewed reinspection required.", "#F9A825"),
    ("TRACEGUARD_GREEN", "No incident-specific containment required.", "#388E3C"),
    ("TRACEGUARD_QUARANTINED", "Asset quarantined from production use.", "#7B1FA2"),
)


def seed(server: str, token: str | None = None) -> None:
    graph = DataHubGraph(config=DatahubClientConfig(server=server, token=token))
    client = DataHubClient(graph=graph)
    client.test_connection()

    assets = build_day0_assets()
    for entity in assets.entities:
        client.entities.upsert(entity)

    client.entities.upsert(
        GlossaryTerm(
            id="TraceGuard.ContainmentState",
            display_name="Containment state",
            definition=(
                "Governed state of a TraceGuard investigation: pending approval, approved, "
                "or blocked by a safety guardrail."
            ),
        )
    )
    for name, description, color in TRACEGUARD_TAGS:
        client.entities.upsert(
            Tag(
                name=name,
                display_name=name.removeprefix("TRACEGUARD_").replace("_", " ").title(),
                description=description,
                color=color,
            )
        )

    containment_state = StructuredProperties(
        urn=CONTAINMENT_STATE_URN,
        qualified_name="traceguard.containmentState",
        display_name="TraceGuard containment state",
        description="Governed state of a TraceGuard containment investigation.",
        type="string",
        entity_types=["dataset", "mlModel"],
        cardinality="SINGLE",
        allowed_values=[
            AllowedValue(value="PENDING_APPROVAL"),
            AllowedValue(value="APPROVED"),
            AllowedValue(value="BLOCKED"),
        ],
    )
    for proposal in containment_state.generate_mcps():
        graph.emit_mcp(proposal)

    print("Seeded TraceGuard Day-0 assets.")
    print(f"Decision dataset: {assets.decision_dataset_urn}")
    print(f"Production model: {assets.models[1].urn}")
    print(f"Structured property: {CONTAINMENT_STATE_URN}")


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Seed TraceGuard metadata into DataHub Core.")
    parser.add_argument(
        "--server",
        default=os.getenv("DATAHUB_GMS_URL", "http://localhost:8080"),
        help="DataHub GMS URL",
    )
    parser.add_argument("--token", default=os.getenv("DATAHUB_GMS_TOKEN") or None)
    args = parser.parse_args()
    seed(args.server, args.token)


if __name__ == "__main__":
    main()
