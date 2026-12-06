import json
from copy import deepcopy
from unittest.mock import Mock, patch

import requests

from agent import run_agent


def model_reply(content=None, *, call_id=None, name=None, arguments=None):
    message = {"role": "assistant", "content": content}
    if call_id is not None:
        message["tool_calls"] = [{
            "id": call_id,
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)},
        }]
    response = Mock()
    response.json.return_value = {"choices": [{
        "message": message,
        "finish_reason": "tool_calls" if call_id is not None else "stop",
    }]}
    return response


def check_workflow(rag_response, expected_search_result, final_answer):
    search_question = "FastAPI 接口返回 422"
    model_responses = iter([
        model_reply(call_id="ticket-1", name="get_ticket", arguments={"ticket_id": "T1001"}),
        model_reply(call_id="search-1", name="search_docs",
                    arguments={"question": search_question, "top_k": 2}),
        model_reply(final_answer),
    ])
    model_messages = []
    search_payloads = []

    def post(url, *, json, **kwargs):
        if url == "https://api.deepseek.com/chat/completions":
            model_messages.append(deepcopy(json["messages"]))
            return next(model_responses)
        assert url == "http://127.0.0.1:8000/search", url
        search_payloads.append(json)
        if isinstance(rag_response, Exception):
            raise rag_response
        return rag_response

    with patch.dict("os.environ", {"DEEPSEEK_API_KEY": "test-only"}):
        with patch("requests.post", side_effect=post):
            result = run_agent("查 T1001，并结合工单标题检索 FastAPI 资料。")

    assert len(model_messages) == 3
    assert search_payloads == [{"question": search_question, "top_k": 2}]
    assert result["ok"] is True and result["data"] == final_answer
    ticket, search = result["tool_calls"]
    assert (ticket["round"], ticket["name"]) == (1, "get_ticket")
    assert ticket["result"] == {
        "ok": True,
        "data": {"ticket_id": "T1001", "title": search_question, "status": "处理中",
                 "category": "request_validation"},
        "error": None,
    }
    assert (search["round"], search["name"]) == (2, "search_docs")
    assert search["result"] == expected_search_result
    for messages, call_id, record in [
        (model_messages[1], "ticket-1", ticket),
        (model_messages[2], "search-1", search),
    ]:
        assert messages[-1]["role"] == "tool"
        assert messages[-1]["tool_call_id"] == call_id
        assert json.loads(messages[-1]["content"]) == record["result"]


if __name__ == "__main__":
    data = {"results": [{"source": "fastapi.md", "chunk_id": 1, "text": "请求校验失败。"}]}
    success = Mock()
    success.json.return_value = data
    check_workflow(success, {"ok": True, "data": data, "error": None}, "工单处理中，已找到资料。")
    print("跨轮工单与资料检索验证通过")

    for failure, error in [
        (requests.exceptions.Timeout(), "资料检索请求超时"),
        (requests.exceptions.HTTPError(), "资料检索HTTP请求失败"),
        (requests.exceptions.JSONDecodeError("invalid", "", 0), "资料检索服务未返回有效JSON"),
    ]:
        response = Mock()
        if isinstance(failure, requests.exceptions.Timeout):
            response = failure
        elif isinstance(failure, requests.exceptions.HTTPError):
            response.raise_for_status.side_effect = failure
        else:
            response.json.side_effect = failure
        check_workflow(response, {"ok": False, "data": None, "error": error}, f"工单处理中。{error}。")
        print(f"跨轮故障回传验证通过：{error}")
