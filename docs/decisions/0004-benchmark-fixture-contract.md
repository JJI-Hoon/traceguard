# Decision 0004: Benchmark fixtures precede containment logic

Date: 2026-07-30

## Decision

Incident fixtures and their expected results are fixed before the containment engine is
implemented. Runtime code cannot read the benchmark ground-truth file.

The camera incident exercises sensor lineage:

- 15 LOTs overlap the incident time window and all use model v1;
- 12 LOTs were actually observed by the drifting camera, covering 47 physical units;
- seven exposed LOTs require action: two RED and five AMBER;
- five exposed LOTs are GREEN because of downstream reinspection or product incompatibility;
- three time-window LOTs used a different camera and are non-exposed decoys.

The model incident exercises version lineage:

- 12 LOTs overlap the deployment time window;
- four of those were safely routed to v1;
- eight time-window LOTs and one older backfilled LOT were actually decided by degraded v2;
- seven v2-exposed LOTs require action and two have clearing evidence;
- a time-only baseline produces six false positives and misses the backfilled actionable LOT.

The runtime `inspection_decisions` rows contain only an opaque `inference_route_id`. They do not
contain `model_version`. The mapping from route to model version, production lifecycle, and
deployment interval is governed DataHub MLModel metadata. This keeps the LLM, prompt, code, and
DuckDB access identical while changing only the availability of DataHub context.

## Model truthfulness

The generator creates 800 labeled training rows and trains two logistic-regression models with
deterministic batch gradient descent. Inspection decisions are computed from the serialized model
coefficients; they are not assigned by fixture rules.

Model v1 uses verified labels. Model v2 is trained with 50 subtle-defect labels corrupted to good,
which causes the version-specific false negatives. Camera drift hides the defect signal from v1
features and produces the independent sensor-path failure.

## Reporting

Judge-facing material reports raw counts plus ground-truth recall and over-containment. It does
not describe the reduction from all 30 factory LOTs as an optimizer result.
