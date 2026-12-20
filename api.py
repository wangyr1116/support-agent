import json
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from agent import run_agent, stream_agent
from uuid import uuid4
from task_workflow import resume_task, start_task
from task_store import (
    list_ticket_tasks,
    load_checkpoint,
    load_search_result,
    request_ticket_retest,
    resolve_ticket_task,
    save_request_validation_log,
    save_ticket_advice,
    save_ticket_auto_retest,
    save_ticket_detail,
    save_ticket_retest,
)
from task_advice import generate_advice
from request_evidence import (
    DEFAULT_HTTP_REPLAY_URL,
    DemoEmailRequest,
    find_request_evidence,
    retest_demo_request,
)
from diagnostics import log_event
from m2_api import router as m2_router
from m3_api import router as m3_router
from trace_context import instrument_fastapi

app = FastAPI(title="Support Agent")
instrument_fastapi(app)
app.include_router(m2_router)
app.include_router(m3_router)


class QueryRequest(BaseModel):
    question: str
class TicketTaskRequest(BaseModel):
    ticket_id: str
class TicketDetailRequest(BaseModel):
    detail: str


class RequestEvidenceRequest(BaseModel):
    request_id: str


class TicketRetestRequest(BaseModel):
    observation: str


@app.post("/demo/replay/users")
def demo_http_replay_user(payload: DemoEmailRequest):
    """Isolated HTTP replay endpoint; it validates the request but does not write a user."""
    return {
        "accepted": True,
        "email": payload.email,
        "executed_by": "isolated_local_test_endpoint",
    }


@app.post("/demo/test/users/{ticket_id}")
def demo_capture_user(ticket_id: str, payload: DemoEmailRequest):
    """Validate an input on the test service, without creating a user."""
    return demo_http_replay_user(payload)


@app.exception_handler(RequestValidationError)
async def capture_demo_validation_error(request: Request, exc: RequestValidationError):
    if request.scope.get("endpoint") is not demo_capture_user:
        return await request_validation_exception_handler(request, exc)

    request_id = uuid4().hex
    errors = [{key: error[key] for key in ("loc", "msg", "type")} for error in exc.errors()]
    detail = "; ".join(
        f"{'.'.join(map(str, error['loc']))}: {error['msg']}" for error in errors
    )
    body = exc.body if isinstance(exc.body, dict) else {}
    # Replay needs only the configured demo fields, never headers or the whole request body.
    payload = {
        key: body[key] for key in ("email", "email_address")
        if isinstance(body.get(key), str) and len(body[key]) <= 254
    }
    await run_in_threadpool(save_request_validation_log, {
        "request_id": request_id,
        "ticket_id": request.path_params["ticket_id"],
        "status_code": 422,
        "detail": detail,
        "payload": payload,
        "source": "local_validation",
    })
    return JSONResponse(
        status_code=422,
        content={"request_id": request_id, "detail": errors},
        headers={"X-Request-ID": request_id},
    )


@app.post("/ticket-tasks")
def create_ticket_task(request: TicketTaskRequest):
    task_id = uuid4().hex
    result = start_task(task_id, request.ticket_id)
    return {**result, "task_id": task_id}
@app.get("/ticket-tasks/{task_id}")
def get_ticket_task(task_id: str):
    checkpoint = load_checkpoint(task_id)
    if checkpoint is None:
        return {"ok": False, "data": None, "error": "任务不存在"}

    return {
        "ok": True,
        "error": None,
        "data": {
            "task_id": checkpoint["task_id"],
            "ticket": checkpoint["ticket"],
            "next_step": checkpoint["next_step"],
            "search": load_search_result(task_id),
        },
    }
@app.get("/ticket-tasks")
def get_ticket_tasks():
    return {"ok": True, "data": list_ticket_tasks(), "error": None}
@app.post("/ticket-tasks/{task_id}/resume")
def resume_ticket_task(task_id: str):
    return resume_task(task_id)

@app.post("/ticket-tasks/{task_id}/detail")
def submit_ticket_detail(task_id: str, request: TicketDetailRequest):
    detail = request.detail.strip()
    if not detail:
        return {"ok": False, "data": None, "error": "报错详情不能为空"}

    checkpoint = load_checkpoint(task_id)
    if checkpoint is None:
        return {"ok": False, "data": None, "error": "任务不存在"}

    if not save_ticket_detail(task_id, checkpoint["ticket"], detail):
        return {"ok": False, "data": None, "error": "任务已不在等待详情阶段"}

    return resume_task(task_id)

@app.post("/ticket-tasks/{task_id}/request-evidence")
def submit_request_evidence(task_id: str, request: RequestEvidenceRequest):
    checkpoint = load_checkpoint(task_id)
    if checkpoint is None or checkpoint["next_step"] != "waiting_for_detail":
        return {"ok": False, "data": None, "error": "任务不在等待详情阶段"}

    ticket = checkpoint["ticket"]
    evidence = find_request_evidence(request.request_id.strip(), ticket["ticket_id"])
    if evidence is None:
        return {"ok": False, "data": None, "error": "未找到此工单对应的请求日志，请手动补充报错详情"}

    source = {key: evidence[key] for key in ("request_id", "status_code")}
    source["source"] = evidence.get("source", "fixture")
    if not save_ticket_detail(task_id, {**ticket, "request_evidence": source}, evidence["detail"]):
        return {"ok": False, "data": None, "error": "任务已不在等待详情阶段"}

    return resume_task(task_id)


@app.post("/ticket-tasks/{task_id}/demo-retest")
def retest_saved_demo_request(task_id: str, mode: str = "http"):
    checkpoint = load_checkpoint(task_id)
    if checkpoint is None:
        return {"ok": False, "data": None, "error": "任务不存在"}

    ticket = checkpoint["ticket"]
    saved = ticket.get("request_evidence")
    if not saved:
        return {"ok": False, "data": None, "error": "请先查找本会话的演示请求日志"}

    evidence = find_request_evidence(saved.get("request_id"), ticket.get("ticket_id"))
    if evidence is None:
        return {"ok": False, "data": None, "error": "未找到匹配的请求日志，请手动补充复测信息"}

    if mode == "http":
        result = retest_demo_request(
            evidence,
            replay_mode="http",
            endpoint_url=DEFAULT_HTTP_REPLAY_URL,
        )
    elif mode == "local":
        result = retest_demo_request(evidence, replay_mode="local")
    else:
        return {"ok": False, "data": None, "error": "不支持的复测模式"}

    record = {"request_id": saved.get("request_id"), **result}
    if not save_ticket_auto_retest(task_id, record):
        return {"ok": False, "data": None, "error": "保存自动复测结果失败"}

    data = result.get("data") or {}
    log_event(
        "demo_retest",
        task_id=task_id,
        ok=result["ok"],
        status=data.get("status"),
        http_status=data.get("http_status"),
        validation=data.get("validation"),
    )
    return result


@app.post("/ticket-tasks/{task_id}/advice")
def create_ticket_advice(task_id: str):
    checkpoint = load_checkpoint(task_id)
    if checkpoint is None:
        return {"ok": False, "data": None, "error": "任务不存在"}

    if checkpoint["next_step"] == "resolved":
        return {"ok": False, "data": None, "error": "用户已确认解决"}
    if checkpoint["next_step"] == "waiting_for_retest":
        return {"ok": False, "data": None, "error": "请先补充复测结果"}
    search = load_search_result(task_id)
    candidates = search.get("results", []) if search else []
    if not candidates:
        return {"ok": False, "data": None, "error": "暂无候选资料，请先完成检索"}

    result = generate_advice(checkpoint["ticket"], candidates)
    if result["ok"] and not save_ticket_advice(task_id, result["data"]["advice"]):
        return {"ok": False, "data": None, "error": "保存建议失败，请重试"}
    return result


@app.post("/ticket-tasks/{task_id}/resolve")
def confirm_ticket_resolved(task_id: str):
    if load_checkpoint(task_id) is None:
        return {"ok": False, "data": None, "error": "任务不存在"}
    search = load_search_result(task_id)
    if not search or not search.get("advice") or not resolve_ticket_task(task_id):
        return {"ok": False, "data": None, "error": "请先生成建议并复测"}
    return {"ok": True, "data": {"next_step": "resolved"}, "error": None}


@app.post("/ticket-tasks/{task_id}/unresolved")
def mark_ticket_unresolved(task_id: str):
    if load_checkpoint(task_id) is None:
        return {"ok": False, "data": None, "error": "任务不存在"}
    search = load_search_result(task_id)
    if not search or not search.get("advice") or not request_ticket_retest(task_id):
        return {"ok": False, "data": None, "error": "任务不在待复测阶段"}
    return {"ok": True, "data": {"next_step": "waiting_for_retest"}, "error": None}


@app.post("/ticket-tasks/{task_id}/retest")
def submit_ticket_retest(task_id: str, request: TicketRetestRequest):
    observation = request.observation.strip()
    if not observation:
        return {"ok": False, "data": None, "error": "复测结果不能为空"}
    if load_checkpoint(task_id) is None or not save_ticket_retest(task_id, observation):
        return {"ok": False, "data": None, "error": "任务不在待补复测结果阶段"}
    return resume_task(task_id)
@app.post("/ask")
def ask(request: QueryRequest):
    result = run_agent(request.question)
    return result

@app.post("/ask/stream")
def ask_stream(request: QueryRequest):
    def events():
        for event, data in stream_agent(request.question):
            yield f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/")
def home():
    page = Path(__file__).resolve().parent / "static" / "index.html"
    return FileResponse(page)


@app.get("/m2")
def m2_home():
    page = Path(__file__).resolve().parent / "static" / "m2.html"
    return FileResponse(page)


@app.get("/m3")
def m3_home():
    page = Path(__file__).resolve().parent / "static" / "m3.html"
    return FileResponse(page)
