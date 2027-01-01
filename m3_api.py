"""M3 模糊工单与 Agent/Workflow 对照 API。"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import m2_store
import refund_followup
from m3_service import run_diagnosis
from portal_client import PortalClient, PortalHTTPError

router = APIRouter(prefix="/api/m3", tags=["m3"])
router.include_router(refund_followup.router)


class FuzzyTicketRequest(BaseModel):
    description: str = Field(min_length=1, max_length=2000)
    submission_key: str | None = Field(default=None, max_length=80)
    order_no: str | None = Field(default=None, max_length=40)
    refund_id: str | None = Field(default=None, max_length=40)
    idempotency_key: str | None = Field(default=None, max_length=80)
    request_id: str | None = Field(default=None, max_length=32)


class DiagnosisRequest(BaseModel):
    mode: str = Field(default="workflow", pattern="^(workflow|agent|hybrid)$")
    task_id: str | None = Field(default=None, max_length=80)
    run_id: str | None = Field(default=None, max_length=80)
    execute_replay: bool = True


def _portal_error(exc: Exception):
    if isinstance(exc, PortalHTTPError):
        return JSONResponse(status_code=exc.status_code, content={"ok": False, "error": exc.body})
    return JSONResponse(status_code=502, content={"ok": False, "error": str(exc)})


@router.get("/tickets")
def list_tickets(status: str | None = None):
    try:
        return {"ok": True, "data": PortalClient().list_tickets(status)}
    except Exception as exc:  # noqa: BLE001
        return _portal_error(exc)


@router.post("/tickets")
def create_fuzzy_ticket(payload: FuzzyTicketRequest):
    try:
        ticket = PortalClient().create_ticket(payload.model_dump(exclude_none=True))
        return {"ok": True, "data": ticket}
    except Exception as exc:  # noqa: BLE001
        return _portal_error(exc)


@router.post("/tickets/{ticket_id}/runs")
def diagnose(ticket_id: str, payload: DiagnosisRequest):
    try:
        run = run_diagnosis(
            ticket_id,
            payload.mode,
            task_id=payload.task_id,
            run_id=payload.run_id,
            execute_replay=payload.execute_replay,
        )
        return {"ok": True, "data": run}
    except ValueError as exc:
        return JSONResponse(status_code=409, content={"ok": False, "error": str(exc)})
    except Exception as exc:  # noqa: BLE001
        return JSONResponse(status_code=500, content={"ok": False, "error": str(exc)})


@router.get("/runs/{run_id}")
def get_run(run_id: str):
    run = m2_store.get_run(run_id)
    if run is None:
        return JSONResponse(status_code=404, content={"ok": False, "error": "run 不存在"})
    return {"ok": True, "data": run}


@router.get("/tickets/{ticket_id}/runs")
def list_runs(ticket_id: str):
    return {"ok": True, "data": m2_store.list_runs(ticket_id)}
