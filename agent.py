import os
import requests
import json
from time import perf_counter
from uuid import uuid4
from diagnostics import log_event
from tool_specs import TOOL_SPECS
from tool_calling import execute_tool_call


def stream_agent(question):
    result = yield from _run_agent(question, streaming=True)
    yield "result", result


def run_agent(question):
    generator = _run_agent(question, streaming=False)
    try:
        next(generator)
    except StopIteration as finished:
        return finished.value
    raise RuntimeError("普通问答意外产生流式事件")


def _stream_model(payload, api_key):
    message = {"role": "assistant", "content": ""}
    calls = {}
    finish_reason = usage = None
    with requests.post(
        "https://api.deepseek.com/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        json={**payload, "stream": True},
        timeout=60,
        stream=True,
    ) as response:
        response.raise_for_status()
        for line in response.iter_lines(chunk_size=256):
            if not line.startswith(b"data:"):
                continue
            data = line[5:].strip()
            if data == b"[DONE]":
                if finish_reason not in {"stop", "tool_calls", "length"}:
                    raise ValueError("模型流缺少有效的结束原因")
                if calls:
                    message["tool_calls"] = [calls[index] for index in sorted(calls)]
                    if finish_reason != "tool_calls" or any(
                        not call["id"] or not call["function"]["name"]
                        for call in message["tool_calls"]
                    ):
                        raise ValueError("模型流的工具调用不完整")
                elif finish_reason == "tool_calls":
                    raise ValueError("模型流缺少工具调用")
                return {"choices": [{"message": message, "finish_reason": finish_reason}], "usage": usage}
            chunk = json.loads(data)
            usage = chunk.get("usage") or usage
            choices = chunk.get("choices") or []
            if not choices:
                continue
            choice = choices[0]
            finish_reason = choice.get("finish_reason") or finish_reason
            delta = choice.get("delta") or {}
            content = delta.get("content")
            if content:
                message["content"] += content
                yield "delta", {"text": content}
            for fragment in delta.get("tool_calls") or []:
                call = calls.setdefault(fragment["index"], {
                    "id": "", "type": "function", "function": {"name": "", "arguments": ""},
                })
                call["id"] += fragment.get("id") or ""
                function = fragment.get("function") or {}
                for key in ("name", "arguments"):
                    call["function"][key] += function.get(key) or ""
    raise ValueError("模型流在结束信号前中断")


def _run_agent(question, *, streaming):
    tool_history = []
    request_id = uuid4().hex
    if not isinstance(question, str):
        return {"ok": False, "data": None, "error": "问题必须是字符串", "tool_calls": tool_history}

    question = question.strip()
    if not question:
        return {"ok": False, "data": None, "error": "问题不能为空", "tool_calls": tool_history}

    api_key = os.getenv("DEEPSEEK_API_KEY")
    if not api_key:
        return {"ok": False, "data": None, "error": "未找到DEEPSEEK_API_KEY", "tool_calls": tool_history}


    payload = {
        "model": "deepseek-flash",
        "thinking": {"type": "disabled"},
        "messages": [
            {
    "role": "system",
    "content": (
        "你是技术支持助手，目前有五个工具："
        "get_ticket按编号查询一张虚构工单；"
        "list_tickets按状态筛选虚构工单列表；"
        "search_docs检索本地FastAPI资料；"
        "find_request_evidence按请求编号查询模拟校验日志；"
        "replay_request_fix对明确字段别名修正当前测试请求并进行本地校验复测。"
        "查询指定编号的工单使用get_ticket，按状态列出工单使用list_tickets。"
        "解释FastAPI用法必须先使用search_docs。"
        "如果检索问题依赖工单内容，先查询工单，拿到结果后再检索。"
        "用户提供request_id或要求查询请求日志时，先调用find_request_evidence；只有证据明确对应已知字段别名时，才调用replay_request_fix。缺少真实值、格式仍无效或不属于已知映射时，要说明需要用户补充或修改客户端，不能编造值。资料不足时明确说明，不补写没有依据的处理步骤。"
        "工具返回失败时如实说明，不编造结果。"
        "回答中的工单信息必须来自工单结果，技术说明必须依据检索片段。"
        "引用资料时写出检索结果中的source和chunk_id。"
        "你不能修改工单状态、数据库或业务客户端代码；本地复测成功只代表当前测试请求通过校验，不代表真实线上重发或客户端代码已彻底修复。"
        "最终回答保持简短：工单状态一行、相关资料最多三点，附来源和片段编号；不要复制整段代码。"
    ),
},
           {
    "role": "user",
    "content": (
        question
    ),
},
        ],
        "tools": TOOL_SPECS,
        "max_tokens": 1024,
    }

    max_rounds = 4
    max_tool_calls = 4
    tool_calls_used = 0   

    for round_no in range(1, max_rounds + 1):
        model_started = perf_counter()

        try:
            if streaming:
                yield "round", {"round": round_no}
                body = yield from _stream_model(payload, api_key)
            else:
                response = requests.post(
                    "https://api.deepseek.com/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json=payload,
                    timeout=60,
                )
                response.raise_for_status()
            
                body = response.json()
        except (requests.exceptions.RequestException, ValueError, TypeError, KeyError, AttributeError) as exc:
            log_event("model_call", request_id=request_id, round=round_no, ok=False,
                      error_type=type(exc).__name__,
                      elapsed_ms=round((perf_counter() - model_started) * 1000, 1))
            return {
                "ok": False,
                "data": None,
                "error": f"模型请求失败：{type(exc).__name__}",
                "tool_calls": tool_history
            }
        if not isinstance(body, dict):
            return {"ok": False, "data": None, "error": "模型响应必须是对象", "tool_calls": tool_history}
        usage = body.get("usage")
        tokens = usage.get("total_tokens") if isinstance(usage, dict) else None
        log_event("model_http_response", request_id=request_id, round=round_no,
                  elapsed_ms=round((perf_counter() - model_started) * 1000, 1),
                  total_tokens=tokens if type(tokens) is int else None)

        choices = body.get("choices")
        if not isinstance(choices, list) or not choices:
            return {"ok": False, "data": None, "error": "模型响应缺少有效choices", "tool_calls": tool_history}

        choice = choices[0]

        if not isinstance(choice, dict):
            return {"ok": False, "data": None, "error": "模型候选必须是对象", "tool_calls": tool_history}

        message = choice.get("message")

        if not isinstance(message, dict):
            return {"ok": False, "data": None, "error": "模型响应缺少有效message", "tool_calls": tool_history}
        if choice.get("finish_reason") == "length":
            return {"ok": False, "data": None, "error": "模型输出达到长度上限", "tool_calls": tool_history}

        payload["messages"].append(message)
        tool_calls = message.get("tool_calls") or []

        if not tool_calls:
            answer = message.get("content")
            if not isinstance(answer, str) or not answer.strip():
                return {"ok": False, "data": None, "error": "模型未返回有效回答", "tool_calls": tool_history}

            return {"ok": True, "data": answer, "error": None, "tool_calls": tool_history}

        if streaming:
            yield "clear", {}
        if round_no == max_rounds:
            return {"ok": False, "data": None, "error": "达到模型请求轮数上限，任务尚未完成", "tool_calls": tool_history}
        for call in tool_calls:
            if tool_calls_used >= max_tool_calls:
                return {
                    "ok": False,
                    "data": None,
                    "error": "达到工具执行次数上限，任务尚未完成",
                    "tool_calls": tool_history
                }

            tool_calls_used += 1  
            function_info = call["function"]
            tool_started = perf_counter()
            result = execute_tool_call(
                function_info["name"], function_info["arguments"]
            )
            tool_history.append({ 
                "round": round_no,
                "name": function_info["name"],
                "arguments_json": function_info["arguments"],
                "result": result,
            })
            if streaming:
                yield "tool", tool_history[-1]
            log_event("tool_call", request_id=request_id, round=round_no,
                      tool_call_id=call["id"], tool=function_info["name"], ok=result["ok"],
                      elapsed_ms=round((perf_counter() - tool_started) * 1000, 1))
            payload["messages"].append({
                "role": "tool",
                "tool_call_id": call["id"],
                "content": json.dumps(result, ensure_ascii=False),
            })

def main():
    question = input("请输入你的问题：")
    agent_result = run_agent(question)
    if agent_result["ok"]:
        print("最终回答：", agent_result["data"])
    else:
        print("执行未完成：", agent_result["error"])


if __name__ == "__main__":
    main()
