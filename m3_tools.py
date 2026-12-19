"""M3 动态诊断可使用的只读工具集合。

Workflow 基线和 MCP Agent 必须复用同一组门户查询能力；这里不暴露退款创建、
复测执行、SQL、任意 URL 或工单状态迁移。受控写操作仍由 m2_workflow/门户执行器负责。
"""

from __future__ import annotations

from typing import Any, Callable

from portal_client import PortalClient, PortalHTTPError, PortalUnavailable
from rag_client import search_runbook

TOOL_NAMES = [
    "get_ticket",
    "get_ticket_failure",
    "get_failure_by_request_id",
    "get_failure_by_idempotency_key",
    "query_order",
    "query_order_refunds",
    "query_refund_by_id",
    "query_refund_by_idempotency_key",
    "search_refund_knowledge",
]


def _error(exc: Exception) -> dict[str, Any]:
    if isinstance(exc, PortalHTTPError):
        return {"ok": False, "error_code": exc.body.get("error_code") if isinstance(exc.body, dict) else None, "error": exc.body}
    if isinstance(exc, PortalUnavailable):
        return {"ok": False, "error_code": "PORTAL_UNAVAILABLE", "error": str(exc)}
    return {"ok": False, "error_code": "TOOL_EXECUTION_ERROR", "error": str(exc)}


def get_ticket(ticket_id: str) -> dict[str, Any]:
    try:
        return {"ok": True, "data": PortalClient().get_ticket(ticket_id)}
    except Exception as exc:  # noqa: BLE001 - 工具异常要作为 observation 回传模型。
        return _error(exc)


def get_ticket_failure(ticket_id: str) -> dict[str, Any]:
    try:
        return {"ok": True, "data": PortalClient().get_failure(ticket_id)}
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


def get_failure_by_request_id(request_id: str) -> dict[str, Any]:
    try:
        return {"ok": True, "data": PortalClient().get_failure_by_request_id(request_id)}
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


def get_failure_by_idempotency_key(idempotency_key: str) -> dict[str, Any]:
    try:
        return {"ok": True, "data": PortalClient().get_failure_by_idempotency_key(idempotency_key)}
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


def query_order(order_no: str) -> dict[str, Any]:
    try:
        return {"ok": True, "data": PortalClient().get_order(order_no)}
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


def query_order_refunds(order_no: str) -> dict[str, Any]:
    try:
        return {"ok": True, "data": PortalClient().list_refunds(order_no)}
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


def query_refund_by_id(refund_id: str) -> dict[str, Any]:
    try:
        return {"ok": True, "data": PortalClient().get_refund(refund_id)}
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


def query_refund_by_idempotency_key(idempotency_key: str) -> dict[str, Any]:
    try:
        return {"ok": True, "data": PortalClient().get_refund_by_idempotency_key(idempotency_key)}
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


def search_refund_knowledge(question: str, top_k: int = 4) -> dict[str, Any]:
    return search_runbook(question, top_k=top_k)


TOOL_FUNCTIONS: dict[str, Callable[..., dict[str, Any]]] = {
    "get_ticket": get_ticket,
    "get_ticket_failure": get_ticket_failure,
    "get_failure_by_request_id": get_failure_by_request_id,
    "get_failure_by_idempotency_key": get_failure_by_idempotency_key,
    "query_order": query_order,
    "query_order_refunds": query_order_refunds,
    "query_refund_by_id": query_refund_by_id,
    "query_refund_by_idempotency_key": query_refund_by_idempotency_key,
    "search_refund_knowledge": search_refund_knowledge,
}


TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_ticket",
            "description": "按工单 ID 查询工单描述、状态和结构化业务标识。",
            "parameters": {
                "type": "object",
                "properties": {"ticket_id": {"type": "string"}},
                "required": ["ticket_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_ticket_failure",
            "description": "查询工单关联的脱敏失败证据；模糊工单没有证据时 data 为 null。",
            "parameters": {
                "type": "object",
                "properties": {"ticket_id": {"type": "string"}},
                "required": ["ticket_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_failure_by_request_id",
            "description": "在已知 32 位请求编号时直接查询失败证据。",
            "parameters": {
                "type": "object",
                "properties": {"request_id": {"type": "string"}},
                "required": ["request_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_failure_by_idempotency_key",
            "description": "按幂等键反查最近一次脱敏失败证据。",
            "parameters": {
                "type": "object",
                "properties": {"idempotency_key": {"type": "string"}},
                "required": ["idempotency_key"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_order",
            "description": "查询订单状态、总金额、累计退款金额、剩余额度，以及门户给出的 refundable/refund_block_reason 可退判断。",
            "parameters": {
                "type": "object",
                "properties": {"order_no": {"type": "string"}},
                "required": ["order_no"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_order_refunds",
            "description": "查询订单的退款历史，包括退款状态、金额、幂等键和来源请求。",
            "parameters": {
                "type": "object",
                "properties": {"order_no": {"type": "string"}},
                "required": ["order_no"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_refund_by_id",
            "description": "按退款单号查询单笔退款。",
            "parameters": {
                "type": "object",
                "properties": {"refund_id": {"type": "string"}},
                "required": ["refund_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_refund_by_idempotency_key",
            "description": "按幂等键查询是否已经存在退款结果，用于区分处理中、成功和键冲突。",
            "parameters": {
                "type": "object",
                "properties": {"idempotency_key": {"type": "string"}},
                "required": ["idempotency_key"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_refund_knowledge",
            "description": "检索退款排障 Runbook；不能替代业务数据库中的订单和退款证据。",
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "top_k": {"type": "integer", "minimum": 1, "maximum": 6, "default": 4},
                },
                "required": ["question"],
            },
        },
    },
]


def call_tool(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    if name not in TOOL_FUNCTIONS:
        return {"ok": False, "error_code": "UNKNOWN_TOOL", "error": f"未授权工具：{name}"}
    arguments = arguments or {}
    try:
        return TOOL_FUNCTIONS[name](**arguments)
    except TypeError as exc:
        return {"ok": False, "error_code": "INVALID_TOOL_ARGUMENTS", "error": str(exc)}
