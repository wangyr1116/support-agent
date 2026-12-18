"""M2 支持人员工作台 API。"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import m2_store
from m2_workflow import retry_callback, start_diagnosis
from portal_client import PortalClient, PortalHTTPError, PortalUnavailable

router = APIRouter(prefix="/api/m2", tags=["m2"])


class DiagnoseRequest(BaseModel):
    task_id: str | None = Field(default=None, max_length=80)
    run_id: str | None = Field(default=None, max_length=80)


def _portal_error_response(exc: Exception):
    if isinstance(exc, PortalHTTPError):
        return JSONResponse(
            status_code=exc.status_code,
            content={"ok": False, "error": exc.body},
        )
    return JSONResponse(
        status_code=502,
        content={"ok": False, "error": f"API 门户暂不可用：{exc}"},
    )


@router.get("/tickets")
def list_portal_tickets(status: str | None = None):
    try:
        tickets = PortalClient().list_tickets(status)
        return {"ok": True, "data": tickets}
    except Exception as exc:  # noqa: BLE001
        return _portal_error_response(exc)


@router.get("/tickets/{ticket_id}")
def get_portal_ticket(ticket_id: str):
    try:
        ticket = PortalClient().get_ticket(ticket_id)
        failure = PortalClient().get_failure(ticket_id)
        return {"ok": True, "data": {"ticket": ticket, "failure": failure}}
    except Exception as exc:  # noqa: BLE001
        return _portal_error_response(exc)


@router.post("/tickets/{ticket_id}/sessions")
def create_session(ticket_id: str):
    task_id = m2_store.create_session(ticket_id)
    return {"ok": True, "data": {"task_id": task_id, "ticket_id": ticket_id}}


@router.get("/tickets/{ticket_id}/sessions")
def list_sessions(ticket_id: str):
    return {"ok": True, "data": m2_store.list_sessions(ticket_id)}


@router.post("/tickets/{ticket_id}/runs")
def diagnose_ticket(ticket_id: str, payload: DiagnoseRequest | None = None):
    payload = payload or DiagnoseRequest()
    try:
        run = start_diagnosis(
            ticket_id,
            task_id=payload.task_id,
            run_id=payload.run_id,
        )
        return {"ok": True, "data": run}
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


@router.post("/runs/{run_id}/retry-callback")
def retry_run_callback(run_id: str):
    if m2_store.get_run(run_id) is None:
        return JSONResponse(status_code=404, content={"ok": False, "error": "run 不存在"})
    try:
        run = retry_callback(run_id)
        return {"ok": True, "data": run}
    except Exception as exc:  # noqa: BLE001
        return _portal_error_response(exc)
