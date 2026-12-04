from fastapi import FastAPI
from pydantic import BaseModel
from pathlib import Path
from fastapi.responses import FileResponse
from agent import run_agent
from uuid import uuid4
from task_workflow import resume_task, start_task
from task_store import (
    list_ticket_tasks,
    load_checkpoint,
    load_search_result,
    request_ticket_retest,
    resolve_ticket_task,
    save_ticket_advice,
    save_ticket_detail,
    save_ticket_retest,
)
from task_advice import generate_advice
app = FastAPI(title="Support Agent")


class QueryRequest(BaseModel):
    question: str
class TicketTaskRequest(BaseModel):
    ticket_id: str
class TicketDetailRequest(BaseModel):
    detail: str


class TicketRetestRequest(BaseModel):
    observation: str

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

@app.get("/")
def home():
    page = Path(__file__).resolve().parent / "static" / "index.html"
    return FileResponse(page)
