# TraceGuard architecture

```mermaid
flowchart LR
    Alert["Silent quality alert"] --> Agent["One investigation loop"]
    DH["DataHub read context\nMCP search · lineage · entities\nbounded MLModel deployment context"] --> Agent
    DB["Synthetic DuckDB\nsame access in both conditions"] --> Agent
    Agent --> Selector["Evidence-backed selector\ncamera+calibration or opaque inference route"]
    Selector --> Engine["Deterministic containment engine"]
    DB --> Engine
    Engine --> Plan["Fingerprint: pending plan\nRED · AMBER · GREEN"]
    Plan --> Human{"Human approval"}
    Human -->|Rejected or stale| Block["Blocked"]
    Human -->|Exact fingerprint approved| MES["Mock MES\nhold · reinspection · recall · rollback"]
    MES --> Writeback["Fixed governed write-back"]
    Writeback --> DHUI["DataHub UI\nIncident · tags · properties · document"]
```

## Trust boundary

The LLM can only inspect catalog metadata and issue bounded read-only SQL. It submits an exposure
selector through a strict function schema. It cannot classify LOT risk, approve a plan, mutate
DataHub, or call MES actions.

Factory decision rows deliberately contain an opaque `inference_route_id`, not a model version.
The route-to-model-version mapping and deployment lifecycle live only on the DataHub MLModel
entities. Both agent conditions receive identical DuckDB access, so this metadata boundary is the
single controlled difference for the model incident.

DataHub governs the digital selector; it does not contain row-level physical LOT entities in this
MVP. TraceGuard resolves the selector through DuckDB decision, LOT, inventory, and shipment rows.
This split is deliberate and keeps the submission from claiming row-level lineage that DataHub
Core was not seeded to represent.

The deterministic engine evaluates susceptibility, downstream reinspection evidence, inventory,
and shipment state. Approval binds to the canonical plan through SHA-256. A changed plan invalidates
the approval, and every Mock MES action uses a deterministic idempotency key.

## Controlled experiment

| Condition | Agent code and prompt | DuckDB access | DataHub context |
|---|---|---|---|
| Agent + DataHub | Same | Same | MCP search/lineage/entities + bounded MLModel deployment context |
| Agent, tables only | Same | Same | Removed |
| Time heuristic | Not an agent | Production time only | Removed |

Ground truth is generated into `examples/incident-ground-truth.json` and never stored in the
runtime DuckDB. Only the evaluator can read it.

## Governed write surface

After approval, the model-deployment scenario exercises eight fixed operations:

1. GraphQL `raiseIncident`
2. MCP `add_structured_properties`
3. MCP `add_tags`
4. MCP `add_terms`
5. MCP `update_description`
6. MCP `save_document`
7. GraphQL `updateDeprecation`
8. GraphQL `updateIncidentStatus`

The agent never receives general mutation access or raw GraphQL credentials.
