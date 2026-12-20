"""M3 双模式诊断编排：固定 Workflow 与动态 Agent 共用持久化和受控复测边界。"""

from __future__ import annotations

import asyncio
import inspect
import time
import uuid
from typing import Any, Awaitable, Callable

import m2_store
from m2_workflow import _ensure_portal_start, _finalize_to_portal, _new_id, _portal_error
from m3_agent import McpToolGateway, diagnose_with_agent
from m3_diagnosis import normalize_diagnosis
from m3_workflow_baseline import run_fixed_workflow
from m5_hybrid import run_hybrid_diagnosis
from portal_client import PortalClient

AgentRunner = Callable[[str], Awaitable[dict[str, Any]]]
HybridInvestigator = Callable[..., Awaitable[dict[str, Any]]]


def _count_tool_calls(trace: list[dict[str, Any]]) -> int:
    count = 0
    for item in trace:
        if item.get("type") == "tool_call" or item.get("tool"):
            count += 1
    return count


def _extract_error_code(trace: list[dict[str, Any]]) -> str | None:
    for item in reversed(trace):
        result = item.get("result")
        if isinstance(result, dict):
            error = result.get("error")
            if isinstance(error, dict) and error.get("error_code"):
                return str(error["error_code"])[:64]
            if result.get("error_code"):
                return str(result["error_code"])[:64]
        if item.get("error_code"):
            return str(item["error_code"])[:64]
    return None


def _collect_observed_links(trace: list[dict[str, Any]]) -> set[tuple[str, str]]:
    """只从真实工具返回中收集证据标识，不保存模型自行声称的 ID。"""
    links: set[tuple[str, str]] = set()

    def add(evidence_type: str, value: Any):
        if isinstance(value, str) and value.strip():
            links.add((evidence_type, value.strip()[:128]))

    for item in trace:
        if item.get("type") not in {None, "tool_call"} and item.get("tool") is None:
            continue
        result = item.get("result")
        if not isinstance(result, dict) or not result.get("ok", True):
            continue
        data = result.get("data", result)
        tool = item.get("tool")

        if tool in {"get_ticket", "get_ticket_failure"} and isinstance(data, dict):
            ticket = data.get("ticket", data)
            failure = data.get("failure")
            if isinstance(ticket, dict):
                add("request_failure", ticket.get("request_id"))
                add("order", ticket.get("order_no"))
                add("refund", ticket.get("refund_id"))
                add("idempotency_key", ticket.get("idempotency_key"))
            if isinstance(failure, dict):
                add("request_failure", failure.get("request_id"))
                context = failure.get("business_context") or {}
                add("order", context.get("order_no"))
                add("refund", context.get("refund_id"))
                add("idempotency_key", context.get("idempotency_key"))

        elif tool in {"get_failure_by_request_id", "get_failure_by_idempotency_key"} and isinstance(data, dict):
            add("request_failure", data.get("request_id"))
            context = data.get("business_context") or {}
            add("order", context.get("order_no"))
            add("idempotency_key", context.get("idempotency_key"))

        elif tool == "query_order" and isinstance(data, dict):
            add("order", data.get("order_no"))

        elif tool in {"query_refund_by_id", "query_refund_by_idempotency_key"} and isinstance(data, dict):
            add("refund", data.get("refund_id"))
            add("idempotency_key", data.get("idempotency_key"))

        elif tool == "query_order_refunds" and isinstance(data, list):
            for refund in data[:20]:
                if isinstance(refund, dict):
                    add("refund", refund.get("refund_id"))
                    add("idempotency_key", refund.get("idempotency_key"))

    return links


def _persist_discovered_links(
    ticket_id: str,
    trace: list[dict[str, Any]],
    portal: PortalClient,
    discovered_by: str,
) -> None:
    for evidence_type, evidence_ref in _collect_observed_links(trace):
        try:
            portal.add_evidence_link(
                ticket_id,
                {
                    "evidence_type": evidence_type,
                    "evidence_ref": evidence_ref,
                    "source": "discovered",
                    "discovered_by": discovered_by,
                },
            )
        except Exception as exc:  # noqa: BLE001 - 证据关联失败不覆盖诊断主结果。
            trace.append(
                {
                    "type": "evidence_link_sync_failed",
                    "ok": False,
                    "evidence_type": evidence_type,
                    "evidence_ref": evidence_ref,
                    "failure_reason": _portal_error(exc),
                }
            )


def _portal_status(
    diagnosis: dict[str, Any],
    replay: dict[str, Any] | None,
    *,
    execution_error: str | None = None,
) -> str:
    if execution_error:
        return "failed"
    if replay:
        status = replay.get("status")
        # 幂等冲突等 case 的安全终态是 blocked：门户不执行新退款，只返回原记录核对结果。
        if status in {"replay_passed", "replay_failed", "blocked"}:
            return status
        return "replay_failed"
    action = diagnosis.get("recommended_action")
    if action == "execute_replay":
        return "blocked"
    # 查询完成、证据不足、需要人工都不允许自动结案；统一留在 investigating。
    return "blocked"


async def _default_agent_runner(ticket_id: str) -> dict[str, Any]:
    async with McpToolGateway() as gateway:
        return await diagnose_with_agent(ticket_id, gateway=gateway)


async def _default_hybrid_investigator(ticket_id: str, evidence: dict[str, Any]) -> dict[str, Any]:
    async with McpToolGateway() as gateway:
        return await diagnose_with_agent(
            ticket_id,
            gateway=gateway,
            prefetched_evidence=evidence,
        )


def run_diagnosis(
    ticket_id: str,
    mode: str,
    *,
    task_id: str | None = None,
    run_id: str | None = None,
    portal: PortalClient | None = None,
    agent_runner: AgentRunner | None = None,
    hybrid_investigator: HybridInvestigator | None = None,
    execute_replay: bool = True,
) -> dict[str, Any]:
    if mode not in {"workflow", "agent", "hybrid"}:
        raise ValueError("mode 只能是 workflow、agent 或 hybrid")

    m2_store.init_db()
    portal = portal or PortalClient()
    if run_id:
        existing = m2_store.get_run(run_id)
        if existing:
            if existing["ticket_id"] != ticket_id or (task_id and existing["task_id"] != task_id):
                raise ValueError("run_id 与工单或会话不匹配")
            if (existing.get("plan") or {}).get("mode") not in {None, mode}:
                raise ValueError("run_id 已用于另一诊断模式")
            return existing
    task_id = task_id or m2_store.latest_session(ticket_id) or m2_store.create_session(ticket_id)
    run_id = run_id or _new_id("m3run-")
    if not m2_store.claim_run(ticket_id, task_id, run_id, mode):
        existing = m2_store.get_run(run_id)
        if (existing["ticket_id"] != ticket_id or existing["task_id"] != task_id
                or (existing.get("plan") or {}).get("mode") != mode):
            raise ValueError("run_id 已关联其他诊断")
        return existing
    started = time.perf_counter()

    if mode == "workflow":
        result = run_fixed_workflow(ticket_id)
        model = None
        usage = {}
        agent_status = "completed"
    elif mode == "hybrid":
        investigator = hybrid_investigator or agent_runner or _default_hybrid_investigator
        try:
            result = asyncio.run(run_hybrid_diagnosis(ticket_id, investigator=investigator))
        except Exception as exc:
            result = {
                "diagnosis": normalize_diagnosis(
                    None,
                    fallback_root_cause="tool_failure",
                    fallback_summary=f"混合诊断启动或编排失败：{exc}",
                ),
                "trace": [{"type": "hybrid_orchestration_error", "ok": False, "failure_reason": str(exc)}],
                "status": "failed",
                "hybrid": {"route": "failed", "agent_triggered": False},
            }
        model = result.get("model")
        usage = result.get("usage") or {}
        agent_status = result.get("agent_status") or result.get("status", "completed")
    else:
        runner = agent_runner or _default_agent_runner
        try:
            runner_result = runner(ticket_id)
            result = asyncio.run(runner_result) if inspect.isawaitable(runner_result) else runner_result
        except Exception as exc:
            result = {
                "diagnosis": normalize_diagnosis(None, fallback_root_cause="tool_failure",
                                                fallback_summary=f"Agent 启动或诊断失败：{exc}"),
                "trace": [{"type": "agent_error", "ok": False, "failure_reason": str(exc)}],
                "status": "failed",
            }
        model = result.get("model")
        usage = result.get("usage") or {}
        agent_status = result.get("status", "completed")

    diagnosis = result["diagnosis"]
    trace = result.get("tool_trace") or result.get("trace") or []
    # 只有当前工单已绑定的失败记录具备自动复测资格。调查发现的记录保留为证据。
    request_id = None
    for item in trace:
        result_data = item.get("result") or {}
        if item.get("tool") == "get_ticket" and item.get("ok") and isinstance(result_data, dict):
            ticket = result_data.get("data") or {}
            if isinstance(ticket, dict) and ticket.get("ticket_id") == ticket_id:
                request_id = ticket.get("request_id")
                break

    # 先在 Support SQLite 建 run；门户 start/finalize 由统一重试函数幂等处理。
    m2_store.save_run_progress(run_id, request_id=request_id)

    replay_result: dict[str, Any] | None = None
    execution_error: str | None = None
    replay_case = diagnosis.get("replay_case")
    can_replay = (
        execute_replay
        and diagnosis.get("evidence_sufficient") is True
        and not diagnosis.get("needs_user_info")
        and agent_status == "completed"
        and diagnosis.get("replay_recommended")
        and diagnosis.get("recommended_action") == "execute_replay"
        and replay_case in {"amount_exceeded_corrected", "unknown_result_replay", "idempotency_conflict_query"}
        and request_id
    )

    if diagnosis.get("replay_recommended") and not can_replay:
        diagnosis["replay_blocked_reason"] = (
            "证据不足、缺少已绑定的 request_id、case 不在白名单或受控执行被关闭；未执行复测。"
        )
        trace.append(
            {
                "type": "controlled_replay_skipped",
                "ok": True,
                "reason": diagnosis["replay_blocked_reason"],
                "replay_case": replay_case,
            }
        )

    if can_replay:
        try:
            _ensure_portal_start(m2_store.get_run(run_id), portal)  # type: ignore[arg-type]
            replay_result = portal.execute_replay_case(
                {
                    "case_type": replay_case,
                    "request_id": request_id,
                    "run_id": run_id,
                }
            )
            trace.append(
                {
                    "type": "controlled_replay",
                    "tool": "execute_sandbox_case",
                    "ok": True,
                    "arguments": {"case_type": replay_case, "request_id": request_id, "run_id": run_id},
                    "result": replay_result,
                }
            )
        except Exception as exc:  # noqa: BLE001 - 受控执行失败也必须落库并回填 failed。
            execution_error = _portal_error(exc)
            trace.append(
                {
                    "type": "controlled_replay",
                    "tool": "execute_sandbox_case",
                    "ok": False,
                    "arguments": {"case_type": replay_case, "request_id": request_id, "run_id": run_id},
                    "failure_reason": execution_error,
                }
            )

    hybrid_meta = result.get("hybrid") if isinstance(result, dict) else None
    if mode == "agent":
        discovered_by = "agent"
    elif mode == "hybrid" and isinstance(hybrid_meta, dict) and hybrid_meta.get("route") == "agent":
        discovered_by = "agent"
    else:
        discovered_by = "workflow"
    _persist_discovered_links(ticket_id, trace, portal, discovered_by)

    duration_ms = round((time.perf_counter() - started) * 1000, 2)
    tool_calls = _count_tool_calls(trace)
    error_code = _extract_error_code(trace)

    status = _portal_status(diagnosis, replay_result, execution_error=execution_error)
    diagnosis_text = _render_diagnosis(mode, diagnosis, replay_result, execution_error)

    plan = {
        "mode": mode,
        "agent_status": agent_status,
        "diagnosis": diagnosis,
        "metrics": {
            "duration_ms": duration_ms,
            "tool_calls": tool_calls,
            "usage": usage,
            "model": model,
        },
        "identifiers": result.get("identifiers") or {},
        "hybrid": result.get("hybrid"),
    }
    payload = {
        "status": status,
        "diagnosis": diagnosis_text[:4000],
        "error_code": error_code or diagnosis.get("root_cause"),
        "action": f"m3_{mode}_{diagnosis.get('recommended_action', 'manual')}",
        "replay_case": replay_case if replay_result else None,
        "replay_request": replay_result.get("replay_request") if replay_result else None,
        "replay_response": replay_result.get("replay_response") if replay_result else None,
        "assertions": replay_result.get("assertions") if replay_result else [],
        "error_message": execution_error,
    }

    m2_store.complete_run(
        run_id,
        status=status,
        diagnosis=diagnosis_text[:4000],
        plan=plan,
        tool_trace=trace,
        replay=replay_result,
        finalize_payload=payload,
        callback_status="pending",
        callback_error=execution_error,
    )
    callback_status, portal_final, callback_error = _finalize_to_portal(run_id, portal)
    run = m2_store.get_run(run_id)
    if run is not None:
        run["callback_status"] = callback_status
        run["portal_finalize"] = portal_final
        if callback_error:
            run["callback_error"] = callback_error
    return run  # type: ignore[return-value]


def _render_diagnosis(
    mode: str,
    diagnosis: dict[str, Any],
    replay: dict[str, Any] | None,
    execution_error: str | None,
) -> str:
    mode_name = "动态 Agent" if mode == "agent" else "固定 Workflow"
    lines = [f"【{mode_name}诊断】{diagnosis.get('summary', '')}"]
    if diagnosis.get("evidence"):
        lines.append("关键证据：")
        lines.extend(f"- {item}" for item in diagnosis["evidence"][:6] if item)
    lines.append(f"下一步：{diagnosis.get('next_action', '')}")
    if diagnosis.get("needs_user_info"):
        lines.append("当前证据不足，需要补充信息或人工介入。")
    if replay:
        lines.append(f"受控复测：{replay.get('status')} - {replay.get('message', '')}")
    if execution_error:
        lines.append(f"受控复测执行异常：{execution_error}")
    return "\n".join(lines)[:4000]
