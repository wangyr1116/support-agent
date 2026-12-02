from time import perf_counter

from dispatcher import dispatch_tool
from task_store import load_checkpoint, mark_completed, save_checkpoint
from tools import search_docs


def start_task(task_id, ticket_id):
    ticket_result = dispatch_tool("get_ticket", {"ticket_id": ticket_id})
    if not ticket_result["ok"]:
        return ticket_result

    ticket = ticket_result["data"]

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
    outcome = search_for_ticket(checkpoint["ticket"], retry_once=True)
    search_result = outcome["search"]
    if search_result["ok"]:
        mark_completed(task_id)
    return {**search_result, "ticket": outcome["ticket"]}


def search_for_ticket(ticket, retry_once=False):
    title = ticket["title"]
    deadline = perf_counter() + 3.0
    search_result = search_docs(title, timeout_seconds=2.0)
    remaining_time = deadline - perf_counter()
    if (
        retry_once
        and search_result["error"] == "资料检索请求超时"
        and remaining_time >= 0.5
    ):
        search_result = search_docs(title, timeout_seconds=min(2.0, remaining_time))

    return {"ticket": ticket, "search": search_result}
