"""M2 排障决策策略。

这里不调用模型，也不允许模型自造金额/幂等键。LLM 未来可以基于同一组只读工具
生成解释，但“是否允许写复测、使用哪个固定 case”由本策略和门户接口共同约束。
"""

from __future__ import annotations

from typing import Any

ERROR_TO_CASE = {
    "REFUND_AMOUNT_EXCEEDED": {
        "action": "execute_replay",
        "case_type": "amount_exceeded_corrected",
        "summary": "退款金额超过订单当前可退余额。",
        "write_allowed": True,
        "write_boundary": "只能在门户创建的隔离测试订单上使用证据中的可退金额复测。",
    },
    "IDEMPOTENCY_KEY_CONFLICT": {
        "action": "block",
        "case_type": "idempotency_conflict_query",
        "summary": "同一个幂等键对应了不同退款参数。",
        "write_allowed": False,
        "write_boundary": "只能查询原退款；禁止更换幂等键发起新退款。",
    },
    "REFUND_RESULT_UNKNOWN": {
        "action": "execute_replay",
        "case_type": "unknown_result_replay",
        "summary": "退款可能已提交，但调用方没有收到确定响应。",
        "write_allowed": True,
        "write_boundary": "只能使用原幂等键、原订单、原金额和原币种重放。",
    },
}

DEFAULT_PLAN = {
    "action": "manual_required",
    "case_type": None,
    "summary": "当前错误没有配置可自动执行的写复测，需要人工确认。",
    "write_allowed": False,
    "write_boundary": "Agent 不能自行构造退款写请求。",
}


def build_search_question(failure: dict[str, Any]) -> str:
    code = failure.get("error_code") or "UNKNOWN_ERROR"
    summary = failure.get("error_summary") or ""
    context = failure.get("business_context") or {}
    order_no = context.get("order_no") or ""
    return f"退款接口 {code} {summary} 订单 {order_no} 幂等 重试 排障手册".strip()


def diagnose(
    failure: dict[str, Any],
    *,
    order: dict[str, Any] | None = None,
    refunds: list[dict[str, Any]] | None = None,
    rag: dict[str, Any] | None = None,
) -> dict[str, Any]:
    error_code = failure.get("error_code") or "UNKNOWN_ERROR"
    template = ERROR_TO_CASE.get(error_code, DEFAULT_PLAN)
    context = failure.get("business_context") or {}

    root_cause = template["summary"]
    current_available = None
    if order:
        current_available = order.get("available_refund_amount_minor")
        if error_code == "REFUND_AMOUNT_EXCEEDED" and current_available is not None:
            root_cause = (
                f"申请退款 {context.get('requested_amount_minor')} 分，"
                f"订单当前最多可退 {current_available} 分；"
                "超额事务已回滚，累计退款金额未增加。"
            )

    if error_code == "IDEMPOTENCY_KEY_CONFLICT":
        existing = context.get("existing_refund_id")
        root_cause = (
            "幂等键已绑定另一组规范化请求参数；"
            + (f"原退款单为 {existing}。" if existing else "需先查回原请求。")
            + "更换金额后不能复用同一个键。"
        )

    if error_code == "REFUND_RESULT_UNKNOWN":
        root_cause = (
            "响应丢失不等于退款未提交。应先按原幂等键查询；"
            "只有使用相同参数重放时，门户才会返回原退款结果而不重复退款。"
        )

    citations = []
    if rag and rag.get("ok"):
        payload = rag.get("data") or {}
        for item in (payload.get("results") or [])[:4]:
            citations.append({
                "source": item.get("source"),
                "chunk_id": item.get("chunk_id"),
                "text": (item.get("chunk") or item.get("text") or "")[:500],
            })

    return {
        "error_code": error_code,
        "root_cause": root_cause,
        "action": template["action"],
        "case_type": template["case_type"],
        "write_allowed": template["write_allowed"],
        "write_boundary": template["write_boundary"],
        "current_order": order,
        "refund_count": len(refunds or []),
        "citations": citations,
        "rag_ok": bool(rag and rag.get("ok")),
        "rag_error": None if rag and rag.get("ok") else (rag or {}).get("error"),
    }
