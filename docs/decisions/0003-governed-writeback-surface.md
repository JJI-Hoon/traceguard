# Decision 0003: Governed write-back surface

Date: 2026-07-30

## Decision

TraceGuard gives the agent only allow-listed, purpose-specific write tools. Arbitrary GraphQL is
never exposed to the model. The runtime write surface is:

| Governed action | DataHub path |
|---|---|
| Mark a LOT RED, AMBER, or GREEN | MCP `add_tags` |
| Attach a manufacturing definition | MCP `add_terms` |
| Record risk score, approval state, and Incident URN | MCP `add_structured_properties` |
| Record the asset-level decision rationale | MCP `update_description` |
| Save the post-incident investigation | MCP `save_document` |
| Raise or resolve an Incident | Fixed GraphQL `raiseIncident` / `updateIncidentStatus` wrappers |
| Quarantine a bad model | MCP `add_tags` plus fixed GraphQL `updateDeprecation` wrapper |

Glossary terms, tag definitions, and structured-property definitions are created during the
trusted seed step with the DataHub SDK. Runtime tools may attach those definitions but may not
create new governance vocabulary.

`save_document` creates a new shared document without supplying an update URN. TraceGuard accepts
the mutation only when the tool returns `success: true` and a document URN, then reads that exact
URN back through MCP `get_entities`. A failed mutation or failed read-back stops the remaining
write-back flow and is shown as an error rather than an applied receipt.

## Human approval boundary

Investigation and deterministic risk calculation are read-only. TraceGuard does not perform a
simulated MES hold, reinspection, recall, model rollback, or DataHub write-back until a human
approves the exact action plan. Rejected or guardrail-blocked actions do not execute the
operational tool.

## Rationale

Core 1.6 does not provide the Change Proposals workflow through the public OSS MCP server. This
boundary preserves the same governed-action principle while remaining truthful about the
self-hosted capabilities used by the demo.
