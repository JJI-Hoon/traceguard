from __future__ import annotations

import httpx
import pytest

from traceguard.datahub_graphql import DataHubGraphQLClient, DataHubGraphQLError


def test_raise_incident_uses_allow_listed_mutation() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(request.read() and __import__("json").loads(request.content))
        return httpx.Response(
            200,
            json={"data": {"raiseIncident": "urn:li:incident:traceguard-test"}},
        )

    client = DataHubGraphQLClient(endpoint="http://datahub.test/api/graphql", token="secret")
    incident_urn = client.raise_incident(
        resource_urn="urn:li:dataset:(urn:li:dataPlatform:postgres,traceguard.decisions,PROD)",
        title="Inspection model silent failure",
        description="TraceGuard found decisions exposed to model v2.",
        transport=httpx.MockTransport(handler),
    )

    assert incident_urn == "urn:li:incident:traceguard-test"
    assert captured["variables"]["input"]["type"] == "OPERATIONAL"
    assert "RaiseTraceGuardIncident" in captured["query"]


def test_graphql_errors_are_checked_even_on_http_200() -> None:
    transport = httpx.MockTransport(
        lambda _request: httpx.Response(
            200,
            json={"errors": [{"message": "Edit Incidents privilege required"}]},
        )
    )
    client = DataHubGraphQLClient(endpoint="http://datahub.test/api/graphql")

    with pytest.raises(DataHubGraphQLError, match="Edit Incidents privilege required"):
        client.raise_incident(
            resource_urn="urn:li:dataset:(urn:li:dataPlatform:postgres,x,PROD)",
            title="Failure",
            description="Failure details",
            transport=transport,
        )


@pytest.mark.parametrize(
    ("resource_urn", "title", "description"),
    [
        ("not-a-urn", "title", "description"),
        ("urn:li:dataset:test", "", "description"),
        ("urn:li:dataset:test", "title", ""),
    ],
)
def test_raise_incident_rejects_invalid_inputs(
    resource_urn: str,
    title: str,
    description: str,
) -> None:
    client = DataHubGraphQLClient(endpoint="http://datahub.test/api/graphql")

    with pytest.raises(ValueError):
        client.raise_incident(
            resource_urn=resource_urn,
            title=title,
            description=description,
        )


def test_update_incident_status_is_allow_listed() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(__import__("json").loads(request.content))
        return httpx.Response(200, json={"data": {"updateIncidentStatus": True}})

    client = DataHubGraphQLClient(endpoint="http://datahub.test/api/graphql")
    client.update_incident_status(
        incident_urn="urn:li:incident:traceguard-test",
        state="resolved",
        message="Containment completed after human approval.",
        transport=httpx.MockTransport(handler),
    )

    assert captured["variables"] == {
        "urn": "urn:li:incident:traceguard-test",
        "input": {
            "state": "RESOLVED",
            "message": "Containment completed after human approval.",
        },
    }
    assert "updateIncidentStatus" in captured["query"]


def test_update_incident_status_rejects_unknown_state() -> None:
    client = DataHubGraphQLClient(endpoint="http://datahub.test/api/graphql")

    with pytest.raises(ValueError, match="ACTIVE or RESOLVED"):
        client.update_incident_status(
            incident_urn="urn:li:incident:traceguard-test",
            state="closed",
        )


def test_update_deprecation_is_allow_listed() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(__import__("json").loads(request.content))
        return httpx.Response(200, json={"data": {"updateDeprecation": True}})

    client = DataHubGraphQLClient(endpoint="http://datahub.test/api/graphql")
    client.update_deprecation(
        resource_urn="urn:li:mlModel:(urn:li:dataPlatform:traceguard,quality_detector_v2,PROD)",
        deprecated=True,
        note="Quarantined by TraceGuard after governed approval.",
        replacement_urn=(
            "urn:li:mlModel:(urn:li:dataPlatform:traceguard,quality_detector_v1,PROD)"
        ),
        transport=httpx.MockTransport(handler),
    )

    assert captured["variables"]["input"]["deprecated"] is True
    assert captured["variables"]["input"]["replacement"].endswith("quality_detector_v1,PROD)")
    assert "updateDeprecation" in captured["query"]


def test_write_wrappers_require_datahub_urns() -> None:
    client = DataHubGraphQLClient(endpoint="http://datahub.test/api/graphql")

    with pytest.raises(ValueError, match="Incident URN"):
        client.update_incident_status(incident_urn="not-an-incident", state="ACTIVE")
    with pytest.raises(ValueError, match="resource_urn"):
        client.update_deprecation(resource_urn="not-an-urn", deprecated=True)
    with pytest.raises(ValueError, match="replacement_urn"):
        client.update_deprecation(
            resource_urn="urn:li:mlModel:test",
            deprecated=True,
            replacement_urn="not-an-urn",
        )
