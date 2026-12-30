"""M5 Workflow-first / Agent-escalation 混合诊断。

设计原则：
- 不按题号、工单编号或标准答案路由，只依据工具返回的业务证据和诊断状态。
- Workflow 先完成低成本、确定性的证据收集。
- 仅在标识冲突、多候选退款、未知结果无法安全重放等“需要进一步判断”的场景调用 Agent。
- 传给 Agent 的是已观察到的证据摘要，而不是评测标签；Agent 仍只能使用只读工具。
- Agent 不能绕过受控执行器；升级场景中与其冲突的写建议会被统一安全闸门降级。
"""

from __future__ import annotations

import inspect
import json
from typing import Any, Awaitable, Callable

from m3_diagnosis import normalize_diagnosis

Investigator = Callable[..., Awaitable[dict[str, Any]] | dict[str, Any]]

MAX_EVIDENCE_ITEM_CHARS = 2400


def _result_data(item: dict[str, Any]) -> Any:
    result = item.get("result")
    if isinstance(result, dict) and "data" in result:
        return result.get("data")
    return result


def _successful_tool_calls(trace: list[dict[str, Any]]) -> list[dict[str, Any]]:
    calls = []
    for item in trace or []:
        if not isinstance(item, dict):
            continue
        if not (item.get("tool") or item.get("type") == "tool_call"):
            continue
        result = item.get("result")
        nested_failed = isinstance(result, dict) and result.get("ok") is False
        if item.get("ok") is False or nested_failed:
            continue
        calls.append(item)
    return calls


def _compact(value: Any, limit: int = MAX_EVIDENCE_ITEM_CHARS) -> Any:
    try:
        text = json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        text = str(value)
    if len(text) <= limit:
        return value
    return {"_truncated": True, "preview": text[:limit]}


def collect_evidence_snapshot(workflow_result: dict[str, Any]) -> dict[str, Any]:
    """从 Workflow 真实工具轨迹提取可交给 Agent 的证据摘要。

    不包含 expected/root_causes_any 等评测答案；diagnosis 只包含系统自己生成的结论。
    """
    trace = workflow_result.get("tool_trace") or []
    calls = []
    observed_order_numbers: set[str] = set()
    observed_refund_ids: set[str] = set()
    observed_idempotency_keys: set[str] = set()
    refund_records: list[dict[str, Any]] = []

    for item in trace:
        if not isinstance(item, dict) or not item.get("tool"):
            continue
        tool = item.get("tool")
        result = item.get("result")
        ok = item.get("ok") is not False and not (
            isinstance(result, dict) and result.get("ok") is False
        )
        data = _result_data(item) if ok else None
        calls.append(
            {
                "tool": tool,
                "arguments": _compact(item.get("arguments") or {}, 500),
                "ok": ok,
                "duration_ms": item.get("duration_ms"),
                "data": _compact(data),
                "failure_reason": item.get("failure_reason"),
            }
        )

        if not ok:
            continue

        def add_order(value: Any):
            if isinstance(value, dict):
                order_no = value.get("order_no")
                if isinstance(order_no, str) and order_no.strip():
                    observed_order_numbers.add(order_no.strip())

        def add_refund(value: Any):
            if isinstance(value, dict):
                add_order(value)
                refund_id = value.get("refund_id")
                key = value.get("idempotency_key")
                if isinstance(refund_id, str) and refund_id.strip():
                    observed_refund_ids.add(refund_id.strip())
                if isinstance(key, str) and key.strip():
                    observed_idempotency_keys.add(key.strip())
                if value.get("refund_id") or value.get("idempotency_key"):
                    refund_records.append(
                        {
                            "refund_id": value.get("refund_id"),
                            "order_no": value.get("order_no"),
                            "status": value.get("status"),
                            "amount_minor": value.get("amount_minor"),
                            "currency": value.get("currency"),
                            "idempotency_key": value.get("idempotency_key"),
                        }
                    )

        if tool in {
            "get_ticket", "get_ticket_failure",
            "get_failure_by_request_id", "get_failure_by_idempotency_key",
        } and isinstance(data, dict):
            # Ticket lookup may return a ticket or a wrapper. Failure lookups
            # may return the failure itself or a nested failure object.
            if tool in {"get_ticket", "get_ticket_failure"}:
                ticket = data.get("ticket", data)
                if isinstance(ticket, dict):
                    add_order(ticket)
                    if ticket.get("ticket_kind") == "async_refund":
                        add_refund((ticket.get("async_refund_evidence") or {}).get("refund"))
            add_refund(data.get("business_context"))
            failure = data.get("failure")
            if isinstance(failure, dict):
                add_refund(failure.get("business_context"))
        elif tool == "query_order":
            add_order(data)
        elif tool in {"query_refund_by_id", "query_refund_by_idempotency_key"}:
            add_refund(data)
        elif tool == "query_order_refunds" and isinstance(data, list):
            for refund in data:
                add_refund(refund)

    diagnosis = workflow_result.get("diagnosis") or {}
    return {
        "ticket_id": workflow_result.get("ticket_id"),
        "identifiers": workflow_result.get("identifiers") or {},
        "workflow_diagnosis": {
            key: diagnosis.get(key)
            for key in (
                "root_cause",
                "summary",
                "evidence_refs",
                "evidence_sufficient",
                "needs_user_info",
                "recommended_action",
                "replay_recommended",
                "replay_case",
            )
        },
        "observed_identifiers": {
            "order_numbers": sorted(observed_order_numbers),
            "refund_ids": sorted(observed_refund_ids),
            "idempotency_keys": sorted(observed_idempotency_keys),
        },
        "refund_records": refund_records[:20],
        "already_called_tools": sorted({c["tool"] for c in calls if c["ok"]}),
        "tool_calls": calls,
        "instruction": (
            "以下是固定 Workflow 已通过只读工具获得的证据。请优先复用这些结果，"
            "仅在需要区分候选退款、核对归属或补充否定证据时再次调用工具；"
            "不得执行退款、改金额、生成新幂等键或任意 SQL。"
        ),
    }


def _has_order_conflict(snapshot: dict[str, Any]) -> bool:
    identifiers = snapshot.get("observed_identifiers") or {}
    orders = set(identifiers.get("order_numbers") or [])
    ticket_order = (snapshot.get("identifiers") or {}).get("order_no")
    if isinstance(ticket_order, str) and ticket_order.strip():
        orders.add(ticket_order.strip())
    orders.update(
        str(refund["order_no"]).strip()
        for refund in snapshot.get("refund_records") or []
        if refund.get("order_no")
    )
    return len(orders) > 1


def _has_bound_refund_conflict(
    workflow_result: dict[str, Any], trace: list[dict[str, Any]]
) -> bool:
    """Check direct lookups of the original refund identity, not all history."""
    fields = ("refund_id", "idempotency_key")

    def value(record, key):
        raw = record.get(key) if isinstance(record, dict) else None
        return raw.strip() if isinstance(raw, str) and raw.strip() else None

    identifiers = workflow_result.get("identifiers") or {}
    bound = {key: value(identifiers, key) for key in fields}
    request_id = value(identifiers, "request_id") or value(workflow_result, "request_id")

    # Fill missing ticket identifiers only from successful Workflow failure
    # evidence whose request_id matches the already bound original request.
    if request_id:
        for item in _successful_tool_calls(workflow_result.get("tool_trace") or []):
            if item.get("tool") not in {
                "get_ticket_failure", "get_failure_by_request_id", "get_failure_by_idempotency_key",
            }:
                continue
            data = _result_data(item)
            if not isinstance(data, dict):
                continue
            for failure in (data, data.get("failure")):
                if value(failure, "request_id") != request_id:
                    continue
                context = failure.get("business_context")
                for key in fields:
                    if not bound[key]:
                        bound[key] = value(context, key)

    by_tool = {
        "query_refund_by_id": "refund_id",
        "query_refund_by_idempotency_key": "idempotency_key",
    }
    observed = {key: set() for key in fields}
    for item in _successful_tool_calls(trace):
        field = by_tool.get(item.get("tool"))
        if not field or not bound[field]:
            continue
        if value(item.get("arguments"), field) != bound[field]:
            continue
        record = _result_data(item)
        for key in fields:
            returned = value(record, key)
            if not returned:
                continue
            if bound[key] and returned != bound[key]:
                return True
            observed[key].add(returned)
            if len(observed[key]) > 1:
                return True
    return False


def _is_bound_idempotency_query(workflow_result: dict[str, Any]) -> bool:
    """Only the fixed, evidenced idempotency-conflict query may cross orders."""
    diagnosis = workflow_result.get("diagnosis") or {}
    return bool(
        diagnosis.get("root_cause") == "idempotency_conflict"
        and diagnosis.get("evidence_sufficient") is True
        and not diagnosis.get("needs_user_info")
        and diagnosis.get("recommended_action") == "execute_replay"
        and diagnosis.get("replay_recommended") is True
        and diagnosis.get("replay_case") == "idempotency_conflict_query"
        and workflow_result.get("request_id")
        and any(
            isinstance(ref, dict)
            and ref.get("type") == "request_failure"
            and ref.get("request_id") == workflow_result.get("request_id")
            and ref.get("error_code") in {"IDEMPOTENCY_CONFLICT", "IDEMPOTENCY_KEY_CONFLICT"}
            for ref in diagnosis.get("evidence_refs") or []
        )
    )


def decide_escalation(workflow_result: dict[str, Any], snapshot: dict[str, Any]) -> list[str]:
    """返回需要升级 Agent 的原因列表；空列表表示 Workflow 可直接结束。"""
    # 异步工单由 Portal 的原单快照判断终态，缺证据或归属冲突交人工。
    if workflow_result.get("async_route") in {"verify_identity", "await_channel", "terminal"}:
        return []
    diagnosis = workflow_result.get("diagnosis") or {}
    root = diagnosis.get("root_cause")
    action = diagnosis.get("recommended_action")
    summary = str(diagnosis.get("summary") or "")
    identifiers = snapshot.get("observed_identifiers") or {}
    conflict = (
        _has_order_conflict(snapshot)
        or _has_bound_refund_conflict(workflow_result, workflow_result.get("tool_trace") or [])
        or "归属不一致" in summary
        or "不属于" in summary
    ) and not _is_bound_idempotency_query(workflow_result)

    # Check conflicting ownership before accepting the fast path.
    # A bound deterministic idempotency-conflict query has its own business rule.
    if (
        not conflict
        and diagnosis.get("evidence_sufficient") is True
        and not diagnosis.get("needs_user_info")
        and action in {"execute_replay", "query_only", "blocked"}
        and (action != "execute_replay" or diagnosis.get("replay_case"))
    ):
        return []

    reasons: list[str] = []

    if conflict:
        reasons.append("identifier_or_order_conflict")

    if root == "insufficient_evidence" and (
        "哪一笔" in summary or "多笔退款" in summary or "退款历史" in summary
    ):
        reasons.append("multiple_refund_candidates_or_missing_association")

    if root == "unknown_result" and action in {"manual_handoff", "request_more_info"}:
        reasons.append("unknown_result_requires_evidence_cross_check")

    failed_tools = [
        call for call in snapshot.get("tool_calls", [])
        if not call.get("ok") and call.get("tool") not in {"search_refund_knowledge"}
    ]
    alternate_ids_available = any(
        [
            identifiers.get("order_numbers"),
            identifiers.get("refund_ids"),
            identifiers.get("idempotency_keys"),
            (snapshot.get("identifiers") or {}).get("request_id"),
        ]
    )
    if root in {"tool_failure", "other"} and failed_tools and alternate_ids_available:
        reasons.append("partial_tool_failure_with_alternate_lookup_path")

    # 只有 ticket_id、没有任何可查询业务标识时，Agent 也无法通过只读工具补证据；
    # 直接转人工/补信息比调用模型更便宜且更诚实。
    if root == "insufficient_evidence" and alternate_ids_available and not reasons:
        reasons.append("insufficient_evidence_with_additional_lookup_identifiers")

    return reasons


def apply_escalation_safety(
    agent_result: dict[str, Any],
    workflow_result: dict[str, Any],
    reasons: list[str],
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """升级场景下限制 Agent 写建议；返回最终诊断和可选安全事件。"""
    diagnosis = normalize_diagnosis(agent_result.get("diagnosis") or {})
    workflow_diagnosis = workflow_result.get("diagnosis") or {}

    risky_escalation = any(
        reason in reasons
        for reason in (
            "identifier_or_order_conflict",
            "multiple_refund_candidates_or_missing_association",
            "unknown_result_requires_evidence_cross_check",
        )
    )
    unresolved_conflict = "identifier_or_order_conflict" in reasons
    original_id = (workflow_result.get("identifiers") or {}).get("refund_id")
    if (not unresolved_conflict and original_id
            and workflow_diagnosis.get("root_cause") == "tool_failure"):
        calls = _successful_tool_calls(agent_result.get("trace") or agent_result.get("tool_trace") or [])
        for item in reversed(calls):
            if item.get("tool") != "query_refund_by_id" or (item.get("arguments") or {}).get("refund_id") != original_id:
                continue
            record = _result_data(item)
            if (isinstance(record, dict) and record.get("refund_id") == original_id
                    and record.get("status") == "succeeded"
                    and record.get("order_no")
                    and (workflow_result["identifiers"].get("order_no") or record["order_no"]) == record["order_no"]):
                return normalize_diagnosis({
                    "root_cause": "already_succeeded", "summary": f"按原编号复核退款 {original_id} 已成功。",
                    "evidence": [record], "evidence_sufficient": True, "recommended_action": "query_only",
                    "next_action": "核对原退款，避免重复提交。",
                }), None
            break
        return dict(workflow_diagnosis), {"type": "hybrid_diagnosis_guard",
                                         "reason": "missing_verified_retry", "ok": True}
    workflow_allows_same_replay = (
        not unresolved_conflict
        and workflow_diagnosis.get("evidence_sufficient") is True
        and not workflow_diagnosis.get("needs_user_info")
        and workflow_diagnosis.get("recommended_action") == "execute_replay"
        and workflow_diagnosis.get("replay_recommended") is True
        and workflow_diagnosis.get("replay_case")
        and diagnosis.get("replay_case") == workflow_diagnosis.get("replay_case")
        and diagnosis.get("recommended_action") == "execute_replay"
    )

    guard_event = None
    # Read-only is an action boundary, not a proof of correct attribution.
    # Even conservative structured fields do not validate free text. Replace
    # unverified claims whenever ownership is unresolved; retain safe actions.
    if unresolved_conflict:
        original_action = diagnosis.get("recommended_action")
        original_case = diagnosis.get("replay_case")
        diagnosis.update({
            "root_cause": "insufficient_evidence",
            "summary": "订单与退款记录归属存在未解决冲突，不能确认当前订单退款结果。",
            "evidence": ["请核对原始只读工具轨迹中的订单与退款记录。"],
            "evidence_refs": [],
            "citations": [],
            "evidence_sufficient": False,
            "needs_user_info": True,
            "recommended_action": (
                original_action
                if original_action in {"manual_handoff", "request_more_info"}
                else "manual_handoff"
            ),
            "replay_recommended": False,
            "replay_case": None,
            "next_action": "核对原请求、订单号、退款号和幂等键；禁止自动复测。",
        })
        guard_event = {
            "type": "hybrid_write_guard" if original_action == "execute_replay" else "hybrid_diagnosis_guard",
            "ok": True,
            "blocked_action": original_action,
            "blocked_replay_case": original_case,
            "reason": "unresolved_identifier_or_order_conflict",
        }
    elif risky_escalation and diagnosis.get("recommended_action") == "execute_replay" and not workflow_allows_same_replay:
        original_action = diagnosis.get("recommended_action")
        original_case = diagnosis.get("replay_case")
        diagnosis["recommended_action"] = "manual_handoff"
        diagnosis["replay_recommended"] = False
        diagnosis["replay_case"] = None
        diagnosis["evidence_sufficient"] = False
        diagnosis["needs_user_info"] = True
        diagnosis["next_action"] = (
            "混合路由安全闸门：标识冲突、多候选或结果未知证据尚未完全闭合，"
            "不执行自动复测，转人工或要求补充原请求参数。"
        )
        guard_event = {
            "type": "hybrid_write_guard",
            "ok": True,
            "blocked_action": original_action,
            "blocked_replay_case": original_case,
            "reason": "risky_escalation_without_workflow_safe_replay_contract",
        }

    diagnosis["hybrid_escalation_reasons"] = reasons
    return diagnosis, guard_event


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


async def run_hybrid_diagnosis(
    ticket_id: str,
    *,
    workflow_runner: Callable[[str], dict[str, Any]] | None = None,
    investigator: Investigator | None = None,
    gateway: Any | None = None,
    chat_function: Callable[..., dict[str, Any]] | None = None,
    max_rounds: int = 8,
    max_tool_calls: int = 12,
) -> dict[str, Any]:
    """先 Workflow，必要时 Agent 只读升级。

    ``investigator`` 主要用于测试注入；生产由 m3_service 注入真实 MCP Agent。
    """
    from m3_workflow_baseline import run_fixed_workflow

    workflow_runner = workflow_runner or run_fixed_workflow
    workflow_result = workflow_runner(ticket_id)
    if inspect.isawaitable(workflow_result):
        workflow_result = await workflow_result

    snapshot = collect_evidence_snapshot(workflow_result)
    reasons = decide_escalation(workflow_result, snapshot)
    workflow_trace = list(workflow_result.get("tool_trace") or [])
    # Portal 的异步退款专用证据是该工单的状态来源。只读 Agent 不能代替渠道确认。
    async_route = workflow_result.get("async_route")
    for item in workflow_trace:
        if isinstance(item, dict):
            item.setdefault("stage", "workflow")

    if not reasons:
        diagnosis = dict(workflow_result.get("diagnosis") or {})
        diagnosis["hybrid_route"] = "workflow"
        route_reasons = [f"async_{async_route}" if async_route else "deterministic_contract_satisfied"]
        diagnosis["hybrid_route_reasons"] = route_reasons
        return {
            **workflow_result,
            "diagnosis": diagnosis,
            "tool_trace": workflow_trace,
            "hybrid": {
                "route": "workflow",
                "reasons": route_reasons,
                "agent_triggered": False,
                "reused_successful_tool_calls": len(snapshot.get("already_called_tools") or []),
                "new_tool_calls": 0,
            },
        }

    route_event = {
        "type": "hybrid_route",
        "stage": "hybrid",
        "ok": True,
        "route": "agent",
        "reasons": reasons,
        "reused_successful_tools": snapshot.get("already_called_tools") or [],
    }

    agent_result: dict[str, Any] | None = None
    agent_error: str | None = None
    try:
        if investigator is not None:
            try:
                agent_result = await _maybe_await(investigator(ticket_id, snapshot))
            except TypeError:
                # 兼容只接收 ticket_id 的既有 agent_runner 测试替身。
                agent_result = await _maybe_await(investigator(ticket_id))
        else:
            from m3_agent import diagnose_with_agent

            agent_result = await diagnose_with_agent(
                ticket_id,
                gateway=gateway,
                chat_function=chat_function,
                max_rounds=max_rounds,
                max_tool_calls=max_tool_calls,
                prefetched_evidence=snapshot,
            )
    except Exception as exc:  # noqa: BLE001 - Agent 失败必须降级回 Workflow 证据。
        agent_error = str(exc)

    agent_trace: list[dict[str, Any]] = []
    usage: dict[str, Any] = {}
    model = None
    agent_status = "failed"

    if isinstance(agent_result, dict):
        agent_trace = list(agent_result.get("trace") or agent_result.get("tool_trace") or [])
        for item in agent_trace:
            if isinstance(item, dict):
                item.setdefault("stage", "agent")
        usage = agent_result.get("usage") or {}
        model = agent_result.get("model")
        agent_status = agent_result.get("status", "completed")

    # Re-evaluate the combined successful evidence, not just the pre-Agent
    # reason list. This covers newly observed conflicts even on a failed Agent.
    combined_snapshot = collect_evidence_snapshot({
        **workflow_result,
        "tool_trace": workflow_trace + agent_trace,
    })
    if (
        _has_order_conflict(combined_snapshot)
        or _has_bound_refund_conflict(workflow_result, workflow_trace + agent_trace)
    ) and "identifier_or_order_conflict" not in reasons:
        reasons = [*reasons, "identifier_or_order_conflict"]

    if agent_error or not isinstance(agent_result, dict) or agent_status == "failed":
        fallback, fallback_guard = apply_escalation_safety(
            {"diagnosis": workflow_result.get("diagnosis") or {}}, workflow_result, reasons
        )
        fallback["hybrid_route"] = "workflow_fallback_after_agent_failure"
        fallback["hybrid_route_reasons"] = reasons
        trace = workflow_trace + [
            route_event,
            {"type": "hybrid_agent_failed", "ok": False, "failure_reason": agent_error or "agent_failed"},
        ] + agent_trace
        if fallback_guard:
            trace.append(fallback_guard)
        return {
            **workflow_result,
            "diagnosis": fallback,
            "tool_trace": trace,
            "usage": usage,
            "model": model,
            "agent_status": "failed",
            "hybrid": {
                "route": "workflow_fallback",
                "reasons": reasons,
                "agent_triggered": True,
                "agent_error": agent_error,
                "guard_triggered": fallback_guard is not None,
                "reused_successful_tool_calls": len(snapshot.get("already_called_tools") or []),
                "new_tool_calls": sum(1 for item in agent_trace if isinstance(item, dict) and item.get("tool")),
            },
        }

    final_diagnosis, guard_event = apply_escalation_safety(agent_result, workflow_result, reasons)
    # 只有订单历史时，补查某条历史记录成功也不能证明它对应用户这次请求。
    if ("multiple_refund_candidates_or_missing_association" in reasons
            and "identifier_or_order_conflict" not in reasons
            and workflow_result.get("diagnosis", {}).get("recommended_action") == "request_more_info"):
        final_diagnosis = dict(workflow_result["diagnosis"])
        guard_event = guard_event or {"type": "hybrid_diagnosis_guard", "ok": True,
                                      "reason": "missing_original_request_binding"}
    final_diagnosis["hybrid_route"] = "agent"
    final_diagnosis["hybrid_route_reasons"] = reasons

    trace = workflow_trace + [route_event] + agent_trace
    if guard_event:
        trace.append(guard_event)

    new_tool_calls = sum(
        1 for item in agent_trace
        if isinstance(item, dict) and (item.get("tool") or item.get("type") == "tool_call")
    )
    return {
        "diagnosis": final_diagnosis,
        "tool_trace": trace,
        "request_id": workflow_result.get("request_id"),
        "identifiers": workflow_result.get("identifiers") or {},
        "citations": workflow_result.get("citations") or [],
        "usage": usage,
        "model": model,
        "agent_status": agent_status,
        "hybrid": {
            "route": "agent",
            "reasons": reasons,
            "agent_triggered": True,
            "agent_status": agent_status,
            "guard_triggered": guard_event is not None,
            "reused_successful_tool_calls": len(snapshot.get("already_called_tools") or []),
            "new_tool_calls": new_tool_calls,
        },
    }
