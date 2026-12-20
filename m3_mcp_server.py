"""M3 只读诊断 MCP Server。

启动：python m3_mcp_server.py
动态 Agent 通过 stdio MCP Client 发现并调用这些工具；本进程不提供任何写操作。
"""

from __future__ import annotations

from mcp.server.fastmcp import FastMCP

import m3_tools
from trace_context import init_from_env

init_from_env()

mcp = FastMCP("support-refund-diagnostics")


@mcp.tool()
def get_ticket(ticket_id: str) -> dict:
    """按工单 ID 查询工单描述、状态和结构化业务标识。"""
    return m3_tools.get_ticket(ticket_id)


@mcp.tool()
def get_ticket_failure(ticket_id: str) -> dict:
    """查询工单关联的脱敏失败证据；模糊工单可能返回 null。"""
    return m3_tools.get_ticket_failure(ticket_id)


@mcp.tool()
def get_failure_by_request_id(request_id: str) -> dict:
    """按 32 位请求编号查询失败证据。"""
    return m3_tools.get_failure_by_request_id(request_id)


@mcp.tool()
def get_failure_by_idempotency_key(idempotency_key: str) -> dict:
    """按幂等键反查最近一次失败证据。"""
    return m3_tools.get_failure_by_idempotency_key(idempotency_key)


@mcp.tool()
def query_order(order_no: str) -> dict:
    """查询订单金额、累计退款金额和状态。"""
    return m3_tools.query_order(order_no)


@mcp.tool()
def query_order_refunds(order_no: str) -> dict:
    """查询订单退款历史。"""
    return m3_tools.query_order_refunds(order_no)


@mcp.tool()
def query_refund_by_id(refund_id: str) -> dict:
    """按退款单号查询退款。"""
    return m3_tools.query_refund_by_id(refund_id)


@mcp.tool()
def query_refund_by_idempotency_key(idempotency_key: str) -> dict:
    """按幂等键查询已有退款结果。"""
    return m3_tools.query_refund_by_idempotency_key(idempotency_key)


@mcp.tool()
def search_refund_knowledge(question: str, top_k: int = 4) -> dict:
    """检索退款排障知识库。"""
    return m3_tools.search_refund_knowledge(question, top_k)


if __name__ == "__main__":
    mcp.run(transport="stdio")
