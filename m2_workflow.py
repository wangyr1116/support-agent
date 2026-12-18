"""M2 排障 Workflow：固定阶段、工具轨迹、受控复测和失败回填恢复。

Agent 的灵活性被限制在“查询与解释”；真正的写复测必须调用门户预定义 case，
并由门户在隔离订单/幂等约束内执行。
"""

from __future__ import annotations

import uuid
from typing import Any

import m2_store
from m2_llm import generate_diagnosis
from m2_policy import build_search_question, diagnose
from portal_client import PortalClient, PortalHTTPError, PortalUnavailable
from rag_client import search_runbook


def _new_id(prefix: str) -> str:
    return f"{prefix}{uuid.uuid4().hex}"


def _trace(tool: str, *, ok: bool, summary: Any = None, error: str | None = None) -> dict[str, Any]:
    return {"tool": tool, "ok": ok, "summary": summary, "error": error}


def _portal_error(exc: Exception) -> str:
    if isinstance(exc, PortalHTTPError):
        return f"门户 HTTP {exc.status_code}: {exc.body}"
    return str(exc)


def _ensure_portal_start(run: dict[str, Any], portal: PortalClient) -> dict[str, Any] | None:
    if run.get("portal_start"):
        return run["portal_start"]
    result = portal.start_run(
        run["ticket_id"],
        {
            "run_id": run["run_id"],
            "task_id": run["task_id"],
            "action": "diagnostic_workflow",
        },
    )
    m2_store.save_run_progress(run["run_id"], portal_start=result)
    return result


def _finalize_to_portal(run_id: str, portal: PortalClient) -> tuple[str, dict[str, Any] | None, str | None]:
    run = m2_store.get_run(run_id)
    if run is None:
        return "failed", None, "本地 run 不存在"

    payload = run.get("finalize_payload")
    if not payload:
        return "failed", None, "缺少 finalize_payload"

    try:
        _ensure_portal_start(run, portal)
        result = portal.finalize_run(run_id, payload)
        m2_store.update_callback(run_id, callback_status="synced", portal_finalize=result)
        return "synced", result, None
    except Exception as exc:  # noqa: BLE001 - 回填失败必须保留本地证据并允许重试
        error = _portal_error(exc)
        m2_store.update_callback(
            run_id,
            callback_status="pending",
            portal_finalize=None,
            callback_error=error,
        )
        return "pending", None, error


def start_diagnosis(
    ticket_id: str,
    *,
    task_id: str | None = None,
    run_id: str | None = None,
    portal: PortalClient | None = None,
) -> dict[str, Any]:
    m2_store.init_db()
    portal = portal or PortalClient()
    task_id = task_id or m2_store.latest_session(ticket_id) or m2_store.create_session(ticket_id)
    run_id = run_id or _new_id("m2run-")

    trace: list[dict[str, Any]] = []
    request_id: str | None = None
    failure: dict[str, Any] | None = None
    ticket: dict[str, Any] | None = None

    # 阶段 1：通过工单关联自动获取 request_id，不要求支持人员复制。
    try:
        ticket = portal.get_ticket(ticket_id)
        request_id = ticket.get("request_id")
        trace.append(_trace("get_ticket", ok=True, summary={
            "ticket_id": ticket_id,
            "request_id": request_id,
            "status": ticket.get("status"),
        }))
    except Exception as exc:  # noqa: BLE001
        error = _portal_error(exc)
        trace.append(_trace("get_ticket", ok=False, error=error))
        m2_store.create_run(
            ticket_id=ticket_id, task_id=task_id, run_id=run_id, request_id=None
        )
        payload = {
            "status": "failed",
            "diagnosis": "门户工单查询失败，尚未取得 request_id。",
            "error_message": error,
            "action": "manual_required",
        }
        m2_store.complete_run(
            run_id,
            status="failed",
            diagnosis=payload["diagnosis"],
            plan={"action": "manual_required"},
            tool_trace=trace,
            replay=None,
            finalize_payload=payload,
            callback_status="pending",
            callback_error=error,
        )
        return m2_store.get_run(run_id)  # type: ignore[return-value]

    m2_store.create_run(
        ticket_id=ticket_id,
        task_id=task_id,
        run_id=run_id,
        request_id=request_id,
    )

    try:
        start_result = portal.start_run(ticket_id, {
            "run_id": run_id,
            "task_id": task_id,
            "action": "diagnostic_workflow",
        })
        m2_store.save_run_progress(run_id, portal_start=start_result)
        trace.append(_trace("start_agent_run", ok=True, summary=start_result))
    except Exception as exc:  # noqa: BLE001
        # 门户短暂不可用时仍继续本地诊断；最终回填会重试。
        trace.append(_trace("start_agent_run", ok=False, error=_portal_error(exc)))

    try:
        failure = portal.get_failure(ticket_id)
        trace.append(_trace("get_failure_evidence", ok=True, summary={
            "request_id": failure.get("request_id"),
            "error_code": failure.get("error_code"),
            "status_code": failure.get("status_code"),
        }))
    except Exception as exc:  # noqa: BLE001
        error = _portal_error(exc)
        trace.append(_trace("get_failure_evidence", ok=False, error=error))
        return _finish_without_evidence(
            run_id, failure_error=error, trace=trace, portal=portal
        )

    # 阶段 2：RAG 检索。超时/不可用只降低解释完整性，不阻断基于服务端证据的诊断。
    rag_result = search_runbook(build_search_question(failure))
    trace.append(_trace(
        "search_runbook",
        ok=rag_result["ok"],
        summary={"citations": len(((rag_result.get("data") or {}).get("results") or []))},
        error=rag_result.get("error"),
    ))

    context = failure.get("business_context") or {}
    order_no = context.get("order_no")
    order = None
    refunds: list[dict[str, Any]] = []

    # 阶段 3：只读查询当前订单和退款历史。
    if order_no:
        try:
            order = portal.get_order(str(order_no))
            trace.append(_trace("get_order", ok=True, summary={
                "order_no": order_no,
                "status": order.get("status"),
                "available": order.get("available_refund_amount_minor"),
            }))
        except Exception as exc:  # noqa: BLE001
            trace.append(_trace("get_order", ok=False, error=_portal_error(exc)))

        try:
            refunds = portal.list_refunds(str(order_no))
            trace.append(_trace("list_refunds", ok=True, summary={"count": len(refunds)}))
        except Exception as exc:  # noqa: BLE001
            trace.append(_trace("list_refunds", ok=False, error=_portal_error(exc)))

    # 阶段 4：确定性策略决定能否复测，以及使用哪个门户受控 case。
    plan = diagnose(failure, order=order, refunds=refunds, rag=rag_result)
    trace.append(_trace("diagnose_policy", ok=True, summary={
        "action": plan["action"],
        "case_type": plan["case_type"],
        "write_allowed": plan["write_allowed"],
    }))

    replay_result: dict[str, Any] | None = None
    final_status = "blocked"
    diagnosis = plan["root_cause"]

    # 阶段 5：只有白名单 case 能触发门户写/重放；B 类冲突只查询，不换键。
    if plan["action"] in {"execute_replay", "block"} and plan["case_type"]:
        try:
            replay_result = portal.execute_replay_case({
                "case_type": plan["case_type"],
                "request_id": request_id,
                "run_id": run_id,
            })
            trace.append(_trace("execute_configured_case", ok=True, summary={
                "case_type": plan["case_type"],
                "status": replay_result.get("status"),
                "assertions": replay_result.get("assertions"),
            }))
            final_status = replay_result.get("status", "replay_failed")
            diagnosis += "\n复测结果：" + str(replay_result.get("message", ""))
        except Exception as exc:  # noqa: BLE001
            error = _portal_error(exc)
            trace.append(_trace("execute_configured_case", ok=False, error=error))
            final_status = "failed"
            replay_result = {"status": "failed", "message": error, "assertions": []}
            diagnosis += f"\n复测执行异常：{error}"
    else:
        diagnosis += f"\n阻断原因：{plan['write_boundary']}"

    if plan.get("citations"):
        sources = "、".join(sorted({str(item.get("source")) for item in plan["citations"] if item.get("source")}))
        if sources:
            diagnosis += f"\n参考文档：{sources}"
    if plan.get("rag_error"):
        diagnosis += f"\n文档检索未完成：{plan['rag_error']}"

    deterministic_facts = diagnosis
    llm_result = generate_diagnosis(
        failure=failure,
        plan=plan,
        order=order,
        refund_count=len(refunds),
        citations=plan.get("citations") or [],
        replay=replay_result,
    )
    if llm_result.get("ok"):
        trace.append(_trace("llm_diagnosis", ok=True, summary={
            "model": llm_result.get("model"),
            "usage": llm_result.get("usage"),
        }))
        diagnosis = (
            f"{llm_result['summary']}\n\n"
            "【确定性规则与复测事实】\n"
            f"{deterministic_facts}"
        )
    elif llm_result.get("disabled"):
        trace.append(_trace("llm_diagnosis", ok=True, summary={"enabled": False}))
    else:
        trace.append(_trace("llm_diagnosis", ok=False, error=llm_result.get("error")))
        diagnosis = deterministic_facts + "\n模型解释暂不可用，已使用确定性规则结论。"

    diagnosis = diagnosis[:4000]
    payload = {
        "status": final_status,
        "diagnosis": diagnosis[:4000],
        "error_code": failure.get("error_code"),
        "action": plan["action"],
        "replay_case": plan.get("case_type"),
        "replay_request": replay_result.get("replay_request") if replay_result else None,
        "replay_response": replay_result.get("replay_response") if replay_result else None,
        "assertions": replay_result.get("assertions") if replay_result else [],
        "error_message": None if final_status != "failed" else (
            replay_result or {}).get("message"),
    }

    m2_store.complete_run(
        run_id,
        status=final_status,
        diagnosis=diagnosis,
        plan=plan,
        tool_trace=trace,
        replay=replay_result,
        finalize_payload=payload,
        callback_status="pending",
    )
    callback_status, portal_final, callback_error = _finalize_to_portal(run_id, portal)
    return m2_store.get_run(run_id)  # type: ignore[return-value]


def _finish_without_evidence(
    run_id: str,
    *,
    failure_error: str,
    trace: list[dict[str, Any]],
    portal: PortalClient,
) -> dict[str, Any]:
    payload = {
        "status": "failed",
        "diagnosis": "无法从门户取得失败证据，未执行任何退款写复测。",
        "error_message": failure_error,
        "action": "manual_required",
        "assertions": [],
    }
    m2_store.complete_run(
        run_id,
        status="failed",
        diagnosis=payload["diagnosis"],
        plan={"action": "manual_required"},
        tool_trace=trace,
        replay=None,
        finalize_payload=payload,
        callback_status="pending",
        callback_error=failure_error,
    )
    _finalize_to_portal(run_id, portal)
    return m2_store.get_run(run_id)  # type: ignore[return-value]


def retry_callback(run_id: str, portal: PortalClient | None = None) -> dict[str, Any]:
    portal = portal or PortalClient()
    status, _, error = _finalize_to_portal(run_id, portal)
    run = m2_store.get_run(run_id)
    if run is None:
        raise LookupError(run_id)
    run["callback_status"] = status
    if error:
        run["callback_error"] = error
    return run
