"""Publish a live receipt for the Agent's bounded DataHub model-context tool."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from dotenv import load_dotenv

from traceguard.agent import DataHubModelContextGateway
from traceguard.day0_assets import build_day0_assets


def build_live_receipt() -> dict[str, object]:
    model_urn = str(build_day0_assets().models[1].urn)
    context = DataHubModelContextGateway().get_model_deployment_context(model_urn)
    return {
        "schema_version": "1.0.0",
        "evidence_status": "LIVE",
        "generated_at": datetime.now(UTC).isoformat(),
        "read_surface": "ALLOW_LISTED_DATAHUB_MLMODEL_CONTEXT",
        "purpose": (
            "Prove that the same bounded tool exposed to the Agent can resolve the governed "
            "production model to the opaque inference route used by factory decisions."
        ),
        "context": context,
        "checks": {
            "production_stage_present": context["deployment_stage"] == "PRODUCTION",
            "opaque_route_present": bool(context["inference_route_id"]),
            "source_is_datahub_mlmodel_properties": (
                context["source"] == "DataHub MLModelProperties.customProperties"
            ),
        },
    }


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(
        description="Verify the Agent's bounded DataHub model-context read tool."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("examples/model-context-tool-live.json"),
    )
    args = parser.parse_args()
    receipt = build_live_receipt()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()
