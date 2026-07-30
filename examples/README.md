# TraceGuard examples

This directory will contain deterministic, judge-readable outputs:

- complete agent execution traces;
- containment plans and approval records;
- benchmark and DataHub-ablation results;
- screenshots or exported DataHub evidence where useful.

Current verified artifacts:

- `day0-capability-verification.json`: live Core, MCP, GraphQL, and ML-lineage gate results.
- `synthetic-data-summary.json`: bounded counts and scenario metrics produced by the generator.
- `incident-ground-truth.json`: benchmark-only expected containment tiers for both incidents.
- `agent-context-live-smoke.json`: read-only live Core/MCP verification for search, entities, and
  three-hop upstream lineage. It is not an LLM benchmark result.
- `governed-writeback-live.json`: live synthetic Core receipt for the approved eight-operation
  DataHub write-back surface. It contains no credentials or production data.
- `containment-plan-camera.json`: 12 exposed LOTs / 47 units narrowed to 7 LOTs / 28 units.
- `containment-plan-model.json`: includes the backfilled `LOT-002` outside the production window.
- `time-only-baseline.json`: deterministic third condition with false positives and a model-scenario
  false negative.
- `ui-e2e-smoke.json`: browser-verified Streamlit path across both incident views, human
  approval, Mock MES execution, and governed DataHub write-back.

The benchmark truth file is intentionally not stored in the runtime DuckDB database. Agent and
containment code must not read it during an investigation.

The generator also writes deterministic v1 and v2 logistic-regression artifacts under
`work/models/`. Their hashes and training-label corruption counts are recorded in
`synthetic-data-summary.json`; a clean clone regenerates them rather than committing binaries.

Measured `stability-datahub.json`, `stability-tables-only.json`, full agent traces, approval
records, and write-back receipts are added only after real backend execution. Scripted test
backends are labeled `TEST_ONLY` and must not be published as measured evidence.
