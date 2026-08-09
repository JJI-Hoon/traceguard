# TraceGuard

[![CI](https://github.com/JJI-Hoon/traceguard/actions/workflows/ci.yml/badge.svg)](https://github.com/JJI-Hoon/traceguard/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)

[Devpost submission](https://devpost.com/software/traceguard-governed-ai-quality-containment) ·
[2:57 demo video](https://www.youtube.com/watch?v=t9rGMqhOgcU) ·
[Judge evidence](examples/judge-summary.md)

![TraceGuard digital-to-physical containment graph](assets/devpost-thumbnail.png)

**Turn a failed AI decision into the exact governed real-world action it requires.**

When a production quality model silently fails, TraceGuard follows DataHub lineage to identify
the governed sensor or model path. TraceGuard then resolves that path through synthetic factory
rows into physical LOTs and shipments, computes a policy-minimal safe containment scope, requires
human approval, simulates MES actions, and writes the governed result back to DataHub.

The hero model-version incident traces production v2 to an opaque inference route, then narrows
**15 exposed LOTs / 77 cells** to **7 action LOTs / 42 cells** after clearing **8 LOTs / 35
cells** with explicit evidence. Two LOTs require shipment recall and five require hold plus
reinspection. The affected set includes **LOT-002**, a delivered six-cell LOT that timestamp
triage misses because its decision arrived later through a backfilled route.

The camera fixture remains an honest positive control: **12 exposed LOTs / 47 cells** become **7
action LOTs / 28 cells**, and both Agent profiles are exact 5/5. No DataHub accuracy advantage is
claimed for that fixture.

## What TraceGuard is — and is not

TraceGuard is not a replacement for a data platform, catalog, MES, QMS, or model monitor. It is
the incident-response layer between them:

| System | Responsibility in this demo |
|---|---|
| DataHub | Identifies the authoritative affected sensor, model, deployment, and decision path |
| TraceGuard | Resolves that digital path to LOTs, inventory, and shipments; computes a deterministic policy scope |
| Human approver | Accepts or rejects the exact fingerprinted containment plan |
| Mock MES | Applies only allow-listed, idempotent hold, reinspection, recall, and rollback operations |
| DataHub write-back | Preserves the Incident, evidence, governed state, and decision record for audit and reuse |

Manufacturing suites such as Siemens Opcenter can own execution and quality workflows, while data
platforms such as Snowflake can own governed enterprise data. TraceGuard is designed to sit above
those systems rather than replace them: its reusable contribution is the
**decision-to-consequence containment boundary** for silent AI failures. The public prototype uses
DuckDB and a Mock MES, so it demonstrates the integration pattern rather than claiming production
connectors to those commercial systems.

## Why DataHub matters

TraceGuard treats DataHub as operational context, not a catalog screenshot:

1. the agent searches catalog entities, traverses governed lineage, and reads a bounded DataHub
   MLModel deployment context;
2. a deterministic Python engine joins the resolved selector to factory rows and classifies
   physical LOTs as RED, AMBER, or GREEN;
3. a human approves the exact SHA-256 fingerprint of the proposed plan;
4. approved results write back an Incident, structured properties, tags, terms, description,
   decision document, model deprecation, and Incident status.

The benchmark holds the LLM, agent loop, prompt, and DuckDB access constant. The DataHub condition
adds only read-only catalog search, lineage, entity context, and the bounded MLModel deployment
context needed to map a governed production model to an opaque route. A time-window heuristic
remains as a third baseline. Every LLM condition is repeated five times.
Each stability artifact includes the complete read-only tool trace, evidence, selector, context
profile, and deterministic action set for every run.

Measured results on the pristine fixture (`gpt-5.6-sol`, medium effort, five runs per profile per
incident; ten Agent runs per incident and twenty total):

| Model incident condition | Exact runs | Recall | Precision | FP | FN | Governed behavior |
|---|---:|---:|---:|---:|---:|---|
| Agent + DataHub | 5/5 | 100% | 100% | 0 | 0 | Resolves PRODUCTION v2 to `route-c91e` |
| Same Agent, tables only | 0/5 | 0% | 0% | 0 | 7 | Safely abstains; does not guess model identity |
| Timestamp heuristic | 0/1 | 85.7% | 50% | 6 | 1 | Misses backfilled `LOT-002` |

The tables-only Agent is intentionally governed to return
`UNRESOLVED_NO_GOVERNED_MAPPING` instead of treating route frequency, outcomes, timestamps, or
backfill patterns as authoritative model identity. All five abstentions and all false negatives
remain in the public report. The camera incident is also reported: both Agent profiles are exact
5/5 because the camera/calibration selector is directly supported by runtime observations.

For the model incident, factory decision rows expose only an opaque `inference_route_id`. The
route-to-model-version and deployment mapping exists only in governed DataHub MLModel metadata;
`model_version` is intentionally absent from the runtime decision table.

## Architecture

See [docs/architecture.md](docs/architecture.md) for the execution boundary and governed write
surface.

## Verified self-hosted baseline

- DataHub Core `v1.6.0`
- `mcp-server-datahub==0.6.0`
- MCP mutations explicitly enabled with `TOOLS_IS_MUTATION_ENABLED=true`
- allow-listed GraphQL wrappers for `raiseIncident`, `updateIncidentStatus`, and
  `updateDeprecation`
- Agent Registry, Change Proposals, and first-class `mlModelDeployment` excluded after live Core
  capability gates
- synthetic data and actions only

## Quick start

> **Docker allocation:** DataHub's tested quickstart configuration uses **2 CPUs, 8 GB RAM,
> 2 GB swap, and 13 GB of free disk**. Allocate these resources to Docker Desktop before
> starting Core. See the
> [official DataHub quickstart requirements](https://github.com/datahub-project/datahub/blob/504a70eb28bddbfbc31c875c3cd59dfe17465de8/docs/quickstart.md).

> **Review without running DataHub:** Start with the
> [published evidence index](examples/README.md), the
> [live Core/MCP read trace](examples/agent-context-live-smoke.json), the
> [Agent model-context tool receipt](examples/model-context-tool-live.json), the
> [governed write-back receipt](examples/governed-writeback-live.json), and the
> [browser E2E receipt](examples/ui-e2e-smoke.json).

Prerequisites:

- Python 3.11
- [uv](https://docs.astral.sh/uv/)
- Docker Desktop with the allocation above

Copy `.env.example` to `.env`. Then, on macOS or Linux:

```shell
make demo
```

This installs the pinned environment, generates the deterministic fixture, starts and seeds
DataHub Core, runs capability verification and tests, generates the deterministic baseline, and
opens the Streamlit demo.

For an already-running Core instance:

```shell
./scripts/day0.sh --skip-quickstart
make baseline
make app
```

On Windows:

```powershell
.\scripts\day0.ps1
python -m uv run python -m traceguard.benchmark
python -m uv run streamlit run src/traceguard/streamlit_app.py
```

Run the Mock MES API separately if desired:

```shell
make mes
```

Its OpenAPI UI is available at `http://127.0.0.1:8090/docs`.

## LLM benchmark

Set `OPENAI_API_KEY` locally. The default model is `gpt-5.6-sol` with medium reasoning effort
through the OpenAI Responses API. First run one model-incident smoke:

```shell
make agent-smoke
```

The smoke must show `datahub_get_model_deployment_context` returning the governed production
route before the repeated benchmark is run. Then execute both measured profiles and generate the
comparison report:

```shell
make measured
```

Starter API projects with an RPM 3 limit can set
`OPENAI_MIN_REQUEST_INTERVAL_SECONDS=21`; the same pacing applies to both Agent profiles.

The code marks scripted or fake backends `TEST_ONLY`; those results must not be presented as
measured benchmark evidence. The report includes every completed run, even when it is unstable or
wrong. Exact 5/5 DataHub accuracy, stable selectors/action sets, and matched execution metadata
gate strong comparative wording only; they never remove rows.

## Public evidence

- [60-second judge summary](examples/judge-summary.md): answer-first result, safety boundary, and
  direct artifact map for review without running Docker.
- [Live Core/MCP read-path smoke](examples/agent-context-live-smoke.json): structured catalog
  search, exact MLModel retrieval, and three-hop upstream lineage.
- [Live deployment-context boundary](examples/deployment-context-live.json): the PRODUCTION MLModel
  maps to the opaque runtime inference route only through governed DataHub metadata.
- [Live Agent model-context tool](examples/model-context-tool-live.json): the bounded read-only
  tool exposed to the Agent returns the governed production stage, opaque route, deployment
  interval, and linked jobs from the live self-hosted Core.
- [Live governed write-back receipt](examples/governed-writeback-live.json): the approved fixed
  surface of five MCP mutations and three GraphQL operations; the created Decision document is
  read back before the coordinator reports success.
- [Browser E2E smoke](examples/ui-e2e-smoke.json): both incident views, fingerprinted approval,
  Mock MES execution, and the Streamlit-triggered governed write-back path.
- [Non-Windows clean clone](examples/non-windows-clean-clone.json): a fresh public clone on
  Debian/Python 3.11 regenerated the fixture and passed 55 tests, Ruff, the baseline, and the
  bash entrypoint syntax check.
- [Time-window baseline](examples/time-only-baseline.json): eight camera false positives and one
  model-incident false negative.
- [Measured controlled Agent ablation](examples/three-condition-benchmark.json): complete
  five-run DataHub and tables-only results plus deterministic baselines; no completed row is
  suppressed.
- [DataHub Agent traces](examples/stability-datahub.json) and
  [tables-only Agent traces](examples/stability-tables-only.json): every selector, tool call,
  action set, prompt hash, model setting, and token-usage receipt.
- [Adversarial tables-only baselines](examples/adversarial-baselines.json): five named selector
  policies evaluated without using truth during selection.
- [Leakage audit](examples/leakage-audit.json): the complete declared frequency, recency, LOT-ID,
  unit-count, and prediction-distribution policies, including both failures and successful
  statistical guesses.
- [Manufacturing Quality Containment Skill](skills/manufacturing-quality-containment/SKILL.md):
  a reusable DataHub workflow for lineage investigation, deterministic risk calculation,
  fingerprint-bound approval, idempotent physical action, and verified graph write-back.
- [Containment plans](examples/README.md): deterministic camera and model plans, fixture truth,
  and the evidence publication policy.
- [DataHub Core issue evidence](https://github.com/datahub-project/datahub/issues/18607#issuecomment-5127283474)
  and an [open, unmerged upstream PR with regression coverage for the Windows CP949 quickstart
  UTF-8 fix](https://github.com/datahub-project/datahub/pull/18758).

## Tests

```shell
uv run pytest
uv run ruff check .
```

The current suite covers fixture invariants, real logistic-model generation, exposure resolution,
the three-condition benchmark schema, pristine-fixture leakage rejection, safe read-only agent
tools, five-run stability, approval
fingerprints, idempotent Mock MES actions, the FastAPI surface, GraphQL wrappers, and governed
DataHub write-back.

## Beyond manufacturing

TraceGuard implements a broader **decision-to-consequence containment** pattern:

| Domain | Governed decision path | Affected object | Approved action |
|---|---|---|---|
| Manufacturing | camera / model → inspection decision | LOT, inventory, shipment | hold, reinspect, recall |
| Lending | model version → underwriting decision | loan application | pause, review, remediate |
| Insurance | scoring model → claim decision | insurance claim | reopen, review, notify |
| Content moderation | model / policy → moderation decision | post or account | restore, re-review, escalate |

The demo is manufacturing-specific because the physical impact is easy to see, while the control
pattern remains the same: authoritative model identity, bounded consequence resolution,
deterministic policy, human approval, idempotent action, and governed write-back.

## Responsible use

All factory, model, shipment, and MES data is synthetic. The LLM cannot execute containment or
arbitrary GraphQL. High-risk actions are deterministic, allow-listed, fingerprinted, approved by
a human, and idempotent.

## Provenance and AI assistance

TraceGuard was created during the hackathon submission period. AI coding assistants, including
Codex, were used for implementation, testing, documentation, and review. Every submitted behavior
is backed by automated tests, public execution receipts, or an explicit unmeasured gate. No
company-private data, code, or process documents were used; the complete factory datapack is
synthetic. The English demo narration is generated with OpenAI `gpt-4o-mini-tts` using the
`cedar` voice and is explicitly disclosed in the opening frames and video description.

## License

Apache License 2.0. See [LICENSE](LICENSE).
