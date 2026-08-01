"""Minimal judge-facing TraceGuard demo UI."""

from __future__ import annotations

import html
import json
import os
from collections import Counter
from dataclasses import asdict
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

from traceguard.agent import AgentConditionRunner, AgentExecution, OpenAIResponsesBackend
from traceguard.benchmark import BenchmarkEvaluator, TimeOnlyRunner, run_from_containment_plan
from traceguard.containment import INCIDENTS, IncidentSpec
from traceguard.governance import GovernedContainmentService, plan_fingerprint
from traceguard.writeback import DataHubWritebackCoordinator

load_dotenv()

DATABASE_PATH = Path(os.getenv("TRACEGUARD_DATABASE", "work/traceguard.duckdb"))
GROUND_TRUTH_PATH = Path(
    os.getenv("TRACEGUARD_GROUND_TRUTH", "examples/incident-ground-truth.json")
)
BENCHMARK_REPORT_PATH = Path(
    os.getenv("TRACEGUARD_BENCHMARK_REPORT", "examples/three-condition-benchmark.json")
)


def _service() -> GovernedContainmentService:
    if "governed_service" not in st.session_state:
        st.session_state.governed_service = GovernedContainmentService(DATABASE_PATH)
    return st.session_state.governed_service


def _resolved_incident(execution: AgentExecution, base: IncidentSpec) -> IncidentSpec:
    investigation = execution.investigation
    return IncidentSpec(
        incident_id=base.incident_id,
        scenario_type=base.scenario_type,
        selector_type=investigation.selector_type,
        selector_value=investigation.selector_value,
        time_window_start=base.time_window_start,
        time_window_end=base.time_window_end,
    )


def _clear_downstream_state(incident_id: str) -> None:
    for prefix in (
        "approval-result",
        "mes",
        "writeback",
        "writeback-confirm",
    ):
        st.session_state.pop(f"{prefix}-{incident_id}", None)


def _render_live_agent_error(exc: Exception) -> None:
    message = str(exc)
    if "insufficient_quota" in message or "current quota" in message:
        st.error(
            "OpenAI API credit is unavailable. The API key was accepted, but its organization "
            "has no usable credit or the project/organization spend limit is zero."
        )
        st.markdown(
            "Add prepaid credit in [OpenAI API Billing]"
            "(https://platform.openai.com/settings/organization/billing), confirm that "
            "**Credit remaining is greater than $0.00**, and check both organization and "
            "project spend limits before retrying. A ChatGPT subscription does not include "
            "API credit."
        )
        return
    st.error(f"Live investigation failed: {message}")


def _investigate(base_incident: IncidentSpec) -> tuple[IncidentSpec, AgentExecution | None]:
    live_available = bool(os.getenv("OPENAI_API_KEY"))
    options = ["LIVE_AGENT", "RECORDED_EVIDENCE_REPLAY"] if live_available else [
        "RECORDED_EVIDENCE_REPLAY"
    ]
    mode = st.selectbox(
        "Investigation source",
        options=options,
        format_func=lambda value: (
            "Live LLM agent — DataHub context"
            if value == "LIVE_AGENT"
            else "Recorded evidence replay — no LLM claim"
        ),
        help=(
            "Live mode resolves the selector with the read-only agent. Replay mode keeps the "
            "demo usable without an API key and is explicitly excluded from measured evidence."
        ),
    )
    execution_key = f"agent-execution-{base_incident.incident_id}"

    if mode == "RECORDED_EVIDENCE_REPLAY":
        st.info(
            "RECORDED EVIDENCE REPLAY — the selector comes from the published synthetic fixture. "
            "This path demonstrates deterministic containment and governance; it is not reported "
            "as an LLM Agent benchmark result."
        )
        return base_incident, None

    if st.button("Run live governed investigation", type="primary"):
        _clear_downstream_state(base_incident.incident_id)
        with st.spinner("Agent is resolving the affected DataHub path…"):
            try:
                execution = AgentConditionRunner(
                    database_path=DATABASE_PATH,
                    backend_factory=OpenAIResponsesBackend,
                    profile="DATAHUB_CONTEXT",
                ).run(base_incident)
                st.session_state[execution_key] = execution
            except Exception as exc:
                st.session_state.pop(execution_key, None)
                _render_live_agent_error(exc)

    execution = st.session_state.get(execution_key)
    if execution is None:
        st.warning(
            "Run the live investigation before reviewing a containment plan. No fixed selector "
            "is used in this mode."
        )
        st.stop()

    investigation = execution.investigation
    st.success(
        f"Live agent resolved {investigation.selector_type} = "
        f"{investigation.selector_value}"
    )
    st.caption(
        f"Backend: {investigation.backend} · Model: {investigation.model or 'unknown'} · "
        f"Tool calls: {len(investigation.tool_calls) - 1}"
    )
    with st.expander("Inspect live Agent evidence and tool trace"):
        st.json(
            {
                "selector_type": investigation.selector_type,
                "selector_value": investigation.selector_value,
                "evidence": investigation.evidence,
                "summary": investigation.summary,
                "execution_metadata": investigation.execution_metadata,
                "tool_calls": investigation.tool_calls,
            }
        )
    return _resolved_incident(execution, base_incident), execution


def _metric_table(incident, plan):
    if BENCHMARK_REPORT_PATH.exists():
        report = json.loads(BENCHMARK_REPORT_PATH.read_text(encoding="utf-8"))
        labels = {
            "AGENT_WITH_DATAHUB": "Agent + DataHub",
            "AGENT_TABLES_ONLY": "Same Agent, tables only",
            "TIME_FILTER_HEURISTIC": "Timestamp heuristic",
        }
        measured_rows = []
        for condition in labels:
            match = next(
                (
                    row
                    for row in report["rows"]
                    if row["incident_id"] == incident.incident_id
                    and row["condition"] == condition
                ),
                None,
            )
            if match is None:
                continue
            metrics = match["metric_summary"]
            measured_rows.append(
                {
                    "Condition": labels[condition],
                    "Runs": f"{match['runs_completed']}/{match['runs_required']}",
                    "Action LOT recall": f"{metrics['action_lot_recall_percent']:.1f}%",
                    "Precision": f"{metrics['action_lot_precision_percent']:.1f}%",
                    "False positives": metrics["false_positive_lot_count"],
                    "False negatives": metrics["false_negative_lot_count"],
                    "Action LOTs": metrics["predicted_action_lot_count"],
                }
            )
        if measured_rows:
            return measured_rows

    evaluator = BenchmarkEvaluator(GROUND_TRUTH_PATH)
    engine_run = run_from_containment_plan(
        plan,
        condition="DETERMINISTIC_ENGINE_AFTER_CONTEXT_RESOLUTION",
    )
    time_run = TimeOnlyRunner(DATABASE_PATH).run(incident)
    engine_metrics = evaluator.evaluate(engine_run)
    time_metrics = evaluator.evaluate(time_run)
    return [
        {
            "Condition": "Resolved containment plan",
            "Action LOT recall": f"{engine_metrics.action_lot_recall_percent:.1f}%",
            "Precision": f"{engine_metrics.action_lot_precision_percent:.1f}%",
            "False positives": engine_metrics.false_positive_lot_count,
            "False negatives": engine_metrics.false_negative_lot_count,
            "Action LOTs": engine_metrics.predicted_action_lot_count,
        },
        {
            "Condition": "Timestamp heuristic",
            "Action LOT recall": f"{time_metrics.action_lot_recall_percent:.1f}%",
            "Precision": f"{time_metrics.action_lot_precision_percent:.1f}%",
            "False positives": time_metrics.false_positive_lot_count,
            "False negatives": time_metrics.false_negative_lot_count,
            "Action LOTs": time_metrics.predicted_action_lot_count,
        },
    ]


def _workflow_stage(incident_id: str) -> int:
    if st.session_state.get(f"writeback-{incident_id}"):
        return 5
    if st.session_state.get(f"mes-{incident_id}"):
        return 4
    if st.session_state.get(f"approval-result-{incident_id}"):
        return 3
    return 2


def _render_workflow(stage: int) -> None:
    labels = (
        ("1", "Detect"),
        ("2", "DataHub trace"),
        ("3", "Approve plan"),
        ("4", "Act in MES"),
        ("5", "Record in DataHub"),
    )
    items = []
    for number, label in labels:
        state = "done" if int(number) < stage else "active" if int(number) == stage else ""
        items.append(
            f'<div class="tg-step {state}"><span>{number}</span>'
            f"<strong>{html.escape(label)}</strong></div>"
        )
    st.markdown(
        f'<div class="tg-workflow">{"".join(items)}</div>',
        unsafe_allow_html=True,
    )


def _render_system_boundary(
    incident_id: str,
    plan,
    agent_execution: AgentExecution | None,
) -> None:
    if incident_id == "INC-MODEL-001":
        datahub_path = "MLModel v2 [PRODUCTION] → route-c91e → inspection decisions"
        datahub_detail = (
            "The governed model-to-route deployment mapping is catalog context; the factory "
            "decision table contains only an opaque route ID."
        )
    else:
        datahub_path = (
            "CAM-WELD-01 + CAL-DRIFT-2026-07-28 → observations → features → decisions"
        )
        datahub_detail = (
            "Lineage identifies the affected sensor and calibration path before any physical "
            "LOT query is executed."
        )

    provenance = (
        "LIVE AGENT RESOLUTION"
        if agent_execution is not None
        else "RECORDED FIXTURE RESOLUTION"
    )
    stage = _workflow_stage(incident_id)
    action_state = (
        "Recorded in DataHub"
        if stage == 5
        else "MES actions applied"
        if stage == 4
        else "Plan approved"
        if stage == 3
        else "Awaiting human approval"
    )
    st.markdown(
        f"""
        <div class="tg-boundary-intro">
          <strong>Who does what?</strong>
          DataHub identifies the affected digital decision path. TraceGuard resolves that path
          into physical consequences. MES executes only the fingerprint-approved plan.
        </div>
        <div class="tg-boundary-grid">
          <section class="tg-boundary-card datahub">
            <small>1 · DATAHUB CONTEXT</small>
            <h4>Find the governed digital path</h4>
            <code>{html.escape(datahub_path)}</code>
            <p>{html.escape(datahub_detail)}</p>
            <span class="tg-proof">{html.escape(provenance)}</span>
            <span class="tg-does-not">Does not calculate or execute physical containment</span>
          </section>
          <section class="tg-boundary-card traceguard">
            <small>2 · TRACEGUARD RESOLUTION</small>
            <h4>Turn decisions into physical exposure</h4>
            <code>{plan.summary.exposed_lot_count} exposed LOTs →
            {plan.summary.action_lot_count} action LOTs</code>
            <p>Deterministic joins resolve decisions to LOTs, inventory, and shipments; policy
            evidence clears {plan.summary.exonerated_lot_count} exposed LOTs.</p>
            <span class="tg-proof">DETERMINISTIC + TESTED</span>
            <span class="tg-does-not">The LLM cannot set risk tiers or execute actions</span>
          </section>
          <section class="tg-boundary-card operations">
            <small>3 · HUMAN + MES</small>
            <h4>Approve and apply governed action</h4>
            <code>{html.escape(action_state)}</code>
            <p>A human approves the exact SHA-256 plan fingerprint before allow-listed,
            idempotent hold, reinspection, recall, or rollback operations run.</p>
            <span class="tg-proof">{html.escape(action_state.upper())}</span>
            <span class="tg-does-not">Results write back to DataHub as audit context</span>
          </section>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_approval_receipt(approval) -> None:
    st.markdown(
        f"""
        <div class="tg-receipt tg-approved">
          <div>
            <small>APPROVAL LOCKED</small>
            <strong>{html.escape(approval.decision)}</strong>
          </div>
          <div>
            <small>APPROVAL ID</small>
            <strong>{html.escape(approval.approval_id)}</strong>
          </div>
          <div>
            <small>PLAN FINGERPRINT</small>
            <code>{html.escape(approval.plan_fingerprint[:16])}&hellip;</code>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_mes_receipt(receipt) -> None:
    counts = Counter(action.action_type for action in receipt.actions)
    cards = []
    for action_type in ("RECALL", "HOLD", "REINSPECT"):
        cards.append(
            f'<div class="tg-action-card {action_type.lower()}">'
            f"<small>{html.escape(action_type)}</small>"
            f"<strong>{counts.get(action_type, 0)}</strong>"
            "<span>operations applied</span></div>"
        )
    if receipt.model_rollback == "SIMULATED_V2_TO_V1":
        rollback_value = "v2 &rarr; v1"
        rollback_detail = "simulated safely"
    else:
        rollback_value = "N/A"
        rollback_detail = "not part of this incident"
    cards.append(
        '<div class="tg-action-card rollback">'
        "<small>MODEL ROLLBACK</small>"
        f"<strong>{rollback_value}</strong>"
        f"<span>{rollback_detail}</span></div>"
    )
    st.markdown(
        f"""
        <div class="tg-action-grid">{"".join(cards)}</div>
        <div class="tg-receipt">
          <div>
            <small>ACTION SCOPE</small>
            <strong>{receipt.action_lot_count} LOTs / {receipt.action_unit_count} cells</strong>
          </div>
          <div>
            <small>CONTROL</small>
            <strong>Allow-listed + idempotent</strong>
          </div>
          <div>
            <small>BOUND TO</small>
            <code>{html.escape(receipt.plan_fingerprint[:16])}&hellip;</code>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_writeback_receipt(writeback) -> None:
    operations = []
    for operation in writeback.operations:
        operation_name = html.escape(operation.operation)
        operations.append(
            '<div class="tg-operation">'
            '<span class="tg-check">&#10003;</span>'
            f"<div><strong>{operation_name}</strong>"
            f"<small>{html.escape(operation.status)}</small></div></div>"
        )
    st.markdown(
        f"""
        <div class="tg-writeback-header">
          <div><small>INCIDENT</small><strong>{html.escape(writeback.incident_id)}</strong></div>
          <div>
            <small>GOVERNED OPERATIONS</small>
            <strong>{len(writeback.operations)} applied</strong>
          </div>
          <div><small>AUDIT RECORD</small><strong>Saved in DataHub</strong></div>
        </div>
        <div class="tg-operation-grid">{"".join(operations)}</div>
        """,
        unsafe_allow_html=True,
    )


def main() -> None:
    st.set_page_config(page_title="TraceGuard", page_icon="🛡️", layout="wide")
    st.markdown(
        """
        <style>
        .block-container { padding-top: 2rem; padding-bottom: 4rem; max-width: 1500px; }
        [data-testid="stMetric"] {
            background: linear-gradient(145deg, #0f172a, #172554);
            border: 1px solid #334155;
            border-radius: 14px;
            padding: 14px 16px;
        }
        [data-testid="stMetricLabel"], [data-testid="stMetricValue"] { color: #f8fafc; }
        .tg-badges span {
            display: inline-block;
            margin: 0 8px 10px 0;
            padding: 5px 10px;
            border: 1px solid #3b82f6;
            border-radius: 999px;
            color: #bfdbfe;
            background: #172554;
            font-size: 0.82rem;
        }
        .tg-callout {
            border-left: 5px solid #22c55e;
            background: #052e16;
            color: #dcfce7;
            padding: 14px 18px;
            border-radius: 8px;
            margin: 10px 0 18px;
        }
        .tg-callout strong { color: #ffffff; }
        .tg-boundary-intro {
            border: 1px solid #1d4ed8;
            background: linear-gradient(120deg, #172554, #0f172a);
            color: #dbeafe;
            padding: 14px 18px;
            border-radius: 12px;
            margin: 10px 0 12px;
        }
        .tg-boundary-intro strong { color: #ffffff; margin-right: 6px; }
        .tg-boundary-grid {
            display: grid;
            grid-template-columns: repeat(3, 1fr);
            gap: 12px;
            margin: 0 0 22px;
        }
        .tg-boundary-card {
            border: 1px solid #334155;
            border-top: 4px solid #64748b;
            border-radius: 14px;
            background: #111827;
            padding: 16px;
            min-width: 0;
        }
        .tg-boundary-card.datahub { border-top-color: #3b82f6; }
        .tg-boundary-card.traceguard { border-top-color: #22c55e; }
        .tg-boundary-card.operations { border-top-color: #f59e0b; }
        .tg-boundary-card small {
            color: #94a3b8;
            display: block;
            letter-spacing: 0.08em;
            font-size: 0.7rem;
        }
        .tg-boundary-card h4 { color: #f8fafc; margin: 7px 0 10px; }
        .tg-boundary-card code {
            color: #bfdbfe;
            background: #0f172a;
            display: block;
            padding: 9px;
            border-radius: 8px;
            overflow-wrap: anywhere;
            white-space: normal;
        }
        .tg-boundary-card p { color: #cbd5e1; font-size: 0.84rem; min-height: 64px; }
        .tg-proof {
            display: inline-block;
            color: #dcfce7;
            background: #14532d;
            border-radius: 999px;
            padding: 4px 8px;
            font-size: 0.66rem;
            font-weight: 700;
            margin-bottom: 8px;
        }
        .tg-does-not { color: #94a3b8; display: block; font-size: 0.72rem; }
        .tg-workflow {
            display: grid;
            grid-template-columns: repeat(5, 1fr);
            gap: 8px;
            margin: 8px 0 22px;
        }
        .tg-step {
            border: 1px solid #334155;
            background: #111827;
            color: #94a3b8;
            border-radius: 12px;
            padding: 10px 12px;
            display: flex;
            gap: 9px;
            align-items: center;
        }
        .tg-step span {
            width: 24px;
            height: 24px;
            border-radius: 999px;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            background: #1e293b;
            font-size: 0.75rem;
        }
        .tg-step.done { border-color: #166534; color: #bbf7d0; }
        .tg-step.done span { background: #166534; }
        .tg-step.active {
            border-color: #3b82f6;
            color: white;
            box-shadow: 0 0 0 1px #1d4ed8 inset;
        }
        .tg-step.active span { background: #2563eb; }
        .tg-receipt, .tg-writeback-header {
            display: grid;
            grid-template-columns: repeat(3, 1fr);
            gap: 10px;
            margin: 12px 0 16px;
        }
        .tg-receipt > div, .tg-writeback-header > div {
            border: 1px solid #334155;
            background: #111827;
            border-radius: 12px;
            padding: 14px;
            min-width: 0;
        }
        .tg-receipt small, .tg-writeback-header small, .tg-action-card small {
            color: #94a3b8;
            display: block;
            letter-spacing: 0.08em;
            font-size: 0.7rem;
            margin-bottom: 5px;
        }
        .tg-receipt strong, .tg-writeback-header strong { color: #f8fafc; display: block; }
        .tg-receipt code { color: #93c5fd; }
        .tg-approved { border-left: 4px solid #22c55e; padding-left: 10px; }
        .tg-action-grid {
            display: grid;
            grid-template-columns: repeat(4, 1fr);
            gap: 10px;
            margin: 10px 0;
        }
        .tg-action-card {
            border: 1px solid #334155;
            border-top: 4px solid #64748b;
            border-radius: 12px;
            background: #111827;
            padding: 14px;
        }
        .tg-action-card.recall { border-top-color: #ef4444; }
        .tg-action-card.hold, .tg-action-card.reinspect { border-top-color: #f59e0b; }
        .tg-action-card.rollback { border-top-color: #3b82f6; }
        .tg-action-card strong { color: white; font-size: 1.55rem; display: block; }
        .tg-action-card span { color: #cbd5e1; font-size: 0.8rem; }
        .tg-operation-grid {
            display: grid;
            grid-template-columns: repeat(4, 1fr);
            gap: 9px;
            margin-bottom: 16px;
        }
        .tg-operation {
            border: 1px solid #334155;
            border-radius: 10px;
            background: #111827;
            padding: 10px;
            display: flex;
            align-items: center;
            gap: 9px;
        }
        .tg-operation strong { color: #f8fafc; display: block; font-size: 0.78rem; }
        .tg-operation small { color: #86efac; display: block; font-size: 0.68rem; }
        .tg-check {
            width: 22px;
            height: 22px;
            border-radius: 999px;
            background: #166534;
            color: white;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            flex: none;
        }
        @media (max-width: 900px) {
            .tg-boundary-grid, .tg-action-grid, .tg-receipt, .tg-writeback-header {
                grid-template-columns: 1fr;
            }
            .tg-workflow { grid-template-columns: 1fr; }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    st.title("TraceGuard — Governed AI Quality Containment")
    st.caption(
        "When a production model fails, DataHub identifies the governed digital path; "
        "TraceGuard determines which physical products and shipments require action."
    )
    st.markdown(
        """
        <div class="tg-badges">
          <span>DataHub Core 1.6</span>
          <span>DataHub MCP</span>
          <span>Deterministic risk engine</span>
          <span>Fingerprint-bound approval</span>
          <span>Synthetic factory only</span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    incident_id = st.selectbox(
        "Incident",
        options=list(INCIDENTS),
        format_func=lambda value: (
            "Camera lighting/calibration drift"
            if value == "INC-CAMERA-001"
            else "Wrong model version deployment"
        ),
    )
    base_incident = INCIDENTS[incident_id]
    incident, agent_execution = _investigate(base_incident)
    service = _service()
    plan = service.plan(incident)
    fingerprint = plan_fingerprint(plan)
    _render_workflow(_workflow_stage(incident_id))
    _render_system_boundary(incident_id, plan, agent_execution)

    link_columns = st.columns((1, 3))
    with link_columns[0]:
        st.link_button(
            "Open live DataHub graph",
            os.getenv("DATAHUB_UI_URL", "http://localhost:9002"),
            width="stretch",
        )
    with link_columns[1]:
        st.caption(
            "DataHub is the governed context graph, not the MES and not the containment "
            "calculator. The local demo uses a synthetic DuckDB factory and Mock MES."
        )

    cleared_units = plan.summary.exposed_unit_count - plan.summary.action_unit_count
    columns = st.columns(6)
    columns[0].metric("Exposed LOTs", plan.summary.exposed_lot_count)
    columns[1].metric("Action LOTs", plan.summary.action_lot_count)
    columns[2].metric("Cleared LOTs", plan.summary.exonerated_lot_count)
    columns[3].metric("Exposed units", plan.summary.exposed_unit_count)
    columns[4].metric("Action units", plan.summary.action_unit_count)
    columns[5].metric("Units cleared", cleared_units)

    scenario_message = (
        "<strong>LOT-002 caught:</strong> a delivered six-unit LOT was produced outside the "
        "incident window but received a delayed decision through the affected production route."
        if incident_id == "INC-MODEL-001"
        else (
            "<strong>Minimum safe scope:</strong> 12 exposed LOTs / 47 units become "
            "7 action LOTs / 28 units. Five exposed LOTs are cleared by product or QMS evidence."
        )
    )
    st.markdown(
        f'<div class="tg-callout">{scenario_message}</div>',
        unsafe_allow_html=True,
    )

    if incident_id == "INC-MODEL-001":
        st.subheader("Why DataHub changes the answer")
        st.markdown(
            "Factory decisions contain only an opaque `inference_route_id`. DataHub MLModel "
            "metadata supplies the governed mapping from **PRODUCTION v2** to that route; the "
            "tables-only condition receives no model-version or deployment mapping."
        )
        st.code(
            "MLModel v2 [PRODUCTION] → route-c91e → decisions → LOT-002 → SHIP-001 [DELIVERED]",
            language=None,
        )
    else:
        st.subheader("How the sensor path narrows scope")
        st.markdown(
            "The camera and calibration path is directly supported by runtime observations, so "
            "both measured Agent profiles are exact 5/5. That path still matters operationally: "
            "three LOTs in the same time window used another camera and are excluded before "
            "containment."
        )
        st.code(
            "CAM-WELD-01 + CAL-DRIFT-2026-07-28 → observations → features → decisions → LOTs",
            language=None,
        )

    actionable = [
        asdict(decision)
        for decision in plan.decisions
        if decision.exposure_status != "NOT_EXPOSED"
    ]
    st.subheader("Exposure and containment evidence")
    st.dataframe(
        actionable,
        width="stretch",
        hide_index=True,
        column_order=(
            "lot_id",
            "exposure_status",
            "risk_tier",
            "action_type",
            "unit_count",
            "shipment_ids",
            "exoneration_reason",
            "rationale",
        ),
    )

    st.subheader("Benchmark evidence")
    st.dataframe(_metric_table(incident, plan), width="stretch", hide_index=True)
    if BENCHMARK_REPORT_PATH.exists():
        st.caption(
            "Published measured evidence: five real Agent runs per profile plus the "
            "deterministic timestamp baseline. Tables-only model runs safely abstain instead "
            "of guessing an ungoverned route; all false negatives remain visible."
        )
    elif agent_execution is None:
        st.caption(
            "Replay mode validates the deterministic plan and timestamp baseline only. "
            "It is excluded from measured Agent evidence."
        )
    else:
        st.caption(
            "The resolved-plan row above comes from this live Agent selector. "
            "The final three-condition table is published only from the repeated-run harness; "
            "one interactive run is not presented as a stability result."
        )

    st.subheader("Human approval")
    st.code(fingerprint, language=None)
    approval_result_key = f"approval-result-{incident_id}"
    with st.form(f"approval-form-{incident_id}"):
        approver = st.text_input(
            "Approver",
            value="reviewer@traceguard.demo",
            help="Synthetic demo identity; no real account is used.",
        )
        decision = st.radio("Decision", ("APPROVED", "REJECTED"), horizontal=True)
        submitted = st.form_submit_button("Record decision")
    if submitted:
        try:
            approval = service.decide(
                incident,
                submitted_fingerprint=fingerprint,
                approver=approver,
                decision=decision,
            )
            st.session_state[approval_result_key] = approval
            st.success(f"Decision recorded: {approval.approval_id}")
        except ValueError as exc:
            st.error(str(exc))

    approval = st.session_state.get(approval_result_key)
    if approval:
        _render_approval_receipt(approval)
        with st.expander("Inspect complete approval receipt"):
            st.json(asdict(approval))
        if st.button("Execute approved synthetic MES plan", type="primary"):
            try:
                receipt = service.execute(incident, approval.approval_id)
                st.session_state[f"mes-{incident_id}"] = receipt
                st.success(
                    f"Applied {len(receipt.actions)} idempotent MES operations "
                    f"for {receipt.action_lot_count} LOTs."
                )
            except PermissionError as exc:
                st.error(str(exc))

    mes_receipt = st.session_state.get(f"mes-{incident_id}")
    if mes_receipt:
        st.subheader("Mock MES actions")
        _render_mes_receipt(mes_receipt)
        with st.expander("Inspect complete MES receipt"):
            st.json(asdict(mes_receipt))
        enable_writeback = st.checkbox(
            "I understand this mutates the local synthetic DataHub catalog.",
            key=f"writeback-confirm-{incident_id}",
        )
        if st.button(
            "Write governed result to DataHub",
            disabled=not enable_writeback,
        ):
            try:
                writeback = DataHubWritebackCoordinator().apply(
                    plan,
                    approval,
                    mes_receipt,
                )
                st.session_state[f"writeback-{incident_id}"] = writeback
                st.success("DataHub write-back completed.")
            except Exception as exc:
                st.error(f"DataHub write-back failed: {exc}")

    writeback = st.session_state.get(f"writeback-{incident_id}")
    if writeback:
        st.subheader("DataHub governed write-back")
        _render_writeback_receipt(writeback)
        with st.expander("Inspect complete DataHub receipt"):
            st.json(asdict(writeback))
        st.link_button("Open DataHub", os.getenv("DATAHUB_UI_URL", "http://localhost:9002"))


if __name__ == "__main__":
    main()
