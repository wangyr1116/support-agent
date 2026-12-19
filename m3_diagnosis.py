"""Agent 与固定 Workflow 共用的诊断结构和安全枚举。"""

from __future__ import annotations

import json
from typing import Any

ALLOWED_ACTIONS = {
    "query_only",
    "execute_replay",
    "blocked",
    "request_more_info",
    "manual_handoff",
}

ALLOWED_REPLAY_CASES = {
    "amount_exceeded_corrected",
    "unknown_result_replay",
    "idempotency_conflict_query",
}

ROOT_CAUSES = {
    "amount_exceeded",
    "idempotency_conflict",
    "unknown_result",
    "already_succeeded",
    "order_not_refundable",
    "insufficient_evidence",
    "tool_failure",
    "other",
}


def extract_json_object(text: str | None) -> dict[str, Any] | None:
    if not text:
        return None
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:].strip()
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else None
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if 0 <= start < end:
            try:
                value = json.loads(text[start:end + 1])
                return value if isinstance(value, dict) else None
            except json.JSONDecodeError:
                return None
    return None


def normalize_diagnosis(
    raw: dict[str, Any] | None,
    *,
    fallback_root_cause: str = "other",
    fallback_summary: str = "诊断信息不足，需要人工继续核查。",
    evidence_refs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    raw = raw or {}
    root_cause = raw.get("root_cause") or fallback_root_cause
    if not isinstance(root_cause, str) or root_cause not in ROOT_CAUSES:
        root_cause = "other"

    action = raw.get("recommended_action") or raw.get("next_action_type") or "manual_handoff"
    if not isinstance(action, str) or action not in ALLOWED_ACTIONS:
        action = "manual_handoff"

    replay_case = raw.get("replay_case")
    if not isinstance(replay_case, str) or replay_case not in ALLOWED_REPLAY_CASES:
        replay_case = None

    evidence = raw.get("evidence")
    if not isinstance(evidence, list):
        evidence = [str(evidence)] if evidence else []
    evidence = [str(item)[:500] for item in evidence if item]

    refs = raw.get("evidence_refs") if isinstance(raw.get("evidence_refs"), list) else []
    if evidence_refs:
        refs.extend(evidence_refs)

    sufficient = raw.get("evidence_sufficient") is True
    needs_user_info = raw.get("needs_user_info") is True
    if action in {"request_more_info", "manual_handoff"}:
        # 动作本身表达了证据不足，避免模型自相矛盾地声称证据充分。
        sufficient = False
        needs_user_info = True

    return {
        "root_cause": root_cause,
        "summary": str(raw.get("summary") or raw.get("diagnosis") or fallback_summary)[:3000],
        "evidence": evidence[:20],
        "evidence_refs": refs[:30],
        "evidence_sufficient": sufficient,
        "needs_user_info": needs_user_info,
        "next_action": str(raw.get("next_action") or "")[:1000],
        "recommended_action": action,
        "replay_recommended": raw.get("replay_recommended") is True and replay_case is not None,
        "replay_case": replay_case,
        "citations": raw.get("citations") if isinstance(raw.get("citations"), list) else [],
    }


def insufficient_diagnosis(summary: str, *, missing: list[str] | None = None) -> dict[str, Any]:
    return normalize_diagnosis(
        {
            "root_cause": "insufficient_evidence",
            "summary": summary,
            "evidence_sufficient": False,
            "needs_user_info": True,
            "recommended_action": "request_more_info",
            "next_action": "请补充订单号、退款号、幂等键、请求编号或更完整的报错时间。",
            "missing_fields": missing or [],
        },
        fallback_root_cause="insufficient_evidence",
    )
