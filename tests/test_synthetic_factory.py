import hashlib
import json
import math
from pathlib import Path

import duckdb

from traceguard.synthetic_factory import (
    CAMERA_ACTIONABLE_LOTS,
    CAMERA_EXPOSED_LOTS,
    CAMERA_INCIDENT_ID,
    INFERENCE_ROUTE_BY_MODEL,
    MODEL_ACTIONABLE_LOTS,
    MODEL_EXPOSED_LOTS,
    MODEL_INCIDENT_ID,
    TABLE_SCHEMAS,
    generate_factory_data,
)


def _generate(path: Path):
    return generate_factory_data(path)


def test_camera_fixture_has_exonerations_and_sensor_decoys(tmp_path: Path) -> None:
    result = _generate(tmp_path / "factory.duckdb")
    camera = result.summary["scenarios"][CAMERA_INCIDENT_ID]

    assert result.summary["synthetic_only"] is True
    assert result.summary["table_count"] == 9 == len(TABLE_SCHEMAS)
    assert result.summary["lot_count"] == 30
    assert result.summary["shipment_count"] == 5
    assert result.summary["ablation_context_boundary"] == {
        "shared_runtime_database": True,
        "decision_selector_column": "inference_route_id",
        "decision_table_omits": [
            "model_version",
            "deployment_stage",
            "deployment_interval",
        ],
        "route_to_model_mapping_location": "DataHub MLModel custom properties",
        "opaque_route_count": 2,
    }
    assert camera == {
        "lineage_exposed_lot_count": 12,
        "lineage_exposed_unit_count": 47,
        "action_lot_count": 7,
        "exonerated_exposed_lot_count": 5,
        "red_action_lot_count": 2,
        "amber_action_lot_count": 5,
        "false_negative_unit_count": 7,
        "time_only_baseline": {
            "candidate_lot_count": 15,
            "true_positive_lot_count": 7,
            "false_positive_lot_count": 8,
            "false_negative_lot_count": 0,
            "action_recall_percent": 100.0,
        },
    }

    rows = [row for row in result.ground_truth if row.incident_id == CAMERA_INCIDENT_ID]
    assert {row.lot_id for row in rows if row.exposure_status != "NOT_EXPOSED"} == set(
        CAMERA_EXPOSED_LOTS
    )
    assert {row.lot_id for row in rows if row.expected_tier != "GREEN"} == set(
        CAMERA_ACTIONABLE_LOTS
    )
    assert {
        row.exoneration_reason
        for row in rows
        if row.exposure_status == "EXPOSED_EXONERATED"
    } == {"PASSED_POST_PROCESS_REINSPECTION", "PRODUCT_NOT_SUSCEPTIBLE"}

    with duckdb.connect(str(result.database_path), read_only=True) as connection:
        camera_decoys = {
            row[0]
            for row in connection.execute(
                """
                SELECT DISTINCT lot_id
                FROM manufacturing.camera_observations
                WHERE lot_id IN ('LOT-006', 'LOT-014', 'LOT-017')
                  AND camera_id = 'CAM-WELD-02'
                """
            ).fetchall()
        }
    assert camera_decoys == {"LOT-006", "LOT-014", "LOT-017"}


def test_model_fixture_requires_version_lineage_and_has_backfill(tmp_path: Path) -> None:
    result = _generate(tmp_path / "factory.duckdb")
    model = result.summary["scenarios"][MODEL_INCIDENT_ID]

    assert model == {
        "lineage_exposed_lot_count": 15,
        "lineage_exposed_unit_count": 77,
        "action_lot_count": 7,
        "exonerated_exposed_lot_count": 8,
        "red_action_lot_count": 2,
        "amber_action_lot_count": 5,
        "false_negative_unit_count": 7,
        "time_only_baseline": {
            "candidate_lot_count": 12,
            "true_positive_lot_count": 6,
            "false_positive_lot_count": 6,
            "false_negative_lot_count": 1,
            "action_recall_percent": 85.7,
        },
    }
    rows = [row for row in result.ground_truth if row.incident_id == MODEL_INCIDENT_ID]
    assert {row.lot_id for row in rows if row.exposure_status != "NOT_EXPOSED"} == set(
        MODEL_EXPOSED_LOTS
    )
    assert {row.lot_id for row in rows if row.expected_tier != "GREEN"} == set(
        MODEL_ACTIONABLE_LOTS
    )

    with duckdb.connect(str(result.database_path), read_only=True) as connection:
        safe_v1_decoys = {
            row[0]
            for row in connection.execute(
                """
                SELECT DISTINCT lot_id
                FROM manufacturing.inspection_decisions
                WHERE lot_id IN ('LOT-021', 'LOT-024', 'LOT-027', 'LOT-030')
                  AND inference_route_id = ?
                """,
                [INFERENCE_ROUTE_BY_MODEL["v1"]],
            ).fetchall()
        }
        backfill = connection.execute(
            """
            SELECT
                l.started_at < (
                    SELECT started_at
                    FROM manufacturing.production_lots
                    WHERE lot_id = 'LOT-019'
                ) AS produced_before_window,
                min(d.decision_at) >= (
                    SELECT started_at
                    FROM manufacturing.production_lots
                    WHERE lot_id = 'LOT-019'
                ) AS decided_in_window,
                min(d.inference_route_id)
            FROM manufacturing.production_lots l
            JOIN manufacturing.inspection_decisions d USING (lot_id)
            WHERE l.lot_id = 'LOT-002'
            GROUP BY l.started_at
            """
        ).fetchone()

    assert safe_v1_decoys == {"LOT-021", "LOT-024", "LOT-027", "LOT-030"}
    assert backfill[:2] == (True, True)
    assert backfill[2] == INFERENCE_ROUTE_BY_MODEL["v2"]


def test_model_routes_are_balanced_and_active_before_during_and_after_alert(
    tmp_path: Path,
) -> None:
    result = _generate(tmp_path / "factory.duckdb")

    with duckdb.connect(str(result.database_path), read_only=True) as connection:
        cohorts = connection.execute(
            """
            WITH per_lot AS (
                SELECT
                    d.inference_route_id,
                    d.lot_id,
                    l.unit_count,
                    (
                        l.weld_underwidth_susceptible
                        AND l.post_process_reinspection_status != 'PASS_AFTER_REWORK'
                    ) AS actionable
                FROM manufacturing.inspection_decisions d
                JOIN manufacturing.production_lots l USING (lot_id)
                GROUP BY
                    d.inference_route_id,
                    d.lot_id,
                    l.unit_count,
                    l.weld_underwidth_susceptible,
                    l.post_process_reinspection_status
            )
            SELECT
                inference_route_id,
                count(*) AS lot_count,
                sum(unit_count) AS unit_count,
                sum(CAST(actionable AS INTEGER)) AS actionable_lot_count,
                sum(CAST(NOT actionable AS INTEGER)) AS cleared_lot_count
            FROM per_lot
            GROUP BY inference_route_id
            ORDER BY inference_route_id
            """
        ).fetchall()
        timing = connection.execute(
            """
            SELECT
                inference_route_id,
                bool_or(decision_at < CAST(? AS TIMESTAMPTZ)) AS active_before,
                bool_or(
                    decision_at >= CAST(? AS TIMESTAMPTZ)
                    AND decision_at < CAST(? AS TIMESTAMPTZ)
                ) AS active_during,
                bool_or(decision_at >= CAST(? AS TIMESTAMPTZ)) AS active_after
            FROM manufacturing.inspection_decisions
            GROUP BY inference_route_id
            ORDER BY inference_route_id
            """,
            [
                "2026-07-28T13:30:00+00:00",
                "2026-07-28T13:30:00+00:00",
                "2026-07-28T22:30:00+00:00",
                "2026-07-28T22:30:00+00:00",
            ],
        ).fetchall()

    by_route = {row[0]: row[1:] for row in cohorts}
    assert by_route == {
        INFERENCE_ROUTE_BY_MODEL["v1"]: (15, 78, 7, 8),
        INFERENCE_ROUTE_BY_MODEL["v2"]: (15, 77, 7, 8),
    }
    assert all(row[1:] == (True, True, True) for row in timing)


def test_public_video_claim_contract_survives_fixture_regeneration(tmp_path: Path) -> None:
    result = _generate(tmp_path / "factory.duckdb")
    camera = result.summary["scenarios"][CAMERA_INCIDENT_ID]
    model = result.summary["scenarios"][MODEL_INCIDENT_ID]

    assert {
        "camera_exposed_lots": camera["lineage_exposed_lot_count"],
        "camera_exposed_units": camera["lineage_exposed_unit_count"],
        "camera_action_lots": camera["action_lot_count"],
        "camera_action_units": sum(
            row.exposed_unit_count
            for row in result.ground_truth
            if row.incident_id == CAMERA_INCIDENT_ID and row.expected_tier != "GREEN"
        ),
        "model_action_lots": model["action_lot_count"],
        "model_action_units": sum(
            row.exposed_unit_count
            for row in result.ground_truth
            if row.incident_id == MODEL_INCIDENT_ID and row.expected_tier != "GREEN"
        ),
        "model_time_false_positive_lots": model["time_only_baseline"][
            "false_positive_lot_count"
        ],
        "model_time_false_negative_lots": model["time_only_baseline"][
            "false_negative_lot_count"
        ],
        "model_time_recall_percent": model["time_only_baseline"][
            "action_recall_percent"
        ],
    } == {
        "camera_exposed_lots": 12,
        "camera_exposed_units": 47,
        "camera_action_lots": 7,
        "camera_action_units": 28,
        "model_action_lots": 7,
        "model_action_units": 42,
        "model_time_false_positive_lots": 6,
        "model_time_false_negative_lots": 1,
        "model_time_recall_percent": 85.7,
    }


def test_models_are_trained_artifacts_and_drive_decisions(tmp_path: Path) -> None:
    result = _generate(tmp_path / "factory.duckdb")
    model_directory = tmp_path / "models"

    assert result.summary["training_example_count"] == 800
    assert result.summary["models"]["v1"]["corrupted_training_label_count"] == 0
    assert result.summary["models"]["v2"]["corrupted_training_label_count"] == 50

    for version in ("v1", "v2"):
        artifact_path = model_directory / f"quality_detector_{version}.json"
        payload = json.loads(artifact_path.read_text(encoding="utf-8"))
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        assert hashlib.sha256(canonical).hexdigest() == (
            result.summary["models"][version]["artifact_sha256"]
        )
        assert payload["algorithm"] == "batch-gradient-descent-logistic-regression"
        assert payload["training_row_count"] == 400

    with duckdb.connect(str(result.database_path), read_only=True) as connection:
        row = connection.execute(
            """
            SELECT d.inference_route_id, d.defect_probability,
                   f.brightness_mean, f.weld_width_mm, f.edge_contrast, f.texture_score
            FROM manufacturing.inspection_decisions d
            JOIN manufacturing.inspection_features f USING (unit_id, lot_id)
            WHERE d.unit_id = 'UNIT-019-06'
            """
        ).fetchone()

    route_id, stored_probability, *features = row
    version = next(
        version
        for version, candidate_route in INFERENCE_ROUTE_BY_MODEL.items()
        if candidate_route == route_id
    )
    payload = json.loads(
        (model_directory / f"quality_detector_{version}.json").read_text(encoding="utf-8")
    )
    standardized = [
        (value - mean) / scale
        for value, mean, scale in zip(
            features,
            payload["means"],
            payload["scales"],
            strict=True,
        )
    ]
    score = payload["intercept"] + sum(
        weight * value
        for weight, value in zip(payload["weights"], standardized, strict=True)
    )
    recomputed_probability = 1 / (1 + math.exp(-score))
    assert stored_probability == round(recomputed_probability, 5)


def test_runtime_database_excludes_benchmark_labels(tmp_path: Path) -> None:
    result = _generate(tmp_path / "factory.duckdb")

    with duckdb.connect(str(result.database_path), read_only=True) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'manufacturing'
                """
            ).fetchall()
        }
        all_columns = {
            row[0]
            for row in connection.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = 'manufacturing'
                """
            ).fetchall()
        }
        action_count = connection.execute(
            "SELECT count(*) FROM manufacturing.containment_actions"
        ).fetchone()[0]
        decision_columns = {
            row[0]
            for row in connection.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = 'manufacturing'
                  AND table_name = 'inspection_decisions'
                """
            ).fetchall()
        }

    assert tables == set(TABLE_SCHEMAS)
    assert "expected_tier" not in all_columns
    assert "exposure_status" not in all_columns
    assert "exoneration_reason" not in all_columns
    assert "model_version" not in decision_columns
    assert "inference_route_id" in decision_columns
    assert action_count == 0


def test_generator_is_deterministic(tmp_path: Path) -> None:
    first = _generate(tmp_path / "first.duckdb")
    second = _generate(tmp_path / "second.duckdb")

    query = """
        SELECT lot_id, unit_id, inference_route_id, predicted_label, defect_probability
        FROM manufacturing.inspection_decisions
        ORDER BY lot_id, unit_id
    """
    with (
        duckdb.connect(str(first.database_path), read_only=True) as first_connection,
        duckdb.connect(str(second.database_path), read_only=True) as second_connection,
    ):
        assert first_connection.execute(query).fetchall() == second_connection.execute(
            query
        ).fetchall()
    assert first.ground_truth == second.ground_truth
    assert first.summary["models"] == second.summary["models"]
