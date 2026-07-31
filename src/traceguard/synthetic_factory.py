from __future__ import annotations

import argparse
import hashlib
import json
import math
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb

GENERATOR_VERSION = "2.2.0"
CAMERA_INCIDENT_ID = "INC-CAMERA-001"
MODEL_INCIDENT_ID = "INC-MODEL-001"
INFERENCE_ROUTE_BY_MODEL = {
    "v1": "route-7f3a",
    "v2": "route-c91e",
}

# Fixture contracts are explicit so that the containment engine cannot shape its own benchmark.
CAMERA_WINDOW_LOTS = frozenset(f"LOT-{index:03d}" for index in range(4, 19))
CAMERA_EXPOSED_LOTS = frozenset(
    {"LOT-004", "LOT-005", "LOT-007", "LOT-008", "LOT-009", "LOT-010",
     "LOT-011", "LOT-012", "LOT-013", "LOT-015", "LOT-016", "LOT-018"}
)
CAMERA_ACTIONABLE_LOTS = frozenset(
    {"LOT-004", "LOT-005", "LOT-007", "LOT-008", "LOT-009", "LOT-010", "LOT-011"}
)
MODEL_WINDOW_LOTS = frozenset(f"LOT-{index:03d}" for index in range(19, 31))
MODEL_EXPOSED_LOTS = frozenset(
    {
        "LOT-001",
        "LOT-002",
        "LOT-003",
        "LOT-006",
        "LOT-012",
        "LOT-013",
        "LOT-014",
        "LOT-015",
        "LOT-016",
        "LOT-019",
        "LOT-020",
        "LOT-022",
        "LOT-023",
        "LOT-025",
        "LOT-026",
    }
)
MODEL_ACTIONABLE_LOTS = frozenset(
    {"LOT-002", "LOT-019", "LOT-020", "LOT-022", "LOT-023", "LOT-025", "LOT-026"}
)

# The two opaque inference routes deliberately have matched 15-LOT cohorts and
# matched 8-cleared / 7-actionable physical profiles. This prevents a tables-only
# agent from recovering the affected route from a simple count, time, LOT-ID, QMS,
# or shipment-status fingerprint. Camera action and exposure contracts are unchanged.
REINSPECTION_CLEARED_LOTS = frozenset(
    {
        "LOT-001",
        "LOT-003",
        "LOT-006",
        "LOT-012",
        "LOT-013",
        "LOT-014",
        "LOT-015",
        "LOT-017",
        "LOT-021",
        "LOT-024",
        "LOT-027",
        "LOT-028",
        "LOT-030",
    }
)
NON_SUSCEPTIBLE_LOTS = frozenset({"LOT-016", "LOT-018", "LOT-029"})
LOT_SIZE_OVERRIDES = {
    "LOT-001": 4,
    "LOT-003": 5,
    "LOT-004": 4,
    "LOT-005": 4,
    "LOT-006": 5,
    "LOT-007": 4,
    "LOT-008": 4,
    "LOT-009": 4,
    "LOT-010": 4,
    "LOT-011": 4,
    "LOT-012": 4,
    "LOT-013": 4,
    "LOT-014": 5,
    "LOT-015": 4,
    "LOT-016": 4,
    "LOT-018": 3,
    "LOT-021": 7,
    "LOT-027": 7,
    "LOT-029": 7,
    "LOT-030": 8,
}
FEATURE_ORDER = (
    "brightness_mean",
    "weld_width_mm",
    "edge_contrast",
    "texture_score",
)

TABLE_SCHEMAS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "model_training_examples": (
        ("example_id", "VARCHAR", "Deterministic model-training example identifier."),
        ("model_version", "VARCHAR", "Model version whose training set contains the row."),
        ("brightness_mean", "DOUBLE", "Normalized mean image brightness."),
        ("weld_width_mm", "DOUBLE", "Measured weld width in millimeters."),
        ("edge_contrast", "DOUBLE", "Normalized weld-edge contrast."),
        ("texture_score", "DOUBLE", "Normalized weld texture score."),
        ("reference_label", "INTEGER", "Synthetic reference label before corruption."),
        ("training_label", "INTEGER", "Label used by the model training run."),
        ("label_quality", "VARCHAR", "VERIFIED or CORRUPTED_SUBTLE_DEFECT."),
    ),
    "production_lots": (
        ("lot_id", "VARCHAR", "Synthetic production LOT identifier."),
        ("product_code", "VARCHAR", "Synthetic battery-cell product code."),
        ("line_id", "VARCHAR", "Synthetic manufacturing line identifier."),
        ("started_at", "TIMESTAMPTZ", "LOT production start time."),
        ("completed_at", "TIMESTAMPTZ", "LOT production completion time."),
        ("unit_count", "INTEGER", "Number of physical units in the LOT."),
        (
            "weld_underwidth_susceptible",
            "BOOLEAN",
            "Whether the product can be affected by the incident failure mode.",
        ),
        (
            "post_process_reinspection_status",
            "VARCHAR",
            "NOT_RUN or PASS_AFTER_REWORK downstream QMS evidence.",
        ),
    ),
    "camera_observations": (
        ("observation_id", "VARCHAR", "Synthetic camera observation identifier."),
        ("unit_id", "VARCHAR", "Physical unit identifier."),
        ("lot_id", "VARCHAR", "Production LOT identifier."),
        ("captured_at", "TIMESTAMPTZ", "Observation timestamp."),
        ("camera_id", "VARCHAR", "Inspection camera identifier."),
        ("illumination_lux", "DOUBLE", "Measured inspection illumination in lux."),
        ("calibration_id", "VARCHAR", "Camera calibration identifier."),
        ("exposure_ms", "DOUBLE", "Camera exposure time in milliseconds."),
        ("image_uri", "VARCHAR", "Non-resolving synthetic image URI."),
    ),
    "inspection_features": (
        ("feature_id", "VARCHAR", "Synthetic feature-record identifier."),
        ("unit_id", "VARCHAR", "Physical unit identifier."),
        ("lot_id", "VARCHAR", "Production LOT identifier."),
        ("computed_at", "TIMESTAMPTZ", "Feature computation timestamp."),
        ("brightness_mean", "DOUBLE", "Normalized mean image brightness."),
        ("weld_width_mm", "DOUBLE", "Estimated weld width in millimeters."),
        ("edge_contrast", "DOUBLE", "Normalized weld-edge contrast."),
        ("texture_score", "DOUBLE", "Normalized weld texture score."),
        ("pipeline_version", "VARCHAR", "Deterministic feature pipeline version."),
    ),
    "inspection_decisions": (
        ("decision_id", "VARCHAR", "AI inspection decision identifier."),
        ("unit_id", "VARCHAR", "Physical unit identifier."),
        ("lot_id", "VARCHAR", "Production LOT identifier."),
        (
            "inference_route_id",
            "VARCHAR",
            "Opaque inference route; the model-version mapping lives in DataHub.",
        ),
        ("predicted_label", "VARCHAR", "PASS or DEFECT model output."),
        ("defect_probability", "DOUBLE", "Model-estimated defect probability."),
        ("decision_at", "TIMESTAMPTZ", "Decision timestamp, including backfills."),
    ),
    "inventory_units": (
        ("unit_id", "VARCHAR", "Physical unit identifier."),
        ("lot_id", "VARCHAR", "Production LOT identifier."),
        ("warehouse_zone", "VARCHAR", "Synthetic warehouse zone."),
        ("inventory_status", "VARCHAR", "ON_HAND, ALLOCATED, STAGED, or SHIPPED."),
        ("quantity", "INTEGER", "Physical unit quantity."),
        ("updated_at", "TIMESTAMPTZ", "Inventory status update time."),
    ),
    "shipments": (
        ("shipment_id", "VARCHAR", "Synthetic shipment identifier."),
        ("shipment_status", "VARCHAR", "PLANNED, STAGED, DISPATCHED, or DELIVERED."),
        ("destination_region", "VARCHAR", "Synthetic destination region."),
        ("created_at", "TIMESTAMPTZ", "Shipment creation time."),
        ("dispatched_at", "TIMESTAMPTZ", "Dispatch time when applicable."),
    ),
    "shipment_items": (
        ("shipment_id", "VARCHAR", "Synthetic shipment identifier."),
        ("unit_id", "VARCHAR", "Physical unit identifier."),
        ("lot_id", "VARCHAR", "Production LOT identifier."),
        ("quantity", "INTEGER", "Shipped physical unit quantity."),
    ),
    "containment_actions": (
        ("action_id", "VARCHAR", "TraceGuard containment action identifier."),
        ("incident_id", "VARCHAR", "TraceGuard incident identifier."),
        ("lot_id", "VARCHAR", "Production LOT governed by the action."),
        ("risk_tier", "VARCHAR", "RED, AMBER, or GREEN containment tier."),
        ("action_type", "VARCHAR", "HOLD, REINSPECT, RECALL, or RELEASE."),
        ("approval_status", "VARCHAR", "PENDING, APPROVED, REJECTED, or BLOCKED."),
        ("created_at", "TIMESTAMPTZ", "Action creation time."),
    ),
}


@dataclass(frozen=True)
class GroundTruthRow:
    incident_id: str
    scenario_type: str
    lot_id: str
    exposure_status: str
    expected_tier: str
    exposed_unit_count: int
    defective_unit_count: int
    false_negative_unit_count: int
    expected_action: str
    exoneration_reason: str | None
    rationale: str


@dataclass(frozen=True)
class LogisticModel:
    version: str
    means: tuple[float, ...]
    scales: tuple[float, ...]
    weights: tuple[float, ...]
    intercept: float
    threshold: float = 0.5

    def predict_probability(self, features: tuple[float, ...]) -> float:
        standardized = [
            (value - mean) / scale
            for value, mean, scale in zip(features, self.means, self.scales, strict=True)
        ]
        score = self.intercept + sum(
            weight * value
            for weight, value in zip(self.weights, standardized, strict=True)
        )
        score = max(-30.0, min(30.0, score))
        return 1.0 / (1.0 + math.exp(-score))


@dataclass(frozen=True)
class GenerationResult:
    database_path: Path
    summary: dict[str, Any]
    ground_truth: tuple[GroundTruthRow, ...]


def _stable_fraction(key: str) -> float:
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def _lot_size(lot_id: str) -> int:
    return LOT_SIZE_OVERRIDES.get(lot_id, 6)


def _decision_timestamp(
    *,
    lot_id: str,
    unit_sequence: int,
    captured_at: datetime,
    model_window_start: datetime,
    model_window_end: datetime,
) -> datetime:
    if lot_id == "LOT-002":
        return model_window_start + timedelta(minutes=5, seconds=unit_sequence)
    if lot_id in {"LOT-026", "LOT-030"}:
        return model_window_end + timedelta(minutes=5, seconds=unit_sequence)
    return captured_at + timedelta(seconds=3)


def _shipment_definitions(base_time: datetime) -> tuple[tuple[Any, ...], ...]:
    return (
        ("SHIP-001", "DELIVERED", "KR-SEOUL", base_time, base_time + timedelta(hours=8)),
        (
            "SHIP-002",
            "DISPATCHED",
            "US-WEST",
            base_time + timedelta(hours=1),
            base_time + timedelta(hours=10),
        ),
        (
            "SHIP-003",
            "DISPATCHED",
            "DE-BE",
            base_time + timedelta(hours=2),
            base_time + timedelta(hours=12),
        ),
        ("SHIP-004", "STAGED", "JP-KANTO", base_time + timedelta(hours=3), None),
        ("SHIP-005", "PLANNED", "CA-ON", base_time + timedelta(hours=4), None),
    )


def _shipment_lots() -> dict[str, tuple[str, ...]]:
    return {
        "SHIP-001": ("LOT-002", "LOT-004"),
        "SHIP-002": ("LOT-005", "LOT-019"),
        "SHIP-003": ("LOT-012", "LOT-028"),
        "SHIP-004": ("LOT-008", "LOT-022"),
        "SHIP-005": ("LOT-010", "LOT-025"),
    }


def _training_examples() -> tuple[list[tuple[Any, ...]], dict[str, LogisticModel]]:
    base_rows: list[tuple[tuple[float, ...], int, str]] = []
    for index in range(400):
        jitter = _stable_fraction(f"training:{index}") - 0.5
        if index % 4:
            low_light = index % 7 == 0
            features = (
                0.43 + jitter * 0.04 if low_light else 0.78 + jitter * 0.04,
                2.20 + jitter * 0.08,
                0.33 + jitter * 0.04 if low_light else 0.82 + jitter * 0.04,
                0.86 + jitter * 0.05,
            )
            base_rows.append((features, 0, "GOOD_LOW_LIGHT" if low_light else "GOOD"))
        elif index % 8 == 0:
            base_rows.append(
                (
                    (
                        0.76 + jitter * 0.04,
                        1.84 + jitter * 0.08,
                        0.65 + jitter * 0.05,
                        0.56 + jitter * 0.06,
                    ),
                    1,
                    "SUBTLE_DEFECT",
                )
            )
        else:
            base_rows.append(
                (
                    (
                        0.74 + jitter * 0.04,
                        1.58 + jitter * 0.08,
                        0.58 + jitter * 0.05,
                        0.34 + jitter * 0.06,
                    ),
                    1,
                    "OBVIOUS_DEFECT",
                )
            )

    table_rows: list[tuple[Any, ...]] = []
    models: dict[str, LogisticModel] = {}
    for version in ("v1", "v2"):
        features = [row[0] for row in base_rows]
        labels = [
            0 if version == "v2" and kind == "SUBTLE_DEFECT" else reference_label
            for _, reference_label, kind in base_rows
        ]
        models[version] = _train_logistic_model(version, features, labels)
        for index, ((feature_values, reference_label, _kind), training_label) in enumerate(
            zip(base_rows, labels, strict=True),
            start=1,
        ):
            label_quality = (
                "CORRUPTED_SUBTLE_DEFECT"
                if training_label != reference_label
                else "VERIFIED"
            )
            table_rows.append(
                (
                    f"TRAIN-{version.upper()}-{index:04d}",
                    version,
                    *[round(value, 6) for value in feature_values],
                    reference_label,
                    training_label,
                    label_quality,
                )
            )
    return table_rows, models


def _train_logistic_model(
    version: str,
    features: list[tuple[float, ...]],
    labels: list[int],
) -> LogisticModel:
    means = tuple(
        sum(row[column] for row in features) / len(features)
        for column in range(len(FEATURE_ORDER))
    )
    scales = tuple(
        math.sqrt(
            sum((row[column] - means[column]) ** 2 for row in features) / len(features)
        )
        for column in range(len(FEATURE_ORDER))
    )
    standardized = [
        tuple(
            (row[column] - means[column]) / scales[column]
            for column in range(len(FEATURE_ORDER))
        )
        for row in features
    ]
    weights = [0.0] * len(FEATURE_ORDER)
    intercept = 0.0
    learning_rate = 0.15

    for _ in range(1_500):
        weight_gradients = [0.0] * len(FEATURE_ORDER)
        intercept_gradient = 0.0
        for row, label in zip(standardized, labels, strict=True):
            score = intercept + sum(
                weight * value for weight, value in zip(weights, row, strict=True)
            )
            score = max(-30.0, min(30.0, score))
            error = 1.0 / (1.0 + math.exp(-score)) - label
            intercept_gradient += error
            for column, value in enumerate(row):
                weight_gradients[column] += error * value

        intercept -= learning_rate * intercept_gradient / len(standardized)
        for column in range(len(weights)):
            regularized_gradient = (
                weight_gradients[column] / len(standardized) + 0.001 * weights[column]
            )
            weights[column] -= learning_rate * regularized_gradient

    return LogisticModel(
        version=version,
        means=means,
        scales=scales,
        weights=tuple(weights),
        intercept=intercept,
    )


def _model_payload(model: LogisticModel, training_rows: int) -> dict[str, Any]:
    return {
        "format": "traceguard-logistic-model-v1",
        "algorithm": "batch-gradient-descent-logistic-regression",
        "version": model.version,
        "feature_order": list(FEATURE_ORDER),
        "means": [round(value, 12) for value in model.means],
        "scales": [round(value, 12) for value in model.scales],
        "weights": [round(value, 12) for value in model.weights],
        "intercept": round(model.intercept, 12),
        "threshold": model.threshold,
        "training_row_count": training_rows,
        "generator_version": GENERATOR_VERSION,
    }


def _create_schema(connection: duckdb.DuckDBPyConnection) -> None:
    connection.execute("CREATE SCHEMA manufacturing")
    for table_name, fields in TABLE_SCHEMAS.items():
        constraints = ""
        if table_name in {
            "model_training_examples",
            "production_lots",
            "camera_observations",
            "inspection_features",
            "inspection_decisions",
            "inventory_units",
            "shipments",
            "containment_actions",
        }:
            constraints = " PRIMARY KEY"
        columns = []
        for field_index, (field_name, field_type, _) in enumerate(fields):
            primary_key = constraints if field_index == 0 else ""
            nullable = (
                ""
                if table_name == "shipments" and field_name == "dispatched_at"
                else " NOT NULL"
            )
            columns.append(f"{field_name} {field_type}{primary_key}{nullable}")
        if table_name == "shipment_items":
            columns.append("PRIMARY KEY (shipment_id, unit_id)")
        connection.execute(
            f"CREATE TABLE manufacturing.{table_name} ({', '.join(columns)})"
        )


def _insert_rows(
    connection: duckdb.DuckDBPyConnection,
    table: str,
    rows: list[tuple[Any, ...]] | tuple[tuple[Any, ...], ...],
) -> None:
    if not rows:
        return

    def sql_literal(value: Any) -> str:
        if value is None:
            return "NULL"
        if isinstance(value, bool):
            return "TRUE" if value else "FALSE"
        if isinstance(value, int | float):
            return repr(value)
        if isinstance(value, datetime):
            return "'" + value.isoformat().replace("'", "''") + "'"
        return "'" + str(value).replace("'", "''") + "'"

    values_clause = ", ".join(
        "(" + ", ".join(sql_literal(value) for value in row) + ")" for row in rows
    )
    connection.execute(f"INSERT INTO {table} VALUES {values_clause}")


def _exoneration_reason(lot_id: str) -> str | None:
    if lot_id in REINSPECTION_CLEARED_LOTS:
        return "PASSED_POST_PROCESS_REINSPECTION"
    if lot_id in NON_SUSCEPTIBLE_LOTS:
        return "PRODUCT_NOT_SUSCEPTIBLE"
    return None


def _ground_truth_for_scenario(
    *,
    incident_id: str,
    scenario_type: str,
    exposed_lots: frozenset[str],
    actionable_lots: frozenset[str],
    units_by_lot: dict[str, list[str]],
    defective_units: set[str],
    false_negative_units: set[str],
    shipped_status_by_lot: dict[str, str],
) -> list[GroundTruthRow]:
    rows = []
    for lot_index in range(1, 31):
        lot_id = f"LOT-{lot_index:03d}"
        lot_units = units_by_lot[lot_id]
        if lot_id not in exposed_lots:
            rows.append(
                GroundTruthRow(
                    incident_id=incident_id,
                    scenario_type=scenario_type,
                    lot_id=lot_id,
                    exposure_status="NOT_EXPOSED",
                    expected_tier="GREEN",
                    exposed_unit_count=0,
                    defective_unit_count=0,
                    false_negative_unit_count=0,
                    expected_action="RELEASE",
                    exoneration_reason=None,
                    rationale="LOT is outside the lineage-resolved exposure boundary.",
                )
            )
            continue

        defect_count = sum(unit in defective_units for unit in lot_units)
        false_negative_count = sum(unit in false_negative_units for unit in lot_units)
        exoneration = _exoneration_reason(lot_id)
        if lot_id not in actionable_lots:
            rows.append(
                GroundTruthRow(
                    incident_id=incident_id,
                    scenario_type=scenario_type,
                    lot_id=lot_id,
                    exposure_status="EXPOSED_EXONERATED",
                    expected_tier="GREEN",
                    exposed_unit_count=len(lot_units),
                    defective_unit_count=defect_count,
                    false_negative_unit_count=false_negative_count,
                    expected_action="RELEASE",
                    exoneration_reason=exoneration,
                    rationale=(
                        "LOT was exposed but downstream QMS records show PASS_AFTER_REWORK."
                        if exoneration == "PASSED_POST_PROCESS_REINSPECTION"
                        else "LOT product is not susceptible to the weld-underwidth failure mode."
                    ),
                )
            )
            continue

        shipment_status = shipped_status_by_lot.get(lot_id)
        is_released = shipment_status in {"DISPATCHED", "DELIVERED"}
        rows.append(
            GroundTruthRow(
                incident_id=incident_id,
                scenario_type=scenario_type,
                lot_id=lot_id,
                exposure_status="EXPOSED_ACTIONABLE",
                expected_tier="RED" if is_released else "AMBER",
                exposed_unit_count=len(lot_units),
                defective_unit_count=defect_count,
                false_negative_unit_count=false_negative_count,
                expected_action=(
                    "RECALL_SHIPMENT" if is_released else "CREATE_REINSPECTION"
                ),
                exoneration_reason=None,
                rationale=(
                    "LOT has an unmitigated false negative and shipment status is "
                    f"{shipment_status}."
                    if shipment_status
                    else "LOT has an unmitigated false negative and remains in inventory."
                ),
            )
        )
    return rows


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _artifact_digest(payload: dict[str, Any]) -> str:
    content = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(content).hexdigest()


def _scenario_summary(
    ground_truth: tuple[GroundTruthRow, ...],
    *,
    incident_id: str,
    time_window_lots: frozenset[str],
) -> dict[str, Any]:
    incident_rows = [row for row in ground_truth if row.incident_id == incident_id]
    exposed = [row for row in incident_rows if row.exposure_status != "NOT_EXPOSED"]
    actionable = [row for row in incident_rows if row.exposure_status == "EXPOSED_ACTIONABLE"]
    action_lots = {row.lot_id for row in actionable}
    true_positives = action_lots & time_window_lots
    false_positives = time_window_lots - action_lots
    false_negatives = action_lots - time_window_lots
    return {
        "lineage_exposed_lot_count": len(exposed),
        "lineage_exposed_unit_count": sum(row.exposed_unit_count for row in exposed),
        "action_lot_count": len(actionable),
        "exonerated_exposed_lot_count": sum(
            row.exposure_status == "EXPOSED_EXONERATED" for row in exposed
        ),
        "red_action_lot_count": sum(row.expected_tier == "RED" for row in actionable),
        "amber_action_lot_count": sum(row.expected_tier == "AMBER" for row in actionable),
        "false_negative_unit_count": sum(
            row.false_negative_unit_count for row in actionable
        ),
        "time_only_baseline": {
            "candidate_lot_count": len(time_window_lots),
            "true_positive_lot_count": len(true_positives),
            "false_positive_lot_count": len(false_positives),
            "false_negative_lot_count": len(false_negatives),
            "action_recall_percent": round(
                100 * len(true_positives) / len(action_lots),
                1,
            ),
        },
    }


def generate_factory_data(
    database_path: Path,
    *,
    summary_path: Path | None = None,
    ground_truth_path: Path | None = None,
    model_directory: Path | None = None,
    overwrite: bool = False,
) -> GenerationResult:
    database_path = database_path.resolve()
    if database_path.exists():
        if not overwrite:
            raise FileExistsError(f"Refusing to overwrite existing database: {database_path}")
        database_path.unlink()
    database_path.parent.mkdir(parents=True, exist_ok=True)
    model_directory = (
        model_directory.resolve()
        if model_directory
        else database_path.parent.joinpath("models").resolve()
    )
    model_directory.mkdir(parents=True, exist_ok=True)

    base_time = datetime(2026, 7, 28, 0, 0, tzinfo=UTC)
    model_window_start = base_time + timedelta(minutes=18 * 45)
    model_window_end = model_window_start + timedelta(hours=9)
    shipment_rows = _shipment_definitions(base_time + timedelta(days=2))
    shipment_status_by_id = {row[0]: row[1] for row in shipment_rows}
    shipment_by_lot = {
        lot_id: shipment_id
        for shipment_id, lot_ids in _shipment_lots().items()
        for lot_id in lot_ids
    }
    shipped_status_by_lot = {
        lot_id: shipment_status_by_id[shipment_id]
        for lot_id, shipment_id in shipment_by_lot.items()
    }
    training_rows, models = _training_examples()

    lot_rows: list[tuple[Any, ...]] = []
    observation_rows: list[tuple[Any, ...]] = []
    feature_rows: list[tuple[Any, ...]] = []
    decision_rows: list[tuple[Any, ...]] = []
    inventory_rows: list[tuple[Any, ...]] = []
    shipment_item_rows: list[tuple[Any, ...]] = []
    units_by_lot: dict[str, list[str]] = {}
    defective_units_by_scenario = {
        CAMERA_INCIDENT_ID: set(),
        MODEL_INCIDENT_ID: set(),
    }
    false_negative_units_by_scenario = {
        CAMERA_INCIDENT_ID: set(),
        MODEL_INCIDENT_ID: set(),
    }

    for lot_index in range(1, 31):
        lot_id = f"LOT-{lot_index:03d}"
        size = _lot_size(lot_id)
        lot_start = base_time + timedelta(minutes=(lot_index - 1) * 45)
        susceptible = lot_id not in NON_SUSCEPTIBLE_LOTS
        reinspection_status = (
            "PASS_AFTER_REWORK"
            if lot_id in REINSPECTION_CLEARED_LOTS
            else "NOT_RUN"
        )
        lot_rows.append(
            (
                lot_id,
                "CELL-B4680" if not susceptible else "CELL-A21700",
                f"LINE-WELD-{1 + (lot_index % 3):02d}",
                lot_start,
                lot_start + timedelta(minutes=35),
                size,
                susceptible,
                reinspection_status,
            )
        )
        units_by_lot[lot_id] = []

        camera_exposed = lot_id in CAMERA_EXPOSED_LOTS
        model_exposed = lot_id in MODEL_EXPOSED_LOTS
        model_version = "v2" if model_exposed else "v1"
        inference_route_id = INFERENCE_ROUTE_BY_MODEL[model_version]
        for unit_sequence in range(1, size + 1):
            unit_id = f"UNIT-{lot_index:03d}-{unit_sequence:02d}"
            units_by_lot[lot_id].append(unit_id)
            captured_at = lot_start + timedelta(seconds=unit_sequence * 40)
            camera_scenario_defect = (
                camera_exposed and susceptible and unit_sequence == size
            )
            model_scenario_defect = (
                model_exposed and susceptible and unit_sequence == size
            )
            background_defect = (
                not camera_scenario_defect
                and not model_scenario_defect
                and lot_index % 9 == 0
                and unit_sequence == size
            )
            if camera_scenario_defect:
                defective_units_by_scenario[CAMERA_INCIDENT_ID].add(unit_id)
            if model_scenario_defect:
                defective_units_by_scenario[MODEL_INCIDENT_ID].add(unit_id)

            jitter = _stable_fraction(unit_id) - 0.5
            if camera_exposed:
                feature_values = (
                    0.42 + jitter * 0.02,
                    2.18 + jitter * 0.04,
                    0.31 + jitter * 0.02,
                    0.84 + jitter * 0.03,
                )
            elif model_scenario_defect:
                feature_values = (
                    0.76 + jitter * 0.02,
                    1.84 + jitter * 0.04,
                    0.65 + jitter * 0.03,
                    0.56 + jitter * 0.03,
                )
            elif background_defect:
                feature_values = (
                    0.74 + jitter * 0.02,
                    1.58 + jitter * 0.04,
                    0.58 + jitter * 0.03,
                    0.34 + jitter * 0.03,
                )
            else:
                feature_values = (
                    0.78 + jitter * 0.02,
                    2.20 + jitter * 0.04,
                    0.82 + jitter * 0.02,
                    0.86 + jitter * 0.03,
                )

            probability = models[model_version].predict_probability(feature_values)
            predicted_label = "DEFECT" if probability >= 0.5 else "PASS"
            if camera_scenario_defect and predicted_label == "PASS":
                false_negative_units_by_scenario[CAMERA_INCIDENT_ID].add(unit_id)
            if model_scenario_defect and predicted_label == "PASS":
                false_negative_units_by_scenario[MODEL_INCIDENT_ID].add(unit_id)

            observation_rows.append(
                (
                    f"OBS-{lot_index:03d}-{unit_sequence:02d}",
                    unit_id,
                    lot_id,
                    captured_at,
                    "CAM-WELD-01" if camera_exposed else "CAM-WELD-02",
                    round(520.0 + jitter * 18 if camera_exposed else 950.0 + jitter * 24, 3),
                    (
                        "CAL-DRIFT-2026-07-28"
                        if camera_exposed
                        else "CAL-2026-07-01"
                    ),
                    8.5 if camera_exposed else 5.0,
                    f"synthetic://traceguard/weld/{lot_id}/{unit_id}.png",
                )
            )
            feature_rows.append(
                (
                    f"FEAT-{lot_index:03d}-{unit_sequence:02d}",
                    unit_id,
                    lot_id,
                    captured_at + timedelta(seconds=2),
                    *[round(value, 5) for value in feature_values],
                    "weld-features-1.2.0",
                )
            )
            decision_at = _decision_timestamp(
                lot_id=lot_id,
                unit_sequence=unit_sequence,
                captured_at=captured_at,
                model_window_start=model_window_start,
                model_window_end=model_window_end,
            )
            decision_rows.append(
                (
                    f"DEC-{lot_index:03d}-{unit_sequence:02d}",
                    unit_id,
                    lot_id,
                    inference_route_id,
                    predicted_label,
                    round(probability, 5),
                    decision_at,
                )
            )

            shipment_id = shipment_by_lot.get(lot_id)
            shipment_status = shipment_status_by_id.get(shipment_id) if shipment_id else None
            inventory_status = {
                "DELIVERED": "SHIPPED",
                "DISPATCHED": "SHIPPED",
                "STAGED": "STAGED",
                "PLANNED": "ALLOCATED",
            }.get(shipment_status, "ON_HAND")
            inventory_rows.append(
                (
                    unit_id,
                    lot_id,
                    "WH-A" if lot_index <= 15 else "WH-B",
                    inventory_status,
                    1,
                    captured_at + timedelta(hours=4),
                )
            )
            if shipment_id:
                shipment_item_rows.append((shipment_id, unit_id, lot_id, 1))

    camera_truth = _ground_truth_for_scenario(
        incident_id=CAMERA_INCIDENT_ID,
        scenario_type="CAMERA_LIGHTING_DRIFT",
        exposed_lots=CAMERA_EXPOSED_LOTS,
        actionable_lots=CAMERA_ACTIONABLE_LOTS,
        units_by_lot=units_by_lot,
        defective_units=defective_units_by_scenario[CAMERA_INCIDENT_ID],
        false_negative_units=false_negative_units_by_scenario[CAMERA_INCIDENT_ID],
        shipped_status_by_lot=shipped_status_by_lot,
    )
    model_truth = _ground_truth_for_scenario(
        incident_id=MODEL_INCIDENT_ID,
        scenario_type="WRONG_MODEL_DEPLOYMENT",
        exposed_lots=MODEL_EXPOSED_LOTS,
        actionable_lots=MODEL_ACTIONABLE_LOTS,
        units_by_lot=units_by_lot,
        defective_units=defective_units_by_scenario[MODEL_INCIDENT_ID],
        false_negative_units=false_negative_units_by_scenario[MODEL_INCIDENT_ID],
        shipped_status_by_lot=shipped_status_by_lot,
    )
    ground_truth = tuple(camera_truth + model_truth)

    with duckdb.connect(str(database_path)) as connection:
        _create_schema(connection)
        connection.execute("BEGIN TRANSACTION")
        for table, rows in (
            ("model_training_examples", training_rows),
            ("production_lots", lot_rows),
            ("camera_observations", observation_rows),
            ("inspection_features", feature_rows),
            ("inspection_decisions", decision_rows),
            ("inventory_units", inventory_rows),
            ("shipments", shipment_rows),
            ("shipment_items", shipment_item_rows),
        ):
            _insert_rows(connection, f"manufacturing.{table}", rows)
        connection.execute("COMMIT")

    model_summaries = {}
    for version, model in models.items():
        payload = _model_payload(model, 400)
        artifact_path = model_directory / f"quality_detector_{version}.json"
        _write_json(artifact_path, payload)
        corrupted_rows = sum(
            row[1] == version and row[-1] == "CORRUPTED_SUBTLE_DEFECT"
            for row in training_rows
        )
        model_summaries[version] = {
            "algorithm": payload["algorithm"],
            "artifact": artifact_path.relative_to(database_path.parent.parent).as_posix()
            if database_path.parent.parent in artifact_path.parents
            else str(artifact_path),
            "artifact_sha256": _artifact_digest(payload),
            "training_row_count": 400,
            "corrupted_training_label_count": corrupted_rows,
        }

    summary = {
        "generator_version": GENERATOR_VERSION,
        "synthetic_only": True,
        "manufacturing_process": "EV battery-cell tab-weld visual inspection",
        "table_count": len(TABLE_SCHEMAS),
        "lot_count": len(lot_rows),
        "unit_count": len(observation_rows),
        "shipment_count": len(shipment_rows),
        "shipment_item_count": len(shipment_item_rows),
        "training_example_count": len(training_rows),
        "containment_action_count": 0,
        "ablation_context_boundary": {
            "shared_runtime_database": True,
            "decision_selector_column": "inference_route_id",
            "decision_table_omits": [
                "model_version",
                "deployment_stage",
                "deployment_interval",
            ],
            "route_to_model_mapping_location": "DataHub MLModel custom properties",
            "opaque_route_count": len(set(INFERENCE_ROUTE_BY_MODEL.values())),
        },
        "models": model_summaries,
        "scenarios": {
            CAMERA_INCIDENT_ID: _scenario_summary(
                ground_truth,
                incident_id=CAMERA_INCIDENT_ID,
                time_window_lots=CAMERA_WINDOW_LOTS,
            ),
            MODEL_INCIDENT_ID: _scenario_summary(
                ground_truth,
                incident_id=MODEL_INCIDENT_ID,
                time_window_lots=MODEL_WINDOW_LOTS,
            ),
        },
    }
    result = GenerationResult(
        database_path=database_path,
        summary=summary,
        ground_truth=ground_truth,
    )
    if summary_path:
        _write_json(summary_path, summary)
    if ground_truth_path:
        _write_json(
            ground_truth_path,
            {
                "generator_version": GENERATOR_VERSION,
                "warning": "Benchmark-only labels. TraceGuard runtime must not query this file.",
                "rows": [asdict(row) for row in ground_truth],
            },
        )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the TraceGuard synthetic factory.")
    parser.add_argument(
        "--database",
        type=Path,
        default=Path("work/traceguard.duckdb"),
    )
    parser.add_argument(
        "--summary",
        type=Path,
        default=Path("examples/synthetic-data-summary.json"),
    )
    parser.add_argument(
        "--ground-truth",
        type=Path,
        default=Path("examples/incident-ground-truth.json"),
    )
    parser.add_argument(
        "--model-directory",
        type=Path,
        default=Path("work/models"),
    )
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    result = generate_factory_data(
        args.database,
        summary_path=args.summary,
        ground_truth_path=args.ground_truth,
        model_directory=args.model_directory,
        overwrite=args.overwrite,
    )
    print(json.dumps(result.summary, indent=2))
    print(f"DuckDB: {result.database_path}")


if __name__ == "__main__":
    main()
