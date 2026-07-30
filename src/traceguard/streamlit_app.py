"""Minimal judge-facing TraceGuard demo UI."""

from __future__ import annotations

import os
from dataclasses import asdict
from pathlib import Path

import streamlit as st

from traceguard.benchmark import BenchmarkEvaluator, TimeOnlyRunner, run_from_containment_plan
from traceguard.containment import INCIDENTS
from traceguard.governance import GovernedContainmentService, plan_fingerprint
from traceguard.writeback import DataHubWritebackCoordinator

DATABASE_PATH = Path(os.getenv("TRACEGUARD_DATABASE", "work/traceguard.duckdb"))
GROUND_TRUTH_PATH = Path(
    os.getenv("TRACEGUARD_GROUND_TRUTH", "examples/incident-ground-truth.json")
)


def _service() -> GovernedContainmentService:
    if "governed_service" not in st.session_state:
        st.session_state.governed_service = GovernedContainmentService(DATABASE_PATH)
    return st.session_state.governed_service


def _metric_table(incident, plan):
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
        </style>
        """,
        unsafe_allow_html=True,
    )
    st.title("TraceGuard — Governed AI Quality Containment")
    st.caption(
        "DataHub lineage turns a silent model failure into the minimum safe physical "
        "containment plan."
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
    incident = INCIDENTS[incident_id]
    service = _service()
    plan = service.plan(incident)
    fingerprint = plan_fingerprint(plan)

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

    st.subheader("Why DataHub changes the answer")
    if incident_id == "INC-MODEL-001":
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
        st.markdown(
            "DataHub lineage identifies the camera and calibration path. Three LOTs produced in "
            "the same time window used another camera and are excluded before containment."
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
    st.caption(
        "This table validates the deterministic plan and timestamp baseline. "
        "The final three-condition agent table is generated only by measured LLM runs. "
        "Scripted test backends are marked TEST_ONLY and are never published as benchmark evidence."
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
        st.subheader("Mock MES receipt")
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
        st.json(asdict(writeback))
        st.link_button("Open DataHub", os.getenv("DATAHUB_UI_URL", "http://localhost:9002"))


if __name__ == "__main__":
    main()
