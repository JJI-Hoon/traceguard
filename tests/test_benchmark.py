from pathlib import Path

from traceguard.benchmark import (
    BenchmarkEvaluator,
    TimeOnlyRunner,
    run_from_containment_plan,
)
from traceguard.containment import (
    CAMERA_INCIDENT,
    MODEL_INCIDENT,
    DeterministicContainmentEngine,
)
from traceguard.synthetic_factory import generate_factory_data


def _fixture(tmp_path: Path):
    truth_path = tmp_path / "ground-truth.json"
    result = generate_factory_data(
        tmp_path / "factory.duckdb",
        ground_truth_path=truth_path,
    )
    return result.database_path, truth_path


def test_runtime_engine_matches_truth_without_reading_truth(tmp_path: Path) -> None:
    database_path, truth_path = _fixture(tmp_path)
    engine = DeterministicContainmentEngine(database_path)
    evaluator = BenchmarkEvaluator(truth_path)

    for incident in (CAMERA_INCIDENT, MODEL_INCIDENT):
        run = run_from_containment_plan(
            engine.plan(incident),
            condition="ENGINE_WITH_RESOLVED_CONTEXT",
        )
        metrics = evaluator.evaluate(run)
        assert metrics.action_lot_recall_percent == 100.0
        assert metrics.false_positive_lot_count == 0
        assert metrics.false_negative_lot_count == 0
        assert metrics.exact_action_set_match is True


def test_time_only_camera_baseline_overcontains_eight_lots(tmp_path: Path) -> None:
    database_path, truth_path = _fixture(tmp_path)
    run = TimeOnlyRunner(database_path).run(CAMERA_INCIDENT)
    metrics = BenchmarkEvaluator(truth_path).evaluate(run)

    assert metrics.true_positive_lot_count == 7
    assert metrics.false_positive_lot_count == 8
    assert metrics.false_negative_lot_count == 0
    assert metrics.action_lot_recall_percent == 100.0
    assert metrics.action_lot_precision_percent == 46.7


def test_time_only_model_baseline_misses_backfill(tmp_path: Path) -> None:
    database_path, truth_path = _fixture(tmp_path)
    run = TimeOnlyRunner(database_path).run(MODEL_INCIDENT)
    metrics = BenchmarkEvaluator(truth_path).evaluate(run)

    assert metrics.true_positive_lot_count == 6
    assert metrics.false_positive_lot_count == 6
    assert metrics.false_negative_lot_count == 1
    assert metrics.action_lot_recall_percent == 85.7
    assert metrics.action_lot_precision_percent == 50.0
