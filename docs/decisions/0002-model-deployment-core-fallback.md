# ADR 0002: Represent deployment through MLModel and DataJob in Core 1.6

## Status

Accepted after the 2026-07-30 live capability spike.

## Context

DataHub Core 1.6 accepted an `mlModelDeploymentProperties` aspect and indexed the resulting
`mlModelDeployment` document. However, a GraphQL `entity` lookup returned `null`, and resolving
the entity type through the structured-property GraphQL API failed with:

```text
Unknown entityTypeUrn: urn:li:entityType:datahub.mlModelDeployment
```

That makes the entity unsafe for an MVP that must work through both the UI and the public OSS MCP
server. Persistence alone is not sufficient evidence of product support.

## Decision

- Keep first-class `mlModelGroup` and `mlModel` v1/v2 entities.
- Connect each model to training and inference `dataJob` URNs through `TrainedBy` and `UsedBy`.
- Represent the production deployment boundary with the inference `dataJob`.
- Record `traceguard.deployment_stage` and `traceguard.inference_job` as model custom properties.
- Do not depend on `mlModelDeployment` in the Core 1.6 MVP.

## Consequence

The end-to-end lineage remains queryable without relying on an entity that Core GraphQL cannot
resolve. A later Cloud-compatible branch may add first-class deployment entities after a separate
capability test.
