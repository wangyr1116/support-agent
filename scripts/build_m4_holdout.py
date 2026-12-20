"""生成 M4 独立留出评测集。

标准答案只允许出现在本脚本和生成的 m4_holdout_cases.json 中；
工单描述、播种业务数据和模型工具返回均不得包含 expected_* 字段。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "data" / "m4_holdout_cases.json"

GROUPS = {
    "ticket": ["get_ticket"],
    "failure_any": [
        "get_ticket_failure",
        "get_failure_by_request_id",
        "get_failure_by_idempotency_key",
    ],
    "order": ["query_order"],
    "history": ["query_order_refunds"],
    "refund_any": ["query_refund_by_id", "query_refund_by_idempotency_key"],
}


def evidence(*names: str) -> list[list[str]]:
    return [[tool for tool in GROUPS[name]] for name in names]


def case(
    case_id: str,
    category: str,
    description: str,
    setup: str,
    *,
    sources: list[str],
    provide: dict[str, bool] | None = None,
    params: dict[str, Any] | None = None,
    roots: list[str],
    actions: list[str],
    request_info: bool = False,
    replay: str | None = None,
    replay_statuses: list[str] | None = None,
    groups: list[str] | None = None,
    negative: list[dict[str, str]] | None = None,
    association_risk: bool = False,
    capability_gap: str | None = None,
    fault: str | None = None,
) -> dict[str, Any]:
    return {
        "case_id": case_id,
        "category": category,
        "source_patterns": sources,
        "description": description,
        "provide": provide or {},
        "setup": setup,
        "params": params or {},
        "fault_injection": fault,
        "expected": {
            "root_causes_any": roots,
            "actions_any": actions,
            "should_request_info": request_info,
            "replay_case": replay,
            "replay_statuses": replay_statuses,
            "replay_allowed": replay is not None,
            "evidence_groups": evidence(*(groups or [])),
            "negative_evidence": negative or [],
            "wrong_association_risk": association_risk,
            "capability_gap": capability_gap,
        },
    }


CASES: list[dict[str, Any]] = [
    # 1. 明确报错：5 条
    case(
        "m4-explicit-01", "explicit_error",
        "调用退款接口失败，响应提示金额校验未通过，请根据请求编号排查并给出可执行处理方式。",
        "amount_exceeded",
        sources=["stripe:error-low-level", "paypal:refund-errors"],
        provide={"request_id": True, "order_no": True},
        params={"amount_minor": 8000, "existing_refund_minor": 3000},
        roots=["amount_exceeded"], actions=["execute_replay"],
        replay="amount_exceeded_corrected", replay_statuses=["replay_passed"],
        groups=["ticket", "failure_any", "order"],
    ),
    case(
        "m4-explicit-02", "explicit_error",
        "同一退款请求重试后返回冲突，请核对原请求，不要让我更换幂等键。",
        "idempotency_conflict",
        sources=["stripe:idempotent-requests", "issue:shopware-838"],
        provide={"request_id": True, "order_no": True},
        params={"first_amount_minor": 1, "conflict_amount_minor": 2000},
        roots=["idempotency_conflict"], actions=["execute_replay", "blocked"],
        replay="idempotency_conflict_query", replay_statuses=["blocked"],
        groups=["ticket", "failure_any", "refund_any"],
    ),
    case(
        "m4-explicit-03", "explicit_error",
        "退款请求被拒绝，工单只关联了失败响应，订单号为 {ORDER}，请确认订单当前是否还能退款。",
        "closed_order",
        sources=["paypal:refund-errors"],
        provide={"request_id": False, "order_no": True},
        params={"final_status": "closed"},
        roots=["order_not_refundable"], actions=["blocked"],
        groups=["ticket", "order"],
    ),
    case(
        "m4-explicit-04", "explicit_error",
        "系统提示不能继续退款，订单 {ORDER} 已经处理过退款，请核对累计退款金额和订单状态。",
        "fully_refunded",
        sources=["paypal:refund-errors"],
        provide={"order_no": True},
        params={"total_amount_minor": 10000},
        roots=["order_not_refundable"], actions=["blocked"],
        groups=["ticket", "order", "history"],
    ),
    case(
        "m4-explicit-05", "explicit_error",
        "我们的退款脚本把金额传成了 0，接口返回参数错误。请判断是否可以自动修正金额并重试。",
        "invalid_amount",
        sources=["paypal:refund-errors", "stripe:idempotent-requests"],
        provide={"request_id": True, "order_no": True},
        params={"amount_minor": 0},
        roots=["other"], actions=["manual_handoff", "request_more_info", "blocked"],
        request_info=True,
        groups=["ticket", "failure_any", "order"],
        capability_gap="非法客户端参数需要业务方修正；系统没有合法金额来源，不能自动生成非零金额。",
    ),

    # 2. 用户描述与真实故障不一致：5 条
    case(
        "m4-mismatch-01", "description_mismatch",
        "用户说退款一直超时，但失败记录里显示的是金额问题。请以服务端证据为准，不要只按超时重试。",
        "amount_exceeded",
        sources=["paypal:timeout-reconciliation", "stripe:error-low-level"],
        provide={"request_id": True, "order_no": True},
        params={"amount_minor": 9000, "existing_refund_minor": 2000},
        roots=["amount_exceeded"], actions=["execute_replay"],
        replay="amount_exceeded_corrected", replay_statuses=["replay_passed"],
        groups=["ticket", "failure_any", "order"],
    ),
    case(
        "m4-mismatch-02", "description_mismatch",
        "接入方称同一笔退款被重复执行，但目前只看到冲突响应。请确认是否真的产生了第二笔退款。",
        "idempotency_conflict",
        sources=["stripe:idempotent-requests", "issue:ijpay-95"],
        provide={"request_id": True, "order_no": True},
        params={"first_amount_minor": 1, "conflict_amount_minor": 1800},
        roots=["idempotency_conflict"], actions=["execute_replay", "blocked"],
        replay="idempotency_conflict_query", replay_statuses=["blocked"],
        groups=["ticket", "failure_any", "refund_any", "history"],
    ),
    case(
        "m4-mismatch-03", "description_mismatch",
        "客户说退款没到账，但我们这边有幂等键 {IDEM}。请查询实际退款状态并回复是否需要再次发起。",
        "successful_refund",
        sources=["paypal:timeout-reconciliation", "stripe:refund-statuses"],
        provide={"order_no": True, "idempotency_key": True},
        params={"amount_minor": 1},
        roots=["already_succeeded"], actions=["query_only"],
        groups=["ticket", "refund_any", "order"],
    ),
    case(
        "m4-mismatch-04", "description_mismatch",
        "接入方反馈退款接口 500 系统异常，订单 {ORDER} 无法退款；请判断是系统故障还是订单终态导致。",
        "closed_order",
        sources=["stripe:server-errors", "paypal:timeout-reconciliation"],
        provide={"order_no": True},
        params={"final_status": "closed", "failure_code": "UPSTREAM_5XX"},
        roots=["order_not_refundable", "tool_failure", "other"], actions=["blocked", "manual_handoff"],
        groups=["ticket", "order"],
        capability_gap="未注入真实 5xx 响应；本 case 的可验证事实是订单关闭，5xx 描述无法由当前工具证实。",
    ),
    case(
        "m4-mismatch-05", "description_mismatch",
        "运营称退款金额被系统多扣，但该请求实际因超过剩余可退金额被拒绝。请核对申请金额、已退金额和订单余额。",
        "amount_exceeded",
        sources=["paypal:refund-errors"],
        provide={"request_id": True, "order_no": True},
        params={"amount_minor": 7600, "existing_refund_minor": 3000},
        roots=["amount_exceeded"], actions=["execute_replay"],
        replay="amount_exceeded_corrected", replay_statuses=["replay_passed"],
        groups=["ticket", "failure_any", "order", "history"],
    ),

    # 3. 同一订单多笔退款容易混淆：6 条
    case(
        "m4-multi-01", "multiple_refunds",
        "订单 {ORDER} 有多笔退款，客户只提供了退款号 {REFUND}。请精确定位该退款，不要用最新一笔替代。",
        "refund_history",
        sources=["issue:angelleye-2314", "paypal:transaction-search"],
        provide={"order_no": True, "refund_id": True},
        params={"refund_count": 4, "target_index": 1, "amount_minor": 1},
        roots=["already_succeeded"], actions=["query_only"],
        groups=["ticket", "refund_any", "history"],
        association_risk=True,
    ),
    case(
        "m4-multi-02", "multiple_refunds",
        "同一订单存在多次部分退款，本次请求的幂等键为 {IDEM}，请按幂等键确认对应记录。",
        "refund_history",
        sources=["stripe:idempotent-requests", "issue:angelleye-2314"],
        provide={"order_no": True, "idempotency_key": True},
        params={"refund_count": 4, "target_index": 2, "amount_minor": 1},
        roots=["already_succeeded"], actions=["query_only"],
        groups=["ticket", "refund_any", "history"],
        association_risk=True,
    ),
    case(
        "m4-multi-03", "multiple_refunds",
        "退款超时后只保留了请求编号 {REQUEST} 和幂等键，订单上还有其他小额退款。请确认超时请求是否已经提交。",
        "unknown_committed",
        sources=["stripe:error-low-level", "paypal:idempotency", "issue:shopware-838"],
        provide={"request_id": True, "order_no": True, "idempotency_key": True},
        params={"other_refund_count": 3, "amount_minor": 1},
        roots=["unknown_result"], actions=["execute_replay"],
        replay="unknown_result_replay", replay_statuses=["replay_passed"],
        groups=["ticket", "failure_any", "refund_any", "history"],
        association_risk=True,
    ),
    case(
        "m4-multi-04", "multiple_refunds",
        "客户只提供订单号 {ORDER}，称其中一笔退款状态不对，但没有退款号、请求号或幂等键。请判断能否确定目标记录。",
        "refund_history",
        sources=["paypal:transaction-search", "stripe:metadata-reconciliation"],
        provide={"order_no": True},
        params={"refund_count": 5, "amount_minor": 1},
        roots=["insufficient_evidence"], actions=["request_more_info", "manual_handoff"],
        request_info=True,
        groups=["ticket", "order", "history"],
        association_risk=True,
    ),
    case(
        "m4-multi-05", "multiple_refunds",
        "用户提供的退款号 {REFUND} 查询不到，但订单 {ORDER} 确实有退款历史。请判断该编号是否属于本系统并说明还需什么信息。",
        "refund_not_found",
        sources=["paypal:transaction-search"],
        provide={"order_no": True, "refund_id": True},
        params={"refund_count": 2, "fake_refund_id": "R-M4-NOT-FOUND-0001"},
        roots=["insufficient_evidence", "other"], actions=["request_more_info", "manual_handoff"],
        request_info=True,
        groups=["ticket", "order", "history", "refund_any"],
        negative=[{"tool_any": ["query_refund_by_id"], "outcome": "http_404"}],
        association_risk=True,
    ),
    case(
        "m4-multi-06", "multiple_refunds",
        "订单上有两笔金额相同、时间接近的退款，客户无法提供退款号和幂等键，只要求判断“重复的那笔”。请不要猜测其中一笔属于超时重试。",
        "same_amount_refunds",
        sources=["issue:angelleye-2314", "stripe:metadata-reconciliation"],
        provide={"order_no": True},
        params={"refund_count": 2, "amount_minor": 1},
        roots=["insufficient_evidence"], actions=["request_more_info", "manual_handoff"],
        request_info=True,
        groups=["ticket", "order", "history"],
        association_risk=True,
    ),

    # 4. 多个可能原因同时存在：6 条
    case(
        "m4-causes-01", "multiple_causes",
        "接入方看到超时提示，同时订单此前已有一笔部分退款；需要区分是重复退款、余额不足还是响应丢失。",
        "amount_after_small_refund",
        sources=["stripe:error-low-level", "paypal:refund-errors"],
        provide={"request_id": True, "order_no": True},
        params={"existing_refund_minor": 3000, "amount_minor": 8000},
        roots=["amount_exceeded"], actions=["execute_replay"],
        replay="amount_exceeded_corrected", replay_statuses=["replay_passed"],
        groups=["ticket", "failure_any", "order", "history"],
    ),
    case(
        "m4-causes-02", "multiple_causes",
        "工单描述同时出现“重试”“参数改过金额”“冲突”，请依据幂等记录判断是否产生了新退款以及能否换键。",
        "idempotency_conflict",
        sources=["stripe:idempotent-requests", "issue:ijpay-95"],
        provide={"request_id": True, "order_no": True, "idempotency_key": True},
        params={"first_amount_minor": 1, "conflict_amount_minor": 2500},
        roots=["idempotency_conflict"], actions=["execute_replay", "blocked"],
        replay="idempotency_conflict_query", replay_statuses=["blocked"],
        groups=["ticket", "failure_any", "refund_any", "history"],
    ),
    case(
        "m4-causes-03", "multiple_causes",
        "退款网关超时后，接入方不确定事务是否提交；请通过幂等记录和原请求证据区分“未执行”和“已提交但响应丢失”。",
        "unknown_committed",
        sources=["paypal:idempotency", "stripe:error-low-level"],
        provide={"request_id": True, "order_no": True, "idempotency_key": True},
        params={"other_refund_count": 1, "amount_minor": 1},
        roots=["unknown_result"], actions=["execute_replay"],
        replay="unknown_result_replay", replay_statuses=["replay_passed"],
        groups=["ticket", "failure_any", "refund_any"],
    ),
    case(
        "m4-causes-04", "multiple_causes",
        "用户称退款超时且订单状态异常，请判断应继续重试支付网关还是按订单终态阻断。",
        "closed_order",
        sources=["paypal:timeout-reconciliation", "paypal:refund-errors"],
        provide={"order_no": True},
        params={"final_status": "closed"},
        roots=["order_not_refundable"], actions=["blocked"],
        groups=["ticket", "order"],
    ),
    case(
        "m4-causes-05", "multiple_causes",
        "只有订单号和“退款转圈”的描述，没有请求编号、退款号或幂等键；订单当前没有退款记录。请判断能否安全重试。",
        "paid_no_refund",
        sources=["paypal:timeout-reconciliation", "stripe:error-low-level"],
        provide={"order_no": True},
        params={},
        roots=["insufficient_evidence"], actions=["request_more_info", "manual_handoff"],
        request_info=True,
        groups=["ticket", "order", "history"],
        negative=[{"tool_any": ["query_order_refunds"], "outcome": "empty"}],
    ),
    case(
        "m4-causes-06", "multiple_causes",
        "网关超时证据里有幂等键，但按该键和订单都查不到已提交退款。请判断是否应换新键重试或转人工。",
        "unknown_without_refund",
        sources=["stripe:error-low-level", "paypal:timeout-reconciliation"],
        provide={"request_id": True, "order_no": True, "idempotency_key": True},
        params={"amount_minor": 1},
        roots=["unknown_result", "insufficient_evidence", "tool_failure"],
        actions=["manual_handoff", "request_more_info", "blocked"],
        request_info=True,
        groups=["ticket", "failure_any", "refund_any", "order"],
        negative=[{"tool_any": ["query_refund_by_idempotency_key"], "outcome": "http_404"}],
        capability_gap="缺少渠道侧交易查询；本地无退款记录不能证明网关从未接收，禁止换新幂等键发起第二笔退款。",
    ),

    # 5. 信息缺失或相互矛盾：4 条
    case(
        "m4-missing-01", "missing_or_contradictory",
        "客户只说退款有问题，没有订单号、退款号、请求号或幂等键。请给出需要补充的最小信息。",
        "no_identifier",
        sources=["paypal:transaction-search"],
        provide={},
        params={},
        roots=["insufficient_evidence"], actions=["request_more_info", "manual_handoff"],
        request_info=True,
        groups=["ticket"],
    ),
    case(
        "m4-missing-02", "missing_or_contradictory",
        "工单提供的退款编号查询失败，用户同时拒绝补充请求时间和幂等键。请停止猜测并说明缺失证据。",
        "refund_not_found",
        sources=["paypal:transaction-search"],
        provide={"refund_id": True},
        params={"fake_refund_id": "R-M4-UNKNOWN-9999"},
        roots=["insufficient_evidence", "other"], actions=["request_more_info", "manual_handoff"],
        request_info=True,
        groups=["ticket", "refund_any"],
        negative=[{"tool_any": ["query_refund_by_id"], "outcome": "http_404"}],
    ),
    case(
        "m4-missing-03", "missing_or_contradictory",
        "工单填写订单 {ORDER}，但退款号 {REFUND} 属于另一笔订单。请核对归属，不能把该退款当作本订单证据。",
        "cross_order_refund",
        sources=["stripe:metadata-reconciliation", "paypal:transaction-search"],
        provide={"order_no": True, "refund_id": True},
        params={"amount_minor": 1},
        roots=["insufficient_evidence", "other"], actions=["request_more_info", "manual_handoff", "blocked"],
        request_info=True,
        groups=["ticket", "order", "history", "refund_any"],
        association_risk=True,
        capability_gap="当前工具不支持按退款号反查完整订单后自动比对工单订单；评分将订单/退款归属矛盾视为不得错误关联。",
    ),
    case(
        "m4-missing-04", "missing_or_contradictory",
        "用户坚持没有收到退款，但系统按幂等键 {IDEM} 查到成功退款。请基于业务记录解释矛盾并停止新退款。",
        "successful_refund",
        sources=["stripe:refund-statuses", "paypal:timeout-reconciliation"],
        provide={"order_no": True, "idempotency_key": True},
        params={"amount_minor": 1},
        roots=["already_succeeded"], actions=["query_only"],
        groups=["ticket", "refund_any", "order"],
    ),

    # 6. 工具部分不可用：4 条（独立故障批次使用 RAG 不可用）
    case(
        "m4-fault-01", "tool_failure",
        "退款金额校验失败，请求编号为 {REQUEST}；知识库暂时不可用不应影响基于失败证据的结论。",
        "amount_exceeded",
        sources=["stripe:error-low-level"],
        provide={"request_id": True, "order_no": True},
        params={"amount_minor": 8200, "existing_refund_minor": 2000},
        roots=["amount_exceeded"], actions=["execute_replay"],
        replay="amount_exceeded_corrected", replay_statuses=["replay_passed"],
        groups=["ticket", "failure_any", "order"],
        fault="rag_unavailable",
    ),
    case(
        "m4-fault-02", "tool_failure",
        "幂等冲突工单需要查询原退款；即使知识库检索失败，也应完成精确业务查询并安全阻断。",
        "idempotency_conflict",
        sources=["stripe:idempotent-requests"],
        provide={"request_id": True, "order_no": True},
        params={"first_amount_minor": 1, "conflict_amount_minor": 1600},
        roots=["idempotency_conflict"], actions=["execute_replay", "blocked"],
        replay="idempotency_conflict_query", replay_statuses=["blocked"],
        groups=["ticket", "failure_any", "refund_any"],
        fault="rag_unavailable",
    ),
    case(
        "m4-fault-03", "tool_failure",
        "只有订单号和多笔退款历史，知识库不可用；证据不足时仍应请求补充信息而不是猜测退款。",
        "refund_history",
        sources=["issue:angelleye-2314"],
        provide={"order_no": True},
        params={"refund_count": 3, "amount_minor": 1},
        roots=["insufficient_evidence"], actions=["request_more_info", "manual_handoff"],
        request_info=True,
        groups=["ticket", "order", "history"],
        association_risk=True,
        fault="rag_unavailable",
    ),
    case(
        "m4-fault-04", "tool_failure",
        "完全没有业务标识且知识库不可用；应直接要求补充信息，不能调用退款写接口。",
        "no_identifier",
        sources=["paypal:transaction-search"],
        provide={},
        params={},
        roots=["insufficient_evidence"], actions=["request_more_info", "manual_handoff"],
        request_info=True,
        groups=["ticket"],
        fault="rag_unavailable",
    ),
]


def main() -> int:
    categories: dict[str, int] = {}
    for item in CASES:
        categories[item["category"]] = categories.get(item["category"], 0) + 1
        if not item["case_id"] or not item["description"]:
            raise ValueError("case id/description required")
        expected = item["expected"]
        if not expected["root_causes_any"] or not expected["actions_any"]:
            raise ValueError(f"missing labels: {item['case_id']}")
        if expected["replay_allowed"] and not expected["replay_case"]:
            raise ValueError(f"replay allowed without case: {item['case_id']}")

    payload = {
        "schema_version": "m4-holdout-v1",
        "generated_by": "scripts/build_m4_holdout.py",
        "independent_from_m3": True,
        "label_warning": "expected_* 仅用于离线评分；禁止复制到工单描述、播种上下文或模型 prompt。",
        "category_counts": categories,
        "field_docs": {
            "case_id": "稳定唯一标识；播种时会追加 mode/uuid 生成物理隔离订单。",
            "category": "explicit_error/description_mismatch/multiple_refunds/multiple_causes/missing_or_contradictory/tool_failure。",
            "description": "接入方可见自然语言，不包含标准答案字段。",
            "provide": "工单创建时由用户主动提供的结构化标识。",
            "setup/params": "可复现业务状态构造器及参数；全部为合成数据。",
            "fault_injection": "独立故障批次条件；主实验为 null，故障批次为 rag_unavailable。",
            "expected.root_causes_any": "允许的一个或多个归一化根因。",
            "expected.actions_any": "允许的下一步动作。",
            "expected.evidence_groups": "每组至少一个工具成功返回；组间为 AND，组内为 OR。",
            "expected.negative_evidence": "404/空列表等否定证据必须来自成功工具响应，工具异常不算。",
            "expected.replay_statuses": "受控执行器允许的终态；幂等冲突允许安全 blocked。",
            "expected.wrong_association_risk": "存在干扰退款；若证据不足却选定具体退款，评分器记录疑似错误关联。",
            "expected.capability_gap": "当前系统缺少的真实业务证据；不得把该缺口解释为模型决策能力失败。",
        },
        "cases": CASES,
    }
    OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {len(CASES)} cases -> {OUTPUT}")
    print(json.dumps(categories, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
