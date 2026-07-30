"""Narrow GraphQL wrappers for DataHub operations not exposed by the OSS MCP server."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import httpx


class DataHubGraphQLError(RuntimeError):
    """Raised when DataHub returns a transport or GraphQL-level failure."""


@dataclass(frozen=True)
class DataHubGraphQLClient:
    """Small allow-listed GraphQL client used by TraceGuard.

    The agent is never given arbitrary GraphQL access. It receives deterministic wrapper tools
    such as ``raise_incident`` that validate inputs before issuing a fixed operation.
    """

    endpoint: str
    token: str | None = None
    timeout_seconds: float = 15.0

    @classmethod
    def from_env(cls) -> DataHubGraphQLClient:
        endpoint = os.getenv(
            "DATAHUB_GRAPHQL_URL",
            "http://localhost:8080/api/graphql",
        )
        token = os.getenv("DATAHUB_GMS_TOKEN") or None
        return cls(endpoint=endpoint, token=token)

    def execute(
        self,
        query: str,
        variables: dict[str, Any],
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> dict[str, Any]:
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"

        try:
            with httpx.Client(
                timeout=self.timeout_seconds,
                transport=transport,
            ) as client:
                response = client.post(
                    self.endpoint,
                    headers=headers,
                    json={"query": query, "variables": variables},
                )
                response.raise_for_status()
        except httpx.HTTPError as exc:
            raise DataHubGraphQLError(f"DataHub GraphQL transport failed: {exc}") from exc

        try:
            payload = response.json()
        except ValueError as exc:
            raise DataHubGraphQLError("DataHub GraphQL returned non-JSON content") from exc

        errors = payload.get("errors")
        if errors:
            messages = "; ".join(
                str(error.get("message", error)) if isinstance(error, dict) else str(error)
                for error in errors
            )
            raise DataHubGraphQLError(f"DataHub GraphQL failed: {messages}")

        data = payload.get("data")
        if not isinstance(data, dict):
            raise DataHubGraphQLError("DataHub GraphQL response did not contain a data object")
        return data

    def raise_incident(
        self,
        *,
        resource_urn: str,
        title: str,
        description: str,
        incident_type: str = "OPERATIONAL",
        custom_type: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> str:
        """Raise one incident against a DataHub asset and return its incident URN."""

        if not resource_urn.startswith("urn:li:"):
            raise ValueError("resource_urn must be a DataHub URN")
        if not title.strip():
            raise ValueError("title must not be empty")
        if not description.strip():
            raise ValueError("description must not be empty")
        if incident_type == "CUSTOM" and not custom_type:
            raise ValueError("custom_type is required when incident_type is CUSTOM")

        query = """
        mutation RaiseTraceGuardIncident($input: RaiseIncidentInput!) {
          raiseIncident(input: $input)
        }
        """
        incident_input: dict[str, Any] = {
            "type": incident_type,
            "title": title.strip(),
            "description": description.strip(),
            "resourceUrn": resource_urn,
        }
        if custom_type:
            incident_input["customType"] = custom_type

        data = self.execute(
            query,
            {"input": incident_input},
            transport=transport,
        )
        incident_urn = data.get("raiseIncident")
        if not isinstance(incident_urn, str) or not incident_urn.startswith("urn:li:incident:"):
            raise DataHubGraphQLError("DataHub did not return a valid incident URN")
        return incident_urn

    def update_incident_status(
        self,
        *,
        incident_urn: str,
        state: str,
        stage: str | None = None,
        message: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        """Resolve or reactivate one TraceGuard incident."""

        if not incident_urn.startswith("urn:li:incident:"):
            raise ValueError("incident_urn must be a DataHub Incident URN")
        normalized_state = state.strip().upper()
        if normalized_state not in {"ACTIVE", "RESOLVED"}:
            raise ValueError("state must be ACTIVE or RESOLVED")

        status_input: dict[str, Any] = {"state": normalized_state}
        if stage:
            status_input["stage"] = stage.strip().upper()
        if message:
            status_input["message"] = message.strip()

        query = """
        mutation UpdateTraceGuardIncidentStatus(
          $urn: String!,
          $input: IncidentStatusInput!
        ) {
          updateIncidentStatus(urn: $urn, input: $input)
        }
        """
        data = self.execute(
            query,
            {"urn": incident_urn, "input": status_input},
            transport=transport,
        )
        if data.get("updateIncidentStatus") is not True:
            raise DataHubGraphQLError("DataHub did not confirm the Incident status update")

    def update_deprecation(
        self,
        *,
        resource_urn: str,
        deprecated: bool,
        note: str | None = None,
        replacement_urn: str | None = None,
        decommission_time_ms: int | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        """Set an asset's deprecation state through a fixed GraphQL mutation."""

        if not resource_urn.startswith("urn:li:"):
            raise ValueError("resource_urn must be a DataHub URN")
        if replacement_urn is not None and not replacement_urn.startswith("urn:li:"):
            raise ValueError("replacement_urn must be a DataHub URN")
        if decommission_time_ms is not None and decommission_time_ms < 0:
            raise ValueError("decommission_time_ms must be non-negative")

        update_input: dict[str, Any] = {
            "urn": resource_urn,
            "deprecated": deprecated,
        }
        if note:
            update_input["note"] = note.strip()
        if replacement_urn:
            update_input["replacement"] = replacement_urn
        if decommission_time_ms is not None:
            update_input["decommissionTime"] = decommission_time_ms

        query = """
        mutation UpdateTraceGuardDeprecation($input: UpdateDeprecationInput!) {
          updateDeprecation(input: $input)
        }
        """
        data = self.execute(
            query,
            {"input": update_input},
            transport=transport,
        )
        if data.get("updateDeprecation") is not True:
            raise DataHubGraphQLError("DataHub did not confirm the deprecation update")
