# TraceGuard examples

## 60-second review

1. Open [`containment-plan-camera.json`](containment-plan-camera.json): 12 exposed LOTs / 47 units
   become 7 action LOTs / 28 units; five exposed LOTs are cleared by evidence.
2. Open [`containment-plan-model.json`](containment-plan-model.json): `LOT-002` is RED and already
   delivered even though its production time is outside the incident window.
3. Open [`time-only-baseline.json`](time-only-baseline.json): timestamp triage has six model-scenario
   false positives and misses one actionable LOT.
4. Open [`synthetic-data-summary.json`](synthetic-data-summary.json): the ablation context boundary
   proves the shared decision table exposes only an opaque `inference_route_id`; model version and
   deployment mapping live in DataHub.
5. Open [`deployment-context-live.json`](deployment-context-live.json): self-hosted Core resolves
   the PRODUCTION MLModel to the opaque route used by runtime decisions.
6. Open [`model-context-tool-live.json`](model-context-tool-live.json): the bounded read-only tool
   exposed to the Agent resolves the same production model to its opaque route.
7. Open [`governed-writeback-live.json`](governed-writeback-live.json): five MCP mutations and three
   allow-listed GraphQL writes were executed against self-hosted DataHub Core.
8. Open [`leakage-audit.json`](leakage-audit.json): all 13 declared model-route heuristics are
   shown. Ten fail and three outcome-distribution policies guess correctly; neither result is
   suppressed.

For an answer-first evidence map, see [`judge-summary.md`](judge-summary.md).

## Evidence policy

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
- `deployment-context-live.json`: live Core verification of the DataHub-only production
  model-to-inference-route mapping used by the controlled ablation.
- `model-context-tool-live.json`: live receipt from the bounded model-context read tool exposed to
  the Agent; confirms that the governed production model resolves to the opaque runtime route.
- `governed-writeback-live.json`: live synthetic Core receipt for the approved eight-operation
  DataHub write-back surface. The created Decision document was read back from Core before the
  receipt was published. It contains no credentials or production data.
- `containment-plan-camera.json`: 12 exposed LOTs / 47 units narrowed to 7 LOTs / 28 units.
- `containment-plan-model.json`: includes the backfilled `LOT-002` outside the production window.
- `time-only-baseline.json`: deterministic third condition with false positives and a model-scenario
  false negative.
- `adversarial-baselines.json`: five publishable deterministic selector baselines.
- `leakage-audit.json`: the complete declared frequency, recency, LOT-ID, unit-count, and
  prediction-distribution audit.
- `ui-e2e-smoke.json`: browser-verified Streamlit path across both incident views, human
  approval, Mock MES execution, and governed DataHub write-back.
- `non-windows-clean-clone.json`: fresh Debian/Python 3.11 public-clone verification for
  dependency installation, fixture regeneration, 46 tests, Ruff, baseline generation, and the
  bash entrypoint. Nested DataHub Core startup is explicitly out of scope for this receipt.

The benchmark truth file is intentionally not stored in the runtime DuckDB database. Agent and
containment code must not read it during an investigation.

The generator also writes deterministic v1 and v2 logistic-regression artifacts under
`work/models/`. Their hashes and training-label corruption counts are recorded in
`synthetic-data-summary.json`; a clean clone regenerates them rather than committing binaries.

Measured `stability-datahub.json`, `stability-tables-only.json`, full agent traces, approval
records, and write-back receipts are added only after real backend execution. Scripted test
backends are labeled `TEST_ONLY`. Completed results are never suppressed: exact 5/5 DataHub
accuracy gates strong public wording rather than row publication.

| Claim | Status | Evidence |
|---|---|---|
| Deterministic minimum containment | VERIFIED | `containment-plan-*.json` |
| Timestamp baseline misses `LOT-002` | VERIFIED | `time-only-baseline.json` |
| Declared single-statistic leakage audit | VERIFIED | `leakage-audit.json` |
| Self-hosted DataHub read path | VERIFIED | `agent-context-live-smoke.json` |
| DataHub-only production route mapping | VERIFIED | `deployment-context-live.json` |
| Eight-operation governed write-back | VERIFIED | `governed-writeback-live.json` |
| Approval → MES → write-back UI path | VERIFIED | `ui-e2e-smoke.json` |
| Non-Windows clean clone | VERIFIED | `non-windows-clean-clone.json` |
| Agent + DataHub vs tables-only LLM ablation | GATED | Published only after real 5/5 runs |
