from __future__ import annotations

from dataclasses import dataclass

from datahub.sdk import DataFlow, DataJob, Dataset, MLModel, MLModelGroup

from traceguard.synthetic_factory import (
    GENERATOR_VERSION,
    INFERENCE_ROUTE_BY_MODEL,
    TABLE_SCHEMAS,
)


@dataclass(frozen=True)
class Day0Assets:
    datasets: tuple[Dataset, ...]
    flows: tuple[DataFlow, ...]
    jobs: tuple[DataJob, ...]
    model_group: MLModelGroup
    models: tuple[MLModel, ...]

    @property
    def entities(self) -> tuple[object, ...]:
        return (
            *self.datasets,
            *self.flows,
            *self.jobs,
            self.model_group,
            *self.models,
        )

    @property
    def decision_dataset_urn(self) -> str:
        decision = next(
            dataset
            for dataset in self.datasets
            if dataset.urn.name == "manufacturing.inspection_decisions"
        )
        return str(decision.urn)


def build_day0_assets() -> Day0Assets:
    def dataset(
        name: str,
        display_name: str,
        description: str,
        upstreams: tuple[Dataset, ...] = (),
    ) -> Dataset:
        return Dataset(
            platform="duckdb",
            name=f"manufacturing.{name}",
            display_name=display_name,
            description=description,
            subtype="Table",
            schema=list(TABLE_SCHEMAS[name]),
            upstreams=[str(upstream.urn) for upstream in upstreams] or None,
            custom_properties={
                "traceguard.synthetic_only": "true",
                "traceguard.generator_version": GENERATOR_VERSION,
                "traceguard.database": "traceguard.duckdb",
            },
        )

    training_examples = dataset(
        "model_training_examples",
        "Quality-model training examples",
        (
            "Eight hundred synthetic labeled examples used to train the real v1 and v2 "
            "logistic-regression artifacts. Fifty subtle-defect labels are corrupted only "
            "in the v2 training slice."
        ),
    )
    lots = dataset(
        "production_lots",
        "Production lots",
        "Thirty synthetic EV battery-cell tab-weld production LOTs.",
    )
    observations = dataset(
        "camera_observations",
        "Camera observations",
        "Synthetic weld-inspection camera telemetry and non-resolving image URIs.",
        (lots,),
    )
    features = dataset(
        "inspection_features",
        "Inspection features",
        "Deterministic visual weld features derived from camera observations.",
        (observations,),
    )
    decisions = dataset(
        "inspection_decisions",
        "AI inspection decisions",
        (
            "Per-unit PASS or DEFECT decisions. Rows contain only an opaque inference route; "
            "the governed route-to-model mapping is stored on DataHub MLModel entities."
        ),
        (features,),
    )
    inventory = dataset(
        "inventory_units",
        "Inventory units",
        "Current synthetic warehouse status for every physical unit.",
        (lots,),
    )
    shipments = dataset(
        "shipments",
        "Shipments",
        "Five synthetic shipments spanning planned through delivered states.",
    )
    shipment_items = dataset(
        "shipment_items",
        "Shipment items",
        "Unit-level bridge from physical inventory and LOTs to shipments.",
        (inventory, shipments),
    )
    containment_actions = dataset(
        "containment_actions",
        "Containment actions",
        "Governed TraceGuard actions; initially empty until an incident is approved.",
        (decisions, lots, inventory, shipments, shipment_items),
    )

    factory_flow = DataFlow(
        platform="traceguard",
        name="factory_operations_pipeline",
        display_name="TraceGuard factory operations pipeline",
    )
    ml_flow = DataFlow(
        platform="traceguard",
        name="quality_model_pipeline",
        display_name="TraceGuard quality model pipeline",
    )
    containment_flow = DataFlow(
        platform="traceguard",
        name="physical_exposure_pipeline",
        display_name="TraceGuard physical exposure pipeline",
    )
    capture_observations = DataJob(
        flow=factory_flow,
        name="capture_weld_observations",
        inlets=[str(lots.urn)],
        outlets=[str(observations.urn)],
    )
    extract_features = DataJob(
        flow=ml_flow,
        name="extract_features",
        inlets=[str(observations.urn)],
        outlets=[str(features.urn)],
    )
    train_model = DataJob(
        flow=ml_flow,
        name="train_quality_detector",
        inlets=[str(training_examples.urn)],
    )
    run_inference = DataJob(
        flow=ml_flow,
        name="run_quality_inference",
        inlets=[str(features.urn)],
        outlets=[str(decisions.urn)],
    )
    sync_inventory = DataJob(
        flow=factory_flow,
        name="sync_inventory_units",
        inlets=[str(lots.urn)],
        outlets=[str(inventory.urn)],
    )
    assemble_shipments = DataJob(
        flow=factory_flow,
        name="assemble_shipment_items",
        inlets=[str(inventory.urn), str(shipments.urn)],
        outlets=[str(shipment_items.urn)],
    )
    resolve_exposure = DataJob(
        flow=containment_flow,
        name="resolve_physical_exposure",
        inlets=[
            str(decisions.urn),
            str(lots.urn),
            str(inventory.urn),
            str(shipments.urn),
            str(shipment_items.urn),
        ],
        outlets=[str(containment_actions.urn)],
    )

    model_group = MLModelGroup(
        id="quality_detector",
        platform="traceguard",
        name="Quality detector",
        description="Synthetic visual weld-quality detector used by the TraceGuard demo.",
        training_jobs=[str(train_model.urn)],
        downstream_jobs=[str(run_inference.urn)],
    )
    model_versions = []
    for version in ("v1", "v2"):
        model = MLModel(
            id=f"quality_detector_{version}",
            platform="traceguard",
            name=f"Quality detector {version}",
            version=version.removeprefix("v"),
            description="Synthetic model version for the TraceGuard incident scenarios.",
            # Passing the SDK entity object serializes its repr instead of its URN in 1.6.0.16.
            model_group=str(model_group.urn),
            training_jobs=[str(train_model.urn)],
            downstream_jobs=[str(run_inference.urn)],
            custom_properties={
                "traceguard.model_version": version,
                "traceguard.demo_only": "true",
                "traceguard.algorithm": "batch-gradient-descent-logistic-regression",
                "traceguard.artifact": f"work/models/quality_detector_{version}.json",
                "traceguard.training_dataset": str(training_examples.urn),
                "traceguard.deployment_stage": (
                    "PRODUCTION" if version == "v2" else "SUPERSEDED"
                ),
                "traceguard.inference_job": str(run_inference.urn),
                "traceguard.inference_route_id": INFERENCE_ROUTE_BY_MODEL[version],
                "traceguard.deployed_from": (
                    "2026-07-28T13:30:00Z"
                    if version == "v2"
                    else "2026-07-01T00:00:00Z"
                ),
                "traceguard.deployed_until": (
                    "OPEN"
                    if version == "v2"
                    else "2026-07-28T13:30:00Z"
                ),
            },
        )
        model_versions.append(model)

    return Day0Assets(
        datasets=(
            training_examples,
            lots,
            observations,
            features,
            decisions,
            inventory,
            shipments,
            shipment_items,
            containment_actions,
        ),
        flows=(factory_flow, ml_flow, containment_flow),
        jobs=(
            capture_observations,
            extract_features,
            train_model,
            run_inference,
            sync_inventory,
            assemble_shipments,
            resolve_exposure,
        ),
        model_group=model_group,
        models=tuple(model_versions),
    )
