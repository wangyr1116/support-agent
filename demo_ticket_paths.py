"""Reproduce the two T1001 paths through /ask without an external model."""

import json
from unittest.mock import Mock, patch

import requests
from fastapi.testclient import TestClient

from api import app


QUESTION = "先查询 T1001，再根据工单标题检索相关 FastAPI 资料。"


def tool_message(call_id, name, arguments):
    return {
        "role": "assistant",
        "tool_calls": [{
            "id": call_id,
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)},
        }],
    }


def run_demo(client, *, timeout):
    def post(url, *, json, **kwargs):
        if url.endswith("/search"):
            assert json["question"] == "FastAPI 接口返回 422"
            if timeout:
                raise requests.exceptions.Timeout
            return Mock(**{"json.return_value": {"results": [{
                "source": "demo/validation.md",
                "chunk_id": 0,
                "chunk": "示例资料：检查请求参数和请求体是否符合接口定义。",
            }]}})

        assert url == "https://api.deepseek.com/chat/completions"
        messages = json["messages"]
        tools = [message for message in messages if message["role"] == "tool"]
        if not tools:
            message = tool_message("ticket", "get_ticket", {"ticket_id": "T1001"})
        elif len(tools) == 1:
            ticket = decode_result(tools[0])
            assert ticket["status"] == "处理中"
            message = tool_message("docs", "search_docs", {"question": ticket["title"]})
        else:
            result = decode_result(tools[1], wrapped=True)
            assert result["ok"] is not timeout
            answer = "资料检索请求超时。" if timeout else "可检查请求参数和请求体是否符合接口定义。"
            message = {"role": "assistant", "content": f"T1001 当前处理中。{answer}"}
        return Mock(**{"json.return_value": {"choices": [{"message": message}]}})

    with patch.dict("os.environ", {"DEEPSEEK_API_KEY": "demo-only"}):
        with patch("requests.post", side_effect=post):
            response = client.post("/ask", json={"question": QUESTION})
    response.raise_for_status()
    body = response.json()
    assert body["ok"] is True, body
    ticket, docs = body["tool_calls"]
    assert ticket["name"] == "get_ticket" and ticket["result"]["data"]["ticket_id"] == "T1001"
    assert docs["name"] == "search_docs" and docs["result"]["ok"] is not timeout
    if timeout:
        assert docs["result"]["error"] == "资料检索请求超时"
    else:
        assert docs["result"]["data"]["results"]
    return body


def decode_result(message, *, wrapped=False):
    result = json.loads(message["content"])
    return result if wrapped else result["data"]


if __name__ == "__main__":
    with TestClient(app) as client:
        for timeout in (False, True):
            result = run_demo(client, timeout=timeout)
            print(f"\n{'检索超时' if timeout else '正常检索'}")
            print(json.dumps(result, ensure_ascii=False, indent=2))
