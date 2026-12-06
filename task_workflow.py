from time import perf_counter

from dispatcher import dispatch_tool
from task_store import load_checkpoint, save_checkpoint, save_search_result
from tools import search_docs
from diagnostics import log_event


def start_task(task_id, ticket_id):
    ticket_result = dispatch_tool("get_ticket", {"ticket_id": ticket_id})
    if not ticket_result["ok"]:
        return ticket_result

    ticket = ticket_result["data"]
    if ticket.get("category") == "request_validation" and not ticket.get("detail"):
        save_checkpoint(task_id, ticket, "waiting_for_detail")
        log_event("ticket_stage", task_id=task_id, stage="waiting_for_detail")
        return {
        "ok": True,
        "ticket": ticket,
        "status": "waiting_for_detail",
        "message": "请复现请求并提供参数校验响应中的 detail。",
    }
    save_checkpoint(task_id, ticket, "search_docs")

    return resume_task(task_id)


def resume_task(task_id):
    checkpoint = load_checkpoint(task_id)
    if checkpoint is None:
        return {"ok": False, "data": None, "error": "任务不存在"}
    if checkpoint["next_step"] == "completed":
        return {"ok": False, "data": None, "error": "任务已完成"}
    if checkpoint["next_step"] != "search_docs":
        return {"ok": False, "data": None, "error": "任务不在检索阶段"}

    title = checkpoint["ticket"].get("title")
    if not title:
        return {"ok": False, "data": None, "error": "检查点缺少工单标题"}
    started = perf_counter()
    outcome = search_for_ticket(checkpoint["ticket"], retry_once=True)
    search_result = outcome["search"]
    if search_result["ok"]:
        save_search_result(task_id, search_result["data"])
    log_event("ticket_search", task_id=task_id, ok=search_result["ok"],
              elapsed_ms=round((perf_counter() - started) * 1000, 1))
    return {**search_result, "ticket": outcome["ticket"]}


def search_for_ticket(ticket, retry_once=False):
    title = ticket["title"]
    detail = ticket.get("detail")
    question = f"{title}\n报错详情：{detail}" if detail else title
    if ticket.get("retest"):
        question += f"\n最新复测结果：{ticket['retest']}"
    deadline = perf_counter() + 3.0
    search_result = search_docs(question, timeout_seconds=2.0)
    remaining_time = deadline - perf_counter()
    if (
        retry_once
        and search_result["error"] == "资料检索请求超时"
        and remaining_time >= 0.5
    ):
        search_result = search_docs(question, timeout_seconds=min(2.0, remaining_time))
    return {"ticket": ticket, "search": search_result}
