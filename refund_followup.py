"""Read-only refund clarification. Portal owns ticket and refund state."""

import json
import re
import uuid

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

import m2_store
import m3_tools

router = APIRouter()
report_resolver = None  # Installed only by the disposable demo.
ID = r"^[A-Za-z0-9_-]{1,40}$"


class Reply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    turn: str | None = Field(None, pattern=r"^[a-f0-9]{32}$")
    refund_id: str | None = Field(None, pattern=ID)
    action: str | None = Field(
        None, pattern="^(hold|resume|refresh|success|failure|timeout)$"
    )
    reselect: bool | None = Field(None, strict=True)
    confirm: bool | None = Field(None, strict=True)
    text: str | None = Field(None, min_length=1, max_length=200)


def read(name, **args):
    result = m3_tools.call_tool(name, args)
    return result.get("data") if result.get("ok") is True else None


def answer(state, message, **evidence):
    return {
        "state": state,
        "message": message,
        "evidence": evidence,
        "execute_replay": False,
    }


def handoff():
    return answer("manual_handoff", "证据缺失或归属冲突，请人工核对原工单和退款记录。")


def status(order, rid, detail):
    if (
        not isinstance(detail, dict)
        or detail.get("order_no") != order
        or detail.get("refund_id") != rid
    ):
        return handoff()
    value = detail.get("status")
    messages = {
        "succeeded": "门户记录显示退款成功。",
        "failed": "门户记录显示退款失败，请核对失败原因。",
        "processing": "仍在处理中，请等待原单更新，勿重复提交。",
        "pending": "已受理，尚无最终结果，勿重复提交。",
        "unknown": "结果未知，请核对原单和渠道对账结果，勿重复提交。",
    }
    if not isinstance(value, str) or value not in messages:
        return handoff()
    return answer(
        "diagnosis", messages[value], order_no=order, refund_id=rid, status=value
    )


def investigate(ticket_id, previous, choice):
    ticket = read("get_ticket", ticket_id=ticket_id)
    if not isinstance(ticket, dict) or ticket.get("ticket_id") != ticket_id:
        return handoff()
    order = ticket.get("order_no")
    if not isinstance(order, str) or not re.fullmatch(ID, order):
        return answer("manual_handoff", "缺少有效订单号，请向商家确认订单号后重新查询。")
    rid = ticket.get("refund_id")
    kind = ticket.get("ticket_kind")
    if previous and (
        previous["order_no"] != order
        or kind != "user_report"
        or choice not in previous["candidates"]
    ):
        return handoff()
    if rid is not None and (
        not isinstance(rid, str)
        or not re.fullmatch(ID, rid)
        or (choice and rid != choice)
    ):
        return handoff()
    link = None
    if kind == "user_report" and order.startswith("PAY-") and report_resolver:
        link = report_resolver(ticket_id, previous, choice)
        if link.get("conflict") or link.get("order") != order:
            return handoff()
        rid = link.get("refund_id")
        if not rid:
            rows = link["rows"]
            if not rows:
                return answer("manual_handoff","该订单下没有退款申请，请向商家核对原订单和申请时间。")
            return answer("ask","请按退款尾号、时间和金额核对，确认后再调查。",
                          order_no=order, candidates=[r["refund_id"] for r in rows],
                          details=rows, revision=link["revision"], message_id=link["message"])
        ticket["async_refund_evidence"] = link["evidence"]
        kind = "async_refund"
    if kind == "async_refund":
        ev = ticket.get("async_refund_evidence")
        if (
            not rid
            or not isinstance(ev, dict)
            or not isinstance(ev.get("order"), dict)
            or ev["order"].get("order_no") != order
        ):
            return handoff()
        result = status(order, rid, ev.get("refund"))
        if result["state"] == "diagnosis":
            if link:
                result["evidence"].update(revision=link["revision"],message_id=link["message"])
                result["can_reselect"] = link["editable"]
            refund = ev["refund"]
            result["snapshot"] = {
                "job_rows": [
                    {
                        k: j.get(k)
                        for k in (
                            "job_id",
                            "job_type",
                            "status",
                            "attempts",
                            "last_error_code",
                        )
                    }
                    for j in ev.get("jobs") or []
                    if isinstance(j, dict)
                ],
                "channel_rows": [
                    {
                        k: j.get(k)
                        for k in (
                            "direction",
                            "http_status",
                            "created_at",
                            "error_code",
                        )
                    }
                    for j in ev.get("attempts") or []
                    if isinstance(j, dict)
                ],
                "amount": refund.get("amount_minor"),
                "currency": refund.get("currency"),
                "reserved": ev["order"].get("reserved_amount_minor"),
                "settled": ev["order"].get("settled_amount_minor"),
                "attempts": len(ev.get("attempts") or []),
                "queries": refund.get("query_count"),
                "jobs": [
                    j.get("status")
                    for j in (ev.get("jobs") or [])
                    if isinstance(j, dict)
                ],
            }
        return result
    if kind != "user_report":
        return handoff()
    history = read("query_order_refunds", order_no=order)
    if not isinstance(history, list):
        return answer("manual_handoff", "未能读取该订单的退款记录，请核对订单号后重查。")
    if not history:
        return answer("manual_handoff", "该订单下没有退款申请，请向商家核对原订单和申请时间。")
    ids = []
    for item in history:
        if not isinstance(item, dict) or item.get("order_no") != order:
            return handoff()
        candidate = item.get("refund_id")
        if (
            not isinstance(candidate, str)
            or not re.fullmatch(ID, candidate)
            or candidate in ids
        ):
            return handoff()
        ids.append(candidate)
    if not rid and not choice and len(ids) == 1:
        rid = ids[0]
    if not rid and not choice:
        return answer(
            "ask",
            "同一订单有多笔退款。请核对商家提供的尾号或申请时间，再选择对应退款。",
            order_no=order,
            candidates=ids,
        )
    target = rid or choice
    if target not in ids:
        return answer("manual_handoff", "该退款号不在这笔订单的退款列表里。请核对原始凭证，避免串单。")
    detail = read("query_refund_by_id", refund_id=target)
    if not isinstance(detail, dict):
        return handoff()
    for key in ("request_id", "idempotency_key"):
        if ticket.get(key) and ticket[key] != detail.get(
            "source_request_id" if key == "request_id" else key
        ):
            return answer("manual_handoff", "退款记录与工单的请求标识不一致，请核对首次请求与重试记录。")
    observed = next(item for item in history if item["refund_id"] == target)
    if observed.get("status") in ("succeeded", "failed") and observed[
        "status"
    ] != detail.get("status"):
        return handoff()
    return status(order, target, detail)


def explicit_choice(text, candidates):
    text = text.strip().rstrip("。！")
    if text in candidates:
        return text
    match = re.fullmatch(
        r"(?:请|帮我|请帮我)?(?:查一下|查|看一下|看)?(?:列表|清单)(?:里|中)?的?第([1-9][0-9]*|[一二三四五六七八九])(?:项|条|笔)",
        text,
    )
    if not match:
        return None
    numeral = match[1]
    index = (
        int(numeral) if numeral.isdecimal() else "〇一二三四五六七八九".index(numeral)
    )
    return candidates[index - 1] if index <= len(candidates) else None


def report_position(text, rows):
    """Use explicit clues only. Results always require confirmation."""
    from decimal import Decimal
    if not rows or re.search(r"不是|不要|不确定|可能|左右|大概|或者|上周|昨天|上月|之前|[?？]", text):
        return None
    tail = re.findall(r"尾号(?:是|为)?\s*([a-zA-Z0-9]{4,12})(?![a-zA-Z0-9])", text)
    amounts = re.findall(r"(?<![\d.])([0-9]{1,8}(?:\.[0-9]{1,2})?)\s*(?:元|块)", text)
    recent = "最新" in text or "最近" in text
    earliest = "最早" in text
    if len(tail)>1 or len(amounts)>1 or (earliest and recent):
        return None
    if "尾号" in text and not tail:
        return None
    if not (tail or amounts or earliest or recent):
        return None
    hits = [i for i,r in enumerate(rows,1)
            if (not tail or r["refund_id"].lower().endswith(tail[0].lower()))
            and (not amounts or r["amount_minor"]==int(Decimal(amounts[0])*100))
            and (not recent or i==1) and (not earliest or i==len(rows))]
    return hits[0] if len(hits)==1 else None


def candidate_position(text, count):
    text = text.strip().rstrip("。！")
    if text in ("最新的", "最新那笔", "最新一笔", "最近那笔", "第一行", "最上面那笔"):
        return 1
    if text in ("最后一个", "最后一笔", "最下面那笔", "最早那笔"):
        return count
    match = re.fullmatch(
        r"(?:帮我|请)?(?:查一下|查|看看|选|看)?第?([1-9][0-9]*|[一二两三四五六七八九])(?:个|笔|条|项|号)?(?:吧|的)?",
        text,
    )
    if match:
        n = match[1].replace("两", "二")
        return int(n) if n.isdecimal() else "〇一二三四五六七八九".index(n)


def simulate(snapshot, action):
    # One isolated refund. No database updates or channel requests.
    amount = snapshot["amount"]
    reserved = snapshot["reserved"]
    settled = snapshot["settled"]
    if (
        not all(type(v) is int and v >= 0 for v in (amount, reserved, settled))
        or not amount
        or reserved < amount
    ):
        return {"passed": False, "reason": "预占或金额证据不足，停止模拟，请人工核账。"}
    balances = [reserved, settled]
    state = "unknown"

    def deliver():
        nonlocal state
        if state != "unknown" or action == "timeout":
            return
        balances[0] -= amount
        if action == "success":
            balances[1] += amount
        state = {"success": "succeeded", "failure": "failed"}[action]

    deliver()
    first = balances.copy()
    deliver()
    expected = {
        "success": [reserved - amount, settled + amount],
        "failure": [reserved - amount, settled],
        "timeout": [reserved, settled],
    }[action]
    return dict(
        passed=first == balances == expected,
        status=state,
        reserved=balances[0],
        settled=balances[1],
        repeat_safe=balances == first,
    )


def review(ticket_id, result, action, previous, db):
    evidence = result["evidence"]
    if action and (
        "snapshot" not in result
        or any(previous.get(k) != evidence.get(k) for k in ("order_no", "refund_id", "revision", "message_id"))
    ):
        return handoff()
    if "snapshot" not in result:
        return result
    rid = evidence["refund_id"]
    pending = evidence["status"] in ("unknown", "processing", "pending")
    db.execute(
        "CREATE TABLE IF NOT EXISTS followup_holds(ticket TEXT PRIMARY KEY,refund TEXT,reason TEXT,condition TEXT)"
    )
    if not pending:
        db.execute(
            "DELETE FROM followup_holds WHERE ticket=? AND refund=?",
            (ticket_id, rid),
        )
    elif action == "resume":
        if (
            db.execute(
                "DELETE FROM followup_holds WHERE ticket=? AND refund=?",
                (ticket_id, rid),
            ).rowcount
            != 1
        ):
            raise HTTPException(409, "没有可恢复的跟进记录")
    elif action == "hold":
        db.execute(
            "INSERT OR REPLACE INTO followup_holds VALUES (?,?,?,?)",
            (
                ticket_id,
                rid,
                "原退款尚无最终结果，暂停结案。",
                "收到渠道回调或完成对账后，重新查询原单。",
            ),
        )
    hold = db.execute(
        "SELECT reason,condition FROM followup_holds WHERE ticket=? AND refund=?",
        (ticket_id, rid),
    ).fetchone()
    result["hold"] = dict(hold) if hold else None
    if pending and action in ("success", "failure", "timeout"):
        result["simulation"] = simulate(result["snapshot"], action)
    result["draft"] = (
        "您好，已查到这笔退款申请，目前还没有最终结果。请先不要重复申请，待渠道回调或对账结果更新后再核实进度。"
        if pending
        else "您好，" + result["message"]
    )
    return result


@router.post("/tickets/{ticket_id}/followup")
def followup(ticket_id: str, payload: Reply, request: Request):
    plans = getattr(request.app.state, "refund_plans", None)
    if plans and payload.action in ("timeout", "success", "failure"):
        raise HTTPException(409, "请使用隔离复测入口")

    def respond(result, token):
        data = dict(result, turn=token, ticket_id=ticket_id)
        actions = getattr(request.app.state, "ticket_actions", None)
        if actions:
            data["actions"] = actions(ticket_id, result)
        if plans:
            data["plans"] = plans(result)
            registry = getattr(request.app.state, "business_actions", None)
            if registry:
                data["operations"] = registry(ticket_id, result, data["plans"])
        return {"ok": True, "data": data}

    replies = sum(
        x is not None
        for x in (payload.text, payload.refund_id, payload.confirm, payload.action, payload.reselect)
    )
    if not re.fullmatch(ID, ticket_id) or replies != int(bool(payload.turn)):
        raise HTTPException(422, "续查需同时提交追问标识与一种回复")
    previous = None
    with m2_store.db() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS refund_followups(
            turn TEXT PRIMARY KEY,ticket TEXT NOT NULL,parent TEXT UNIQUE,
            result TEXT NOT NULL,created INTEGER DEFAULT (unixepoch()))""")
        if payload.turn:
            row = db.execute(
                """SELECT result FROM refund_followups WHERE turn=? AND ticket=?
                AND created>unixepoch()-1800 AND NOT EXISTS
                (SELECT 1 FROM refund_followups WHERE parent=?)""",
                (payload.turn, ticket_id, payload.turn),
            ).fetchone()
            if not row or (prior := json.loads(row["result"]))["state"] not in (
                "ask",
                "confirm",
                "diagnosis",
            ):
                raise HTTPException(409, "追问不存在、已处理或已过期")
            if bool(payload.action or payload.reselect) != (prior["state"] == "diagnosis") or (
                payload.action and "snapshot" not in prior
            ):
                raise HTTPException(409, "当前步骤不支持此操作")
            previous = prior["evidence"]
    result = None
    choice = payload.refund_id
    if payload.reselect is not None:
        if not payload.reselect or not report_resolver or not prior.get("can_reselect"):
            raise HTTPException(409, "当前工单不能重新选择")
        report_resolver(ticket_id,previous,clear=True)
        result = investigate(ticket_id,None,None)
    elif payload.action:
        result = investigate(ticket_id, None, None)
    elif previous and prior["state"] == "confirm":
        if payload.confirm is None:
            raise HTTPException(422, "请明确确认或拒绝候选")
        choice = prior["suggested_id"]
        if not payload.confirm:
            result = answer("ask", "已取消选择，请提供退款编号或列表位置。", **previous)
    elif payload.confirm is not None:
        raise HTTPException(409, "当前没有待确认的候选")
    elif payload.text:
        ids = previous["candidates"]
        choice = explicit_choice(payload.text, ids)
        if not choice:
            router = getattr(request.app.state, "report_suggest", None)
            source = None
            if router and previous.get("details") and "revision" in previous:
                index, source = router(payload.text, previous["details"])
            else:
                suggest = getattr(request.app.state, "refund_suggest", None)
                try:
                    index = candidate_position(payload.text, len(ids)) or report_position(payload.text, previous.get("details")) or (
                        suggest(payload.text, len(ids)) if suggest else None
                    )
                except Exception:
                    index = None
            if type(index) is not int or not 1 <= index <= len(ids):
                return respond(
                    dict(prior, message={
                        "offline": "当前为规则模式，请提供退款尾号或直接选择。",
                        "unavailable": "Agent 暂时不可用，请核对尾号或直接选择。",
                    }.get(source, "还不能唯一定位，请核对退款尾号或选择列表中的一笔。")),
                    payload.turn,
                )
            rid = ids[index - 1]
            result = answer(
                "confirm",
                f"列表按从新到旧排列。要查的是第{index}项退款 {rid} 吗？",
                **previous,
            )
            result.update(suggested_id=rid, position=index)
            if source:
                result["suggestion_source"] = source
    if result is None and previous and "revision" in previous and choice and prior["state"]=="ask":
        if choice not in previous["candidates"]:
            raise HTTPException(409,"请核对候选记录")
        result = answer("confirm",f"请确认要调查的退款编号 {choice}。",**previous)
        result.update(suggested_id=choice,position=previous["candidates"].index(choice)+1)
    if result is None:
        result = investigate(ticket_id, previous, choice)
    token = uuid.uuid4().hex
    with m2_store.db() as db:
        result = review(ticket_id, result, payload.action, previous, db)
        inserted = db.execute(
            """INSERT INTO refund_followups(turn,ticket,parent,result)
            VALUES(?,?,?,?) ON CONFLICT(parent) DO NOTHING""",
            (token, ticket_id, payload.turn, json.dumps(result, ensure_ascii=False)),
        )
        if inserted.rowcount != 1:
            raise HTTPException(409, "已处理此追问")
    return respond(result, token)
