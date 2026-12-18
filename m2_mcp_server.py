"""M2 Support Agent MCP Server。

启动：python m2_mcp_server.py
工具只通过 HTTP 访问 API 门户，不直连门户 MySQL。
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from m2_mcp_tools import (
    execute_sandbox_case,
    get_ticket_failure,
    list_support_tickets,
    query_order_refunds,
    query_refund_order,
)

server = FastMCP("api-portal-support")


@server.tool(name="list_portal_tickets", structured_output=True)
def list_portal_tickets(status: str | None = None) -> dict[str, Any]:
    """列出 API 门户工单，可按状态过滤。"""
    return list_support_tickets(status)


@server.tool(name="get_ticket_failure", structured_output=True)
def lookup_ticket_failure(ticket_id: str) -> dict[str, Any]:
    """读取工单和自动关联的失败证据。"""
    return get_ticket_failure(ticket_id)


@server.tool(name="query_refund_order", structured_output=True)
def lookup_refund_order(order_no: str) -> dict[str, Any]:
    """查询退款订单当前余额和状态。"""
    return query_refund_order(order_no)


@server.tool(name="query_order_refunds", structured_output=True)
def lookup_order_refunds(order_no: str) -> dict[str, Any]:
    """查询订单退款历史。"""
    return query_order_refunds(order_no)


@server.tool(name="execute_sandbox_case", structured_output=True)
def run_sandbox_case(case_type: str, request_id: str, run_id: str) -> dict[str, Any]:
    """执行门户固定的受控复测用例。"""
    return execute_sandbox_case(case_type, request_id, run_id)


if __name__ == "__main__":
    server.run(transport="stdio")
