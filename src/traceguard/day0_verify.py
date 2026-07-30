from __future__ import annotations

import argparse
import json
import os

from datahub.ingestion.graph.client import DataHubGraph
from datahub.ingestion.graph.config import DatahubClientConfig
from datahub.metadata.schema_classes import (
    MLModelPropertiesClass,
    SchemaMetadataClass,
    StructuredPropertiesClass,
)
from dotenv import load_dotenv

from traceguard.datahub_graphql import DataHubGraphQLClient
from traceguard.day0_assets import build_day0_assets
from traceguard.day0_seed import CONTAINMENT_STATE_URN
from traceguard.synthetic_factory import INFERENCE_ROUTE_BY_MODEL

SCHEMA_QUERY = """
query TraceGuardCapabilityProbe {
  __schema {
    types { name }
    mutationType { fields { name } }
  }
}
"""

ENTITY_QUERY = """
query TraceGuardEntityProbe($urn: String!) {
  entity(urn: $urn) { urn type }
}
"""


def verify(server: str, graphql_endpoint: str, token: str | None) -> dict[str, object]:
    assets = build_day0_assets()
    graph = DataHubGraph(config=DatahubClientConfig(server=server, token=token))

    missing_entities = [
        str(entity.urn)
        for entity in assets.entities
        if not graph.exists(str(entity.urn))
    ]
    if missing_entities:
        raise RuntimeError(f"Seeded entities are missing: {missing_entities}")

    missing_schemas = [
        str(dataset.urn)
        for dataset in assets.datasets
        if graph.get_aspect(str(dataset.urn), SchemaMetadataClass) is None
    ]
    if missing_schemas:
        raise RuntimeError(f"Seeded dataset schemas are missing: {missing_schemas}")

    model_properties = graph.get_aspect(str(assets.models[1].urn), MLModelPropertiesClass)
    if model_properties is None:
        raise RuntimeError("Production MLModel properties are missing")
    expected_jobs = {str(job.urn) for job in assets.jobs}
    if not set(model_properties.trainingJobs or ()) <= expected_jobs:
        raise RuntimeError("MLModel training lineage does not point to seeded DataJobs")
    if not set(model_properties.downstreamJobs or ()) <= expected_jobs:
        raise RuntimeError("MLModel inference lineage does not point to seeded DataJobs")
    custom_properties = model_properties.customProperties or {}
    if custom_properties.get("traceguard.inference_route_id") != (
        INFERENCE_ROUTE_BY_MODEL["v2"]
    ):
        raise RuntimeError("Production MLModel is missing the governed inference route mapping")
    if custom_properties.get("traceguard.deployment_stage") != "PRODUCTION":
        raise RuntimeError("Production MLModel lifecycle metadata is missing")

    structured_properties = graph.get_aspect(
        assets.decision_dataset_urn,
        StructuredPropertiesClass,
    )
    assignments = structured_properties.properties if structured_properties else []
    containment_assignment = next(
        (
            assignment
            for assignment in assignments
            if assignment.propertyUrn == CONTAINMENT_STATE_URN
        ),
        None,
    )
    if containment_assignment is None:
        raise RuntimeError("MCP structured-property assignment is missing")

    graphql = DataHubGraphQLClient(
        endpoint=graphql_endpoint,
        token=token,
    )
    model_entity = graphql.execute(
        ENTITY_QUERY,
        {"urn": str(assets.models[1].urn)},
    ).get("entity")
    if not model_entity:
        raise RuntimeError("Production MLModel is not resolvable through Core GraphQL")

    schema = graphql.execute(SCHEMA_QUERY, {})
    schema_data = schema["__schema"]
    type_names = {item["name"] for item in schema_data["types"]}
    mutation_names = {
        item["name"] for item in schema_data["mutationType"]["fields"]
    }

    agent_types = sorted(
        name
        for name in type_names
        if any(marker in name.lower() for marker in ("aiagent", "agentskill"))
    )
    proposal_mutations = sorted(
        name for name in mutation_names if "proposal" in name.lower()
    )
    if "raiseIncident" not in mutation_names:
        raise RuntimeError("Core GraphQL schema does not expose raiseIncident")

    result: dict[str, object] = {
        "seeded_entity_count": len(assets.entities),
        "dataset_schema_count": len(assets.datasets),
        "production_model_urn": str(assets.models[1].urn),
        "production_model_graphql_type": model_entity["type"],
        "training_jobs": model_properties.trainingJobs or [],
        "downstream_jobs": model_properties.downstreamJobs or [],
        "production_inference_route_id": custom_properties[
            "traceguard.inference_route_id"
        ],
        "production_deployment_stage": custom_properties[
            "traceguard.deployment_stage"
        ],
        "production_deployed_from": custom_properties["traceguard.deployed_from"],
        "production_deployed_until": custom_properties["traceguard.deployed_until"],
        "containment_state": str(containment_assignment.values[0]),
        "raise_incident_available": True,
        "agent_registry_types": agent_types,
        "proposal_mutations": proposal_mutations,
    }
    print(json.dumps(result, indent=2))
    return result


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Verify live TraceGuard Day-0 Core state.")
    parser.add_argument(
        "--server",
        default=os.getenv("DATAHUB_GMS_URL", "http://localhost:8080"),
    )
    parser.add_argument(
        "--graphql-endpoint",
        default=os.getenv("DATAHUB_GRAPHQL_URL", "http://localhost:8080/api/graphql"),
    )
    args = parser.parse_args()
    verify(
        server=args.server,
        graphql_endpoint=args.graphql_endpoint,
        token=os.getenv("DATAHUB_GMS_TOKEN") or None,
    )


if __name__ == "__main__":
    main()
