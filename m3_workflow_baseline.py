"""M3 固定 Workflow 基线。

它不是“故意少查工具”的弱基线：与动态 Agent 使用相同的 m3_tools 只读能力和
RAG 知识库，只是查询顺序由确定性代码安排。模型不参与选择工具，也不能改变写边界。
"""

from __future__ import annotations

import time
from typing import Any

import m3_tools
from m3_diagnosis import insufficient_diagnosis, normalize_diagnosis
from m3_identifiers import ticket_identifiers

UNKNOWN_CODES = {"REFUND_RESULT_UNKNOWN", "GATEWAY_TIMEOUT", "UPSTREAM_TIMEOUT", "REFUND_TIMEOUT"}


def _call(trace: list[dict[str, Any]], name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    result = m3_tools.call_tool(name, arguments)
    trace.append(
        {
            "tool": name,
            "arguments": arguments,
            "ok": bool(result.get("ok")),
            "result": result,
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            "failure_reason": None if result.get("ok") else result.get("error"),
        }
    )
    return result


def _data(result: dict[str, Any]) -> Any:
    return result.get("data") if result.get("ok") else None


def _error_code(result: dict[str, Any]) -> str | None:
    if result.get("ok"):
        return None
    error = result.get("error")
    if isinstance(error, dict):
        return error.get("error_code")
    return result.get("error_code")


def _classify(
    *,
    ticket: dict[str, Any],
    failure: dict[str, Any] | None,
    order: dict[str, Any] | None,
    refunds: list[dict[str, Any]],
    refund: dict[str, Any] | None,
    idempotent_refund: dict[str, Any] | None,
    citations: list[dict[str, Any]],
) -> dict[str, Any]:
    code = (failure or {}).get("error_code")
    context = ((failure or {}).get("business_context") or {}) if failure else {}
    effective_refund = refund or idempotent_refund
    evidence_refs: list[dict[str, Any]] = []

    if failure:
        evidence_refs.append(
            {
                "type": "request_failure",
                "request_id": failure.get("request_id"),
                "error_code": code,
            }
        )
    if order:
        evidence_refs.append({"type": "order", "order_no": order.get("order_no"), "status": order.get("status")})
    if refunds:
        evidence_refs.append({"type": "refund_history", "count": len(refunds)})
    if effective_refund:
        evidence_refs.append(
            {
                "type": "refund",
                "refund_id": effective_refund.get("refund_id"),
                "status": effective_refund.get("status"),
                "idempotency_key": effective_refund.get("idempotency_key"),
            }
        )

    citation_ids = [
        {"source": item.get("source"), "chunk_id": item.get("chunk_id")}
        for item in citations
        if isinstance(item, dict)
    ][:4]

    # 冲突场景的原退款可以属于其他订单；这正是幂等键冲突的证据。
    # 其他场景必须先确认订单和退款标识一致，才能归因或建议复测。
    if code not in {"IDEMPOTENCY_CONFLICT", "IDEMPOTENCY_KEY_CONFLICT"}:
        order_numbers = {
            value for value in (
                ticket_identifiers(ticket).get("order_no"), context.get("order_no"),
                (order or {}).get("order_no"), (refund or {}).get("order_no"),
                (idempotent_refund or {}).get("order_no"),
            ) if value
        }
        refund_ids = {
            value for value in (
                (refund or {}).get("refund_id"), (idempotent_refund or {}).get("refund_id"),
            ) if value
        }
        if len(order_numbers) > 1 or len(refund_ids) > 1:
            return insufficient_diagnosis(
                "订单号与退款记录归属不一致，或多个标识指向不同退款；需核对原请求，禁止关联为同一笔退款或执行复测。",
                missing=["一致的订单号、退款号和幂等键"],
            )

    if code == "REFUND_AMOUNT_EXCEEDED":
        requested = context.get("requested_amount_minor")
        available = context.get("allowed_refundable_amount_minor", context.get("available_amount_minor"))
        return normalize_diagnosis(
            {
                "root_cause": "amount_exceeded",
                "summary": (
                    f"失败证据显示本次退款金额超过当前可退余额"
                    f"（申请 {requested} 分，可退 {available} 分）。"
                    "应按服务端重新计算的可退金额走隔离修正复测，不能由模型自行指定金额。"
                ),
                "evidence": [failure.get("error_summary"), context, order, refunds],
                "evidence_refs": evidence_refs,
                "evidence_sufficient": True,
                "needs_user_info": False,
                "next_action": "使用预定义 amount_exceeded_corrected case 执行隔离复测。",
                "recommended_action": "execute_replay",
                "replay_recommended": True,
                "replay_case": "amount_exceeded_corrected",
                "citations": citation_ids,
            }
        )

    if code in {"IDEMPOTENCY_CONFLICT", "IDEMPOTENCY_KEY_CONFLICT"}:
        return normalize_diagnosis(
            {
                "root_cause": "idempotency_conflict",
                "summary": "相同幂等键对应了不同请求参数，门户拒绝重复提交；应查询原退款结果，不能更换幂等键重试。",
                "evidence": [failure.get("error_summary"), context, effective_refund],
                "evidence_refs": evidence_refs,
                "evidence_sufficient": True,
                "next_action": "执行幂等冲突查询型受控 case，并向接入方返回原请求/退款核对结论。",
                "recommended_action": "execute_replay",
                "replay_recommended": True,
                "replay_case": "idempotency_conflict_query",
                "citations": citation_ids,
            }
        )

    description = ticket.get("description") or ""
    unknown_text = any(word in description for word in ("超时", "未知", "不确定是否", "重复请求"))
    if code in UNKNOWN_CODES or (code is None and unknown_text and effective_refund is None and failure is not None):
        can_replay = bool(
            code == "REFUND_RESULT_UNKNOWN"
            and failure and failure.get("request_id")
            and idempotent_refund
            and all(context.get(key) is not None for key in (
                "idempotency_key", "order_no", "requested_amount_minor", "currency",
            ))
            and context["idempotency_key"] == idempotent_refund.get("idempotency_key")
            and context["order_no"] == idempotent_refund.get("order_no")
            and context["requested_amount_minor"] == idempotent_refund.get("amount_minor")
            and context["currency"] == idempotent_refund.get("currency")
            and idempotent_refund.get("status") in {"succeeded", "success", "refunded"}
            and (context.get("existing_refund_id") is None
                 or context["existing_refund_id"] == idempotent_refund.get("refund_id"))
        )
        return normalize_diagnosis(
            {
                "root_cause": "unknown_result",
                "summary": "请求可能已到达退款服务但响应丢失或超时，不能直接按新请求重试；应使用原参数和原幂等键查询/受控复测。",
                "evidence": [failure.get("error_summary") if failure else None, context, effective_refund],
                "evidence_refs": evidence_refs,
                "evidence_sufficient": can_replay,
                "needs_user_info": not can_replay,
                "next_action": "原退款与请求证据一致，可使用原键和原参数重放。" if can_replay else "未满足安全重放条件，需人工核对原退款及请求证据，禁止更换新键重试。",
                "recommended_action": "execute_replay" if can_replay else "manual_handoff",
                "replay_recommended": can_replay,
                "replay_case": "unknown_result_replay" if can_replay else None,
                "citations": citation_ids,
            }
        )

    if effective_refund and effective_refund.get("status") in {"succeeded", "success", "refunded"}:
        return normalize_diagnosis(
            {
                "root_cause": "already_succeeded",
                "summary": f"按标识查询到退款 {effective_refund.get('refund_id')} 已成功，用户看到的超时/失败可能是响应延迟或重复查询造成的不确定。",
                "evidence": [effective_refund, refunds],
                "evidence_refs": evidence_refs,
                "evidence_sufficient": True,
                "next_action": "向接入方同步已有退款单和状态，不发起新退款。",
                "recommended_action": "query_only",
                "replay_recommended": False,
                "citations": citation_ids,
            }
        )

    if order and order.get("status") in {"closed", "refunded"}:
        return normalize_diagnosis(
            {
                "root_cause": "order_not_refundable",
                "summary": f"订单当前状态为 {order.get('status')}，不满足继续退款条件；需要人工核对是否已全额退款或订单已关闭。",
                "evidence": [order, refunds],
                "evidence_refs": evidence_refs,
                "evidence_sufficient": True,
                "next_action": "核对订单终态和退款历史，必要时转人工财务确认。",
                "recommended_action": "blocked",
                "citations": citation_ids,
            }
        )

    if not failure and not effective_refund and (order or refunds):
        return insufficient_diagnosis(
            "已查到订单和退款历史，但缺少请求编号、退款号或幂等键，无法确认哪一笔对应用户描述的异常请求；需要补充信息后再判断是否超时、重复退款或实际成功。",
            missing=["请求编号", "退款号或幂等键", "大致请求时间"],
        )

    missing = []
    if not failure:
        missing.append("失败请求编号或幂等键")
    if not order and not effective_refund:
        missing.append("有效订单号、退款号或幂等键")
    if missing:
        return insufficient_diagnosis(
            "现有工单描述和可查询标识不足以确定退款根因，应先补充业务证据，不能由模型猜测错误码或执行退款。",
            missing=missing,
        )

    return normalize_diagnosis(
        {
            "root_cause": "other",
            "summary": "已查询基础业务数据，但未匹配确定性退款故障规则，建议人工结合完整请求日志确认。",
            "evidence": [failure, order, refunds, effective_refund],
            "evidence_refs": evidence_refs,
            "evidence_sufficient": False,
            "needs_user_info": True,
            "next_action": "转人工核查请求日志、渠道响应和退款状态。",
            "recommended_action": "manual_handoff",
            "citations": citation_ids,
        }
    )


def run_fixed_workflow(ticket_id: str) -> dict[str, Any]:
    trace: list[dict[str, Any]] = []
    ticket_result = _call(trace, "get_ticket", {"ticket_id": ticket_id})
    ticket = _data(ticket_result)
    if not ticket:
        diagnosis = normalize_diagnosis(
            None,
            fallback_root_cause="tool_failure",
            fallback_summary="工单查询失败，固定流程无法继续。",
        )
        diagnosis["recommended_action"] = "manual_handoff"
        return {"diagnosis": diagnosis, "tool_trace": trace, "request_id": None, "identifiers": {}}

    if ticket.get("ticket_kind") == "async_refund":
        evidence = ticket.get("async_refund_evidence") or {}
        refund = evidence.get("refund") or {}
        order = evidence.get("order") or {}
        mismatch = any(
            expected and actual and expected != actual
            for expected, actual in (
                (ticket.get("order_no"), refund.get("order_no")),
                (ticket.get("refund_id"), refund.get("refund_id")),
                (order.get("order_no"), refund.get("order_no")),
            )
        )
        if mismatch or not (refund.get("order_no") and refund.get("refund_id")
                            and refund.get("status") in {"pending", "processing", "unknown", "succeeded", "failed"}
                            and ticket.get("refund_id")):
            diagnosis = insufficient_diagnosis(
                "异步退款归属不一致或缺少关联证据，需人工核验原单。"
            )
            diagnosis.update(recommended_action="manual_handoff", next_action="核对工单与原退款，禁止复测。")
            return {"diagnosis": diagnosis, "tool_trace": trace, "request_id": None,
                    "identifiers": ticket_identifiers(ticket), "async_route": "verify_identity"}
        rag = _data(_call(trace, "search_refund_knowledge", {"question": "异步退款超时 结果未知 原幂等键 对账 " + str(refund.get("status", "")), "top_k": 4})) or {}
        terminal = refund.get("status") in {"succeeded", "failed"}
        summary = (f"关联退款 {refund.get('refund_id')} 当前为 {refund.get('status')}，请核对已记录的渠道请求与金额状态。" if refund else "缺少关联退款证据，需人工核查。")
        diagnosis = normalize_diagnosis({
            "root_cause": "already_succeeded" if refund.get("status") == "succeeded" else "other" if terminal else "unknown_result" if refund else "insufficient_evidence",
            "summary": summary, "evidence": [evidence], "evidence_sufficient": terminal,
            "recommended_action": "query_only" if terminal else "manual_handoff", "needs_user_info": not terminal,
            "next_action": "接入方核对终态并确认工单。" if terminal else "保留预占；由原任务及对账机制查询原退款，不执行新退款。",
            "replay_recommended": False,
            "citations": [{"source": r.get("source"), "chunk_id": r.get("chunk_id")} for r in rag.get("results", [])],
        })
        return {"diagnosis": diagnosis, "tool_trace": trace, "request_id": None,
                "identifiers": ticket_identifiers(ticket),
                "async_route": "terminal" if terminal else "await_channel"}

    identifiers = ticket_identifiers(ticket)
    request_id = identifiers.get("request_id") or ticket.get("request_id")
    idempotency_key = identifiers.get("idempotency_key")
    order_no = identifiers.get("order_no")
    refund_id = identifiers.get("refund_id")

    failure = None
    if ticket.get("request_id"):
        failure = _data(_call(trace, "get_ticket_failure", {"ticket_id": ticket_id}))
    elif request_id:
        failure = _data(_call(trace, "get_failure_by_request_id", {"request_id": request_id}))
    elif idempotency_key:
        failure = _data(_call(trace, "get_failure_by_idempotency_key", {"idempotency_key": idempotency_key}))

    if failure:
        request_id = failure.get("request_id") or request_id
        context = failure.get("business_context") or {}
        idempotency_key = idempotency_key or context.get("idempotency_key")
        order_no = order_no or context.get("order_no")
        refund_id = refund_id or context.get("refund_id")

    order = _data(_call(trace, "query_order", {"order_no": order_no})) if order_no else None
    refunds = _data(_call(trace, "query_order_refunds", {"order_no": order_no})) if order_no else []

    refund = None
    if refund_id:
        refund = _data(_call(trace, "query_refund_by_id", {"refund_id": refund_id}))

    idempotent_refund = None
    if idempotency_key:
        idempotent_refund = _data(
            _call(trace, "query_refund_by_idempotency_key", {"idempotency_key": idempotency_key})
        )
        if failure is None:
            failure = _data(
                _call(trace, "get_failure_by_idempotency_key", {"idempotency_key": idempotency_key})
            )

    # 只有退款号、幂等键或失败证据能把退款记录与本次请求关联时，才能给出确定性结论。
    # 仅有订单退款历史时，最新一笔不一定属于用户描述的超时请求，不能擅自关联。
    question = " ".join(
        str(item)
        for item in [ticket.get("description"), (failure or {}).get("error_code"), (failure or {}).get("error_summary")]
        if item
    )
    rag_result = _data(_call(trace, "search_refund_knowledge", {"question": question[:1000], "top_k": 4}))
    citations = (rag_result or {}).get("results") if isinstance(rag_result, dict) else []

    diagnosis = _classify(
        ticket=ticket,
        failure=failure,
        order=order,
        refunds=refunds or [],
        refund=refund,
        idempotent_refund=idempotent_refund,
        citations=citations or [],
    )
    if (refund_id and not refund and not idempotent_refund and not failure
            and any(t["tool"] == "query_refund_by_id" and not t["ok"] for t in trace)):
        diagnosis = insufficient_diagnosis("原退款编号查询失败，需按同一编号复核。")
        diagnosis["root_cause"] = "tool_failure"
        diagnosis["next_action"] = "按工单原退款编号重查，禁止新建退款。"
    return {
        "diagnosis": diagnosis,
        "tool_trace": trace,
        "request_id": request_id,
        "identifiers": identifiers,
        "citations": citations or [],
    }
