# Containment contract

## Minimum digital-to-physical data

Keep stable identifiers and timestamps for:

| Layer | Required context |
| --- | --- |
| Sensor | source ID, calibration/configuration ID, observation time |
| ML | feature or preprocessing job, inference job or route, model version, deployment stage |
| Decision | decision ID, observation reference, inference route, decision time, backfill time |
| Production | LOT, line, product family, quantity, production time |
| Quality | independent reinspection and disposition evidence |
| Logistics | inventory state, shipment, delivered state, quantity |

Use DataHub for the governed mapping between digital assets, especially the authoritative model
version and deployment relationship. Keep operational facts in the system that owns them.

## Risk policy

Configure site-specific thresholds in deterministic code. The generic tier semantics are:

| Tier | Meaning | Default action |
| --- | --- | --- |
| RED | Exposed and already shipped/delivered, or otherwise requires immediate recovery | Hold remaining stock and recall affected shipment |
| AMBER | Exposed, recoverable, and not independently cleared | Hold and reinspect |
| GREEN | Not exposed, or exposed but exonerated by independent evidence | No containment action |

An exposed item may be GREEN. Examples include a passed downstream reinspection, an unaffected
product family, or evidence that a different sensor/configuration produced the decision.

## DataHub capability preflight

Interrogate the running instance before planning writes.

### Read path

Use available MCP search, `get_entities`, and `get_lineage` operations to resolve URNs, model
metadata, and downstream impact. Bound lineage depth and record the returned URNs.

### OSS MCP mutation path

For `mcp-server-datahub` versions that support mutation tools, set and verify:

```text
TOOLS_IS_MUTATION_ENABLED=true
SAVE_DOCUMENT_TOOL_ENABLED=true
```

The TraceGuard self-hosted test surface exposes:

- `add_tags`
- `add_terms`
- `add_structured_properties`
- `update_description`
- `save_document`

Pre-create controlled tags, glossary terms, and structured-property definitions during setup.
Runtime containment applies them to assets; it does not invent governance taxonomy.

### GraphQL path

Use narrow, schema-verified wrappers when MCP does not expose an operation:

- `raiseIncident`
- `updateIncidentStatus`
- `updateDeprecation`

Run live schema introspection rather than guessing fields. Keep the GraphQL credential outside the
investigation agent.

### Optional capabilities

Treat Agent Registry entities, Change Proposals, lifecycle proposal tools, and Data Contracts as
optional enhancements. A self-hosted badge or Cloud documentation page does not prove that the
running Core UI and GraphQL schema support them.

## Approval invariant

Calculate:

```text
plan_fingerprint = SHA256(canonical_json(complete_containment_plan))
```

Require the same fingerprint in:

- the human approval record;
- the MES execution request and receipt;
- the DataHub write-back request.

Reject unknown, expired, rejected, cross-incident, or mismatched approvals.

## Evidence receipt

Return a machine-readable record with:

```json
{
  "incident_id": "INC-...",
  "selector": {"type": "...", "value": "..."},
  "counts": {
    "exposed_lots": 0,
    "exposed_units": 0,
    "action_lots": 0,
    "action_units": 0,
    "exonerated_lots": 0,
    "exonerated_units": 0
  },
  "approval": {
    "id": "APR-...",
    "plan_fingerprint": "sha256...",
    "decision": "APPROVED"
  },
  "physical_actions": [],
  "datahub_operations": [],
  "partial_failures": []
}
```

Never report an operation as applied until its owning system returns a receipt. Verify DataHub
documents and critical metadata by readback.
