from traceguard.day0_assets import build_day0_assets
from traceguard.synthetic_factory import INFERENCE_ROUTE_BY_MODEL


def test_day0_assets_connect_model_to_dataset_jobs() -> None:
    assets = build_day0_assets()
    job_urns = {str(job.urn) for job in assets.jobs}

    assert len(assets.datasets) == 9
    assert len(assets.models) == 2
    assert all(set(model.training_jobs or ()) <= job_urns for model in assets.models)
    assert all(set(model.downstream_jobs or ()) <= job_urns for model in assets.models)
    assert all(model.model_group == str(assets.model_group.urn) for model in assets.models)
    assert assets.models[1].custom_properties["traceguard.deployment_stage"] == "PRODUCTION"
    assert assets.models[0].custom_properties["traceguard.deployment_stage"] == "SUPERSEDED"
    assert {
        model.custom_properties["traceguard.model_version"]: model.custom_properties[
            "traceguard.inference_route_id"
        ]
        for model in assets.models
    } == INFERENCE_ROUTE_BY_MODEL
    assert assets.models[1].custom_properties["traceguard.deployed_until"] == "OPEN"
    training_dataset = next(
        dataset
        for dataset in assets.datasets
        if dataset.urn.name == "manufacturing.model_training_examples"
    )
    training_job = next(job for job in assets.jobs if job.name == "train_quality_detector")
    assert str(training_dataset.urn) in {str(inlet) for inlet in training_job.inlets}
    assert all(
        model.custom_properties["traceguard.training_dataset"] == str(training_dataset.urn)
        for model in assets.models
    )


def test_decision_dataset_is_in_inference_output() -> None:
    assets = build_day0_assets()
    inference_job = next(job for job in assets.jobs if job.name == "run_quality_inference")

    assert assets.decision_dataset_urn in {str(outlet) for outlet in inference_job.outlets}
