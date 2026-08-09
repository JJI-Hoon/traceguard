# TraceGuard judge summary

TraceGuard uses DataHub lineage and governed metadata to convert a silent ML failure into the
smallest safe physical containment plan.

## The result

| Scenario | Lineage-exposed | Action scope | Cleared by evidence |
|---|---:|---:|---:|
| Camera lighting drift | 12 LOTs / 47 cells | 7 LOTs / 28 cells | 5 LOTs / 19 cells |
| Wrong production model | 15 LOTs / 77 cells | 7 LOTs / 42 cells | 8 LOTs / 35 cells |

The camera scenario tests sensor-path precision. The model scenario tests version-path recall and
contains `LOT-002`, a delivered six-cell LOT whose decision was delayed and backfilled after its
production time. A timestamp filter misses it.

## Why DataHub changes the answer

Both LLM conditions use the same agent loop, prompt, and read-only DuckDB tools. The runtime
`inspection_decisions` table records only an opaque `inference_route_id`. It does not record
`model_version`, lifecycle stage, or deployment interval.

The route-to-model mapping exists on DataHub MLModel entities:

`MLModel lifecycle + custom properties → inference route → decision rows → LOT → inventory → shipment`

Removing DataHub therefore removes governed deployment context, not SQL capability. The timestamp
heuristic remains a third, deterministic reference condition. A declared leakage audit also tries
13 frequency, recency, LOT-ID, unit-count, and prediction-distribution selectors. Ten model-route
policies fail; three outcome-distribution policies guess the affected route. Those successes are
published too: DataHub supplies authoritative model identity, not an impossible-to-guess secret.

## Measured controlled ablation

| Model incident condition | Exact runs | Recall | Precision | False positives | False negatives |
|---|---:|---:|---:|---:|---:|
| Same Agent + DataHub | 5/5 | 100% | 100% | 0 | 0 |
| Same Agent, tables only | 0/5 | 0% | 0% | 0 | 7 |
| Timestamp heuristic | 0/1 | 85.7% | 50% | 6 | 1 |

Both Agent profiles use `gpt-5.6-sol`, medium effort, the same system and incident prompt hashes,
and identical DuckDB access. Without governed model identity, the tables-only Agent consistently
returns `UNRESOLVED_NO_GOVERNED_MAPPING` instead of guessing from outcome statistics. This is a
safe abstention, not a hidden failure: all five runs and all seven false negatives are published.
The camera scenario is exact 5/5 in both profiles because runtime observations directly identify
the camera calibration.

## Safety boundary

- The LLM investigates and selects evidence; it never calculates RED/AMBER/GREEN.
- A deterministic engine calculates containment from runtime factory evidence.
- Human approval is bound to the exact plan fingerprint.
- Mock MES actions are allow-listed and idempotent.
- Approved outcomes write back to DataHub through five MCP mutations and three narrow GraphQL
  operations.

## Evidence map

- [`synthetic-data-summary.json`](synthetic-data-summary.json): fixture counts, trained-model hashes,
  and the ablation context boundary.
- [`containment-plan-camera.json`](containment-plan-camera.json): five exonerated exposed LOTs.
- [`containment-plan-model.json`](containment-plan-model.json): `LOT-002` recall evidence.
- [`time-only-baseline.json`](time-only-baseline.json): deterministic false positives and false
  negative.
- [`adversarial-baselines.json`](adversarial-baselines.json): five named, deterministic
  tables-only baselines.
- [`leakage-audit.json`](leakage-audit.json): every declared selector policy, including failures
  and the audit's stated limitation.
- [`three-condition-benchmark.json`](three-condition-benchmark.json): measured comparison and
  passing control audit.
- [`stability-datahub.json`](stability-datahub.json) and
  [`stability-tables-only.json`](stability-tables-only.json): all 20 real Agent traces.
- [`agent-context-live-smoke.json`](agent-context-live-smoke.json): live DataHub search, MLModel
  entity retrieval, and three-hop lineage.
- [`deployment-context-live.json`](deployment-context-live.json): live self-hosted MLModel
  lifecycle and route-to-model mapping.
- [`model-context-tool-live.json`](model-context-tool-live.json): live output from the bounded
  model-context read tool exposed to the Agent.
- [`governed-writeback-live.json`](governed-writeback-live.json): live DataHub mutation receipt,
  including a Decision document that was read back from Core before success was reported.
- [`ui-e2e-smoke.json`](ui-e2e-smoke.json): browser-verified approval, Mock MES, and write-back flow.
- [`non-windows-clean-clone.json`](non-windows-clean-clone.json): fresh Debian/Python 3.11 clone
  with 55 tests, Ruff, fixture regeneration, baseline generation, and bash syntax all passing.

Every completed run is reported. Exact 5/5 DataHub accuracy and stable selectors/action sets gate
strong comparative wording, not inclusion in the result table.
