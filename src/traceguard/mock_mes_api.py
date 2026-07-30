"""FastAPI surface for governed human approval and simulated MES actions."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from traceguard.containment import INCIDENTS
from traceguard.governance import GovernedContainmentService, plan_fingerprint


class ApprovalInput(BaseModel):
    incident_id: str
    plan_fingerprint: str
    approver: str
    decision: Literal["APPROVED", "REJECTED"]


class ExecuteInput(BaseModel):
    incident_id: str
    approval_id: str


def create_app(database_path: Path = Path("work/traceguard.duckdb")) -> FastAPI:
    app = FastAPI(
        title="TraceGuard Mock MES",
        version="0.1.0",
        description="Synthetic-only governed containment API.",
    )
    service = GovernedContainmentService(database_path)
    app.state.traceguard_service = service

    def incident_or_404(incident_id: str):
        incident = INCIDENTS.get(incident_id)
        if incident is None:
            raise HTTPException(status_code=404, detail="Unknown incident")
        return incident

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "mode": "synthetic-only"}

    @app.get("/plans/{incident_id}")
    def get_plan(incident_id: str) -> dict:
        plan = service.plan(incident_or_404(incident_id))
        return {
            "plan": asdict(plan),
            "plan_fingerprint": plan_fingerprint(plan),
            "execution_status": "AWAITING_HUMAN_APPROVAL",
        }

    @app.post("/approvals")
    def approve(payload: ApprovalInput) -> dict:
        try:
            approval = service.decide(
                incident_or_404(payload.incident_id),
                submitted_fingerprint=payload.plan_fingerprint,
                approver=payload.approver,
                decision=payload.decision,
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return asdict(approval)

    @app.post("/execute")
    def execute(payload: ExecuteInput) -> dict:
        try:
            receipt = service.execute(
                incident_or_404(payload.incident_id),
                payload.approval_id,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return asdict(receipt)

    return app


app = create_app()


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description="Run the synthetic TraceGuard Mock MES.")
    parser.add_argument(
        "--database",
        type=Path,
        default=Path("work/traceguard.duckdb"),
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8090)
    args = parser.parse_args()
    uvicorn.run(create_app(args.database), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
