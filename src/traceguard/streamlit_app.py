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
    return [
        asdict(evaluator.evaluate(engine_run)),
        asdict(evaluator.evaluate(time_run)),
    ]


def main() -> None:
    st.set_page_config(page_title="TraceGuard", page_icon="🛡️", layout="wide")
    st.title("TraceGuard")
    st.caption("Governed AI quality containment · synthetic factory demo")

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

    columns = st.columns(5)
    columns[0].metric("Exposed LOTs", plan.summary.exposed_lot_count)
    columns[1].metric("Action LOTs", plan.summary.action_lot_count)
    columns[2].metric("Action units", plan.summary.action_unit_count)
    columns[3].metric("RED recalls", plan.summary.red_lot_count)
    columns[4].metric("AMBER reinspections", plan.summary.amber_lot_count)

    st.info(
        f"Minimum safe scope: {plan.summary.action_lot_count} of "
        f"{plan.summary.exposed_lot_count} exposed LOTs, "
        f"{plan.summary.action_unit_count} of {plan.summary.exposed_unit_count} exposed units."
    )

    actionable = [
        asdict(decision)
        for decision in plan.decisions
        if decision.exposure_status != "NOT_EXPOSED"
    ]
    st.subheader("Exposure and containment evidence")
    st.dataframe(
        actionable,
        use_container_width=True,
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
    st.dataframe(_metric_table(incident, plan), use_container_width=True, hide_index=True)
    st.caption(
        "The final three-condition table is generated only by measured LLM runs. "
        "Scripted test backends are marked TEST_ONLY and are never published as benchmark evidence."
    )

    st.subheader("Human approval")
    st.code(fingerprint, language=None)
    approval_result_key = f"approval-result-{incident_id}"
    with st.form(f"approval-form-{incident_id}"):
        approver = st.text_input("Approver", placeholder="judge@example.test")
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
