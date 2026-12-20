"""M5 混合诊断 MCP 网关冒烟验证。

不依赖真实 LLM Key：启动真实 stdio MCP Server，执行 tools/list 和一次必然失败的只读查询，
验证 MCP Client/Server 进程链路、工具 schema 和错误 observation 结构。
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from m3_agent import McpToolGateway  # noqa: E402


async def main() -> int:
    os.environ.setdefault("PORTAL_BASE_URL", "http://127.0.0.1:9")
    output_path = ROOT / "data" / "m5_hybrid_mcp_smoke.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    async with McpToolGateway(tool_timeout=8.0) as gateway:
        tools = await gateway.list_tools()
        tool_names = [tool["name"] for tool in tools]
        failure = await gateway.call_tool("query_order", {"order_no": "ORDER-M5-UNAVAILABLE"})

    payload = {
        "ok": True,
        "transport": "stdio",
        "tool_count": len(tool_names),
        "tool_names": tool_names,
        "unavailable_portal_call": failure,
        "expected_readonly_tools": [
            "get_ticket",
            "get_ticket_failure",
            "get_failure_by_request_id",
            "get_failure_by_idempotency_key",
            "query_order",
            "query_order_refunds",
            "query_refund_by_id",
            "query_refund_by_idempotency_key",
            "search_refund_knowledge",
        ],
    }
    payload["readonly_contract_ok"] = all(name in tool_names for name in payload["expected_readonly_tools"])
    payload["error_observation_ok"] = isinstance(failure, dict) and failure.get("ok") is False

    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "tool_count": payload["tool_count"],
        "readonly_contract_ok": payload["readonly_contract_ok"],
        "error_observation_ok": payload["error_observation_ok"],
        "output": str(output_path),
    }, ensure_ascii=False, indent=2))
    return 0 if payload["readonly_contract_ok"] and payload["error_observation_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
