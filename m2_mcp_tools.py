"""M2 门户能力的 MCP 工具封装。

Agent 只能调用这些粗粒度工具；不能传入任意 URL、SQL、退款金额或新幂等键。
写复测只能选择门户预定义 case，并由门户做最终业务校验。
"""

from __future__ import annotations

from typing import Any

from portal_client import PortalClient

_client = PortalClient()


def list_support_tickets(status: str | None = None) -> dict[str, Any]:
    """列出 API 门户工单，可按 submitted/investigating 等状态过滤。"""
    return {"ok": True, "data": _client.list_tickets(status)}


def get_ticket_failure(ticket_id: str) -> dict[str, Any]:
    """读取工单及其关联的脱敏失败证据，request_id 由工单自动关联。"""
    ticket = _client.get_ticket(ticket_id)
    failure = _client.get_failure(ticket_id)
    return {"ok": True, "data": {"ticket": ticket, "failure": failure}}


def query_refund_order(order_no: str) -> dict[str, Any]:
    """查询订单状态、累计退款金额和当前可退金额。"""
    return {"ok": True, "data": _client.get_order(order_no)}


def query_order_refunds(order_no: str) -> dict[str, Any]:
    """查询订单退款历史。"""
    return {"ok": True, "data": _client.list_refunds(order_no)}


def execute_sandbox_case(case_type: str, request_id: str, run_id: str) -> dict[str, Any]:
    """执行门户预定义沙箱复测 case；不接受 Agent 自造金额、订单或幂等键。"""
    data = _client.execute_replay_case({
        "case_type": case_type,
        "request_id": request_id,
        "run_id": run_id,
    })
    return {"ok": True, "data": data}
