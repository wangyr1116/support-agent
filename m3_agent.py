"""M3 动态 Agent：真实 Tool Calling 循环 + 可选 MCP stdio 工具网关。

模型决定查哪个工具、传什么参数、何时停止；但只能看到 m3_tools 中的只读工具。
复测等副作用不经过 Agent 工具，而由外层受控执行器和门户规则处理。
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

import m3_tools
from m3_diagnosis import normalize_diagnosis
from m3_llm import chat_completion
from trace_context import mcp_subprocess_env

SYSTEM_PROMPT = """你是退款工单诊断 Agent。
你只能调用提供的只读查询工具和知识库检索工具，不能执行退款、修改金额、生成新幂等键、执行 SQL 或迁移工单状态。
若 get_ticket 返回 ticket_kind=async_refund，使用其 async_refund_evidence 中的真实退款状态、渠道尝试、任务和订单金额；只能建议查询、人工处理或确认终态，禁止自动复测及查询旧沙箱的同名记录。
请根据工单描述逐步收集证据；工具返回 404 或错误时，可以更换已知标识继续查询，也可以在证据不足时停止并要求补充信息。
不要把用户描述中的猜测直接当成根因；根因必须由失败证据、订单、退款单或幂等查询结果支持。
证据足够后立即停止，不要重复查询同一编号，也不要因为知识库暂时不可用而反复检索。
决策映射（必须遵守，但只能建议，不能自行执行写操作）：
- failure.error_code=REFUND_AMOUNT_EXCEEDED 且存在 request_id：root_cause=amount_exceeded，recommended_action=execute_replay，replay_case=amount_exceeded_corrected；修正金额由门户受控 case 计算，不要自行生成退款金额或新幂等键。
- failure.error_code=IDEMPOTENCY_KEY_CONFLICT 且存在 request_id：root_cause=idempotency_conflict，recommended_action=execute_replay，replay_case=idempotency_conflict_query。
- failure.error_code=REFUND_RESULT_UNKNOWN 且能拿到 request_id/幂等键：先按幂等键和退款号核查；若失败上下文、订单、金额、币种与已有退款一致，仍可建议 unknown_result_replay，由门户用原幂等键受控重放并断言“不新建退款单”；若参数不一致或查不到原退款，不得换新键重试，应 blocked 或 request_more_info。
- query_order 返回 refundable=false 时，root_cause=order_not_refundable，recommended_action=blocked；以 refund_block_reason 作为业务依据，不要只根据 available_refund_amount_minor 判断可退。
- 只能通过用户提供或失败证据中的退款号/幂等键确认退款归属；仅有订单退款历史时，不得猜测某笔记录对应用户问题，应 request_more_info。
- 非超时/结果未知类工单已按退款号或幂等键确认退款成功，且没有需要受控验证的失败响应时，使用 query_only，不建议复测。
达到最大证据范围后停止调用工具，并只输出 JSON：
{
  "root_cause": "amount_exceeded|idempotency_conflict|unknown_result|already_succeeded|order_not_refundable|insufficient_evidence|tool_failure|other",
  "summary": "结论和关键证据",
  "evidence": ["面向支持人员的证据说明"],
  "evidence_refs": [{"type": "failure|order|refund|refund_history|knowledge", "id": "可选"}],
  "evidence_sufficient": true/false,
  "needs_user_info": true/false,
  "next_action": "下一步操作",
  "recommended_action": "query_only|execute_replay|blocked|request_more_info|manual_handoff",
  "replay_recommended": true/false,
  "replay_case": "amount_exceeded_corrected|unknown_result_replay|idempotency_conflict_query|null"
}
证据不足、工具持续失败或需要业务方确认时，应 request_more_info 或 manual_handoff，而不是编造结论。"""

ChatFunction = Callable[[list[dict[str, Any]], list[dict[str, Any]]], dict[str, Any]]


class LocalToolGateway:
    """测试和无 MCP 子进程场景使用；生产默认使用 McpToolGateway。"""

    async def list_tools(self) -> list[dict[str, Any]]:
        return [
            {
                "name": item["function"]["name"],
                "description": item["function"]["description"],
                "inputSchema": item["function"]["parameters"],
            }
            for item in m3_tools.TOOL_SCHEMAS
        ]

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        return await asyncio.to_thread(m3_tools.call_tool, name, arguments)

    async def aclose(self) -> None:
        return None


class McpToolGateway:
    """通过 stdio 连接 m3_mcp_server.py，证明工具结果经 MCP Client/Server 传递。"""

    def __init__(self, server_path: str | Path | None = None, tool_timeout: float = 12.0):
        self.server_path = Path(server_path or Path(__file__).with_name("m3_mcp_server.py"))
        self.tool_timeout = tool_timeout
        self._exit_stack = None
        self._session = None

    async def __aenter__(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        params = StdioServerParameters(
            command=sys.executable,
            args=[str(self.server_path)],
            env=mcp_subprocess_env(os.environ),
        )
        self._stdio_context = stdio_client(params)
        read_write = await self._stdio_context.__aenter__()
        self._read, self._write = read_write
        self._session_context = ClientSession(self._read, self._write)
        self._session = await self._session_context.__aenter__()
        await self._session.initialize()
        return self

    async def __aexit__(self, exc_type, exc, tb):
        try:
            if self._session_context is not None:
                await self._session_context.__aexit__(exc_type, exc, tb)
        finally:
            await self._stdio_context.__aexit__(exc_type, exc, tb)

    async def list_tools(self) -> list[dict[str, Any]]:
        result = await self._session.list_tools()
        return [
            {
                "name": tool.name,
                "description": tool.description or "",
                "inputSchema": tool.inputSchema or {"type": "object", "properties": {}},
            }
            for tool in result.tools
        ]

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        result = await asyncio.wait_for(
            self._session.call_tool(name, arguments or {}),
            timeout=self.tool_timeout,
        )
        if getattr(result, "isError", False):
            return {"ok": False, "error": _mcp_content(result)}
        return _mcp_content(result)

    async def aclose(self) -> None:
        await self.__aexit__(None, None, None)


def _mcp_content(result: Any) -> Any:
    structured = getattr(result, "structuredContent", None)
    if isinstance(structured, dict):
        # FastMCP 有时把返回值放在 result 字段；优先解包，但保留原始结构兜底。
        if set(structured.keys()) == {"result"} and isinstance(structured["result"], dict):
            return structured["result"]
        return structured

    content = getattr(result, "content", None) or []
    texts = []
    for block in content:
        text = getattr(block, "text", None)
        if text is None and isinstance(block, dict):
            text = block.get("text")
        if text:
            texts.append(text)
    joined = "\n".join(texts).strip()
    if not joined:
        return {"ok": True, "data": None}
    try:
        parsed = json.loads(joined)
        return parsed if isinstance(parsed, dict) else {"ok": True, "data": parsed}
    except json.JSONDecodeError:
        return {"ok": True, "data": joined}


def _openai_tools(mcp_tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": tool["name"],
                "description": tool.get("description", ""),
                "parameters": tool.get("inputSchema") or {"type": "object", "properties": {}},
            },
        }
        for tool in mcp_tools
    ]


def _parse_arguments(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            value = json.loads(raw)
            return value if isinstance(value, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


async def diagnose_with_agent(
    ticket_id: str,
    *,
    gateway: Any | None = None,
    chat_function: ChatFunction | None = None,
    max_rounds: int = 8,
    max_tool_calls: int = 12,
    overall_timeout: float = 90.0,
    prefetched_evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    started = time.perf_counter()
    own_gateway = gateway is None
    gateway = gateway or LocalToolGateway()
    chat_function = chat_function or (lambda messages, tools: asyncio.to_thread(chat_completion, messages, tools))

    trace: list[dict[str, Any]] = []
    usage_total = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    model_name = None
    user_content = f"请诊断工单 {ticket_id}。先调用 get_ticket 获取描述和标识，再根据证据选择后续工具。"
    if prefetched_evidence:
        user_content += (
            "\n\nWorkflow 已收集的证据如下。请优先复用；只有需要区分候选记录、"
            "核对标识归属或补充否定证据时才重复/追加只读查询：\n"
            + json.dumps(prefetched_evidence, ensure_ascii=False, default=str)[:24000]
        )
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]

    async def run() -> dict[str, Any]:
        nonlocal model_name
        tools = _openai_tools(await gateway.list_tools())
        tool_calls_used = 0

        for round_index in range(1, max_rounds + 1):
            llm_started = time.perf_counter()
            try:
                response = await chat_function(messages, tools)
            except Exception as exc:  # noqa: BLE001 - 模型异常要落轨迹并安全停止。
                trace.append(
                    {
                        "type": "llm_error",
                        "round": round_index,
                        "ok": False,
                        "error": str(exc),
                        "duration_ms": round((time.perf_counter() - llm_started) * 1000, 2),
                    }
                )
                diagnosis = normalize_diagnosis(
                    None,
                    fallback_root_cause="tool_failure",
                    fallback_summary=f"动态 Agent 模型调用失败，已停止自动诊断：{exc}",
                )
                diagnosis["recommended_action"] = "manual_handoff"
                return {"diagnosis": diagnosis, "status": "failed", "trace": trace, "usage": usage_total, "model": model_name}

            message = response.get("message") or {}
            model_name = response.get("model") or model_name
            usage = response.get("usage") or {}
            for key in usage_total:
                usage_total[key] += int(usage.get(key, 0) or 0)
            trace.append(
                {
                    "type": "llm_response",
                    "round": round_index,
                    "ok": True,
                    "model": model_name,
                    "usage": usage,
                    "duration_ms": round((time.perf_counter() - llm_started) * 1000, 2),
                    "has_tool_calls": bool(message.get("tool_calls")),
                }
            )
            messages.append(message)

            tool_calls = message.get("tool_calls") or []
            if not tool_calls:
                from m3_diagnosis import extract_json_object

                parsed = extract_json_object(message.get("content"))
                if parsed is None:
                    diagnosis = normalize_diagnosis(
                        None,
                        fallback_summary=str(message.get("content") or "模型未返回结构化诊断。")[:3000],
                    )
                else:
                    diagnosis = normalize_diagnosis(parsed)
                return {"diagnosis": diagnosis, "status": "completed", "trace": trace, "usage": usage_total, "model": model_name}

            for call in tool_calls:
                if tool_calls_used >= max_tool_calls:
                    diagnosis = normalize_diagnosis(
                        None,
                        fallback_summary="已达到 Agent 最大工具调用次数，为避免无限查询而停止；请人工继续核查。",
                    )
                    diagnosis["recommended_action"] = "manual_handoff"
                    trace.append({"type": "limit_reached", "limit": "max_tool_calls"})
                    return {"diagnosis": diagnosis, "status": "blocked", "trace": trace, "usage": usage_total, "model": model_name}

                function = call.get("function") or {}
                name = function.get("name") or ""
                arguments = _parse_arguments(function.get("arguments"))
                tool_started = time.perf_counter()
                try:
                    result = await gateway.call_tool(name, arguments)
                    ok = bool(result.get("ok", True)) if isinstance(result, dict) else True
                    failure_reason = None if ok else result.get("error")
                except Exception as exc:  # noqa: BLE001 - 超时/工具异常作为 observation 回传。
                    result = {"ok": False, "error_code": "TOOL_TIMEOUT_OR_EXCEPTION", "error": str(exc)}
                    ok = False
                    failure_reason = str(exc)

                tool_calls_used += 1
                trace.append(
                    {
                        "type": "tool_call",
                        "round": round_index,
                        "tool": name,
                        "arguments": arguments,
                        "ok": ok,
                        "result": result,
                        "failure_reason": failure_reason,
                        "duration_ms": round((time.perf_counter() - tool_started) * 1000, 2),
                    }
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id") or f"call-{tool_calls_used}",
                        "content": json.dumps(result, ensure_ascii=False, default=str)[:12000],
                    }
                )

        diagnosis = normalize_diagnosis(
            None,
            fallback_summary="已达到 Agent 最大推理轮数，仍未形成可靠结论，转人工处理。",
        )
        diagnosis["recommended_action"] = "manual_handoff"
        trace.append({"type": "limit_reached", "limit": "max_rounds"})
        return {"diagnosis": diagnosis, "status": "blocked", "trace": trace, "usage": usage_total, "model": model_name}

    try:
        return await asyncio.wait_for(run(), timeout=overall_timeout)
    except asyncio.TimeoutError:
        diagnosis = normalize_diagnosis(
            None,
            fallback_summary="Agent 整体诊断超时，已停止并转人工；已获取的工具轨迹可用于继续排查。",
        )
        diagnosis["recommended_action"] = "manual_handoff"
        return {"diagnosis": diagnosis, "status": "failed", "trace": trace, "usage": usage_total, "model": model_name}
    finally:
        if own_gateway:
            close = getattr(gateway, "aclose", None)
            if close:
                await close()
