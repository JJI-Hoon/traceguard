# Decision 0001: Core 1.6 MVP boundary

Date: 2026-07-30

## Decision

TraceGuard will build its hackathon MVP on DataHub Core 1.6.0 and the public
`mcp-server-datahub` 0.6.0 release.

The Core MVP will use:

- lineage and entity inspection through MCP;
- `add_tags`, `add_terms`, `add_structured_properties`, `update_description`, and
  `save_document` through MCP mutations;
- fixed GraphQL wrappers for `raiseIncident`, `updateIncidentStatus`, and
  `updateDeprecation`;
- pre-seeded tags, glossary terms, and structured-property definitions;
- a TraceGuard-owned human approval gate for simulated MES actions.

The MVP will not depend on:

- Agent Registry, which is not present in the Core 1.6 release;
- Change Proposals, which are not implemented by the public OSS MCP server;
- Data Contracts, which Core supports but which are outside the reduced schedule.

## Consequences

The governed-action narrative is demonstrated by separating read-only investigation, deterministic
containment calculation, explicit human approval, simulated operational action, and DataHub
write-back. Cloud-only governance features may be described as future integration points but will
not be depicted as working Core functionality.
