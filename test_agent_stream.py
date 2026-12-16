import json
from unittest.mock import patch

from fastapi.testclient import TestClient

from api import app


def chunk(delta, finish_reason=None):
    return b"data: " + json.dumps({
        "choices": [{"delta": delta, "finish_reason": finish_reason}],
    }).encode("utf-8")


class FakeModelStream:
    def __init__(self, *lines):
        self.lines = lines
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True

    def raise_for_status(self):
        pass

    def iter_lines(self, **kwargs):
        return iter(self.lines)


def read_events(response):
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    return [
        (event.removeprefix("event: "), json.loads(data.removeprefix("data: ")))
        for event, data in [frame.splitlines() for frame in response.text.strip().split("\n\n")]
    ]


def main():
    client = TestClient(app)
    tool_round = FakeModelStream(
        chunk({"tool_calls": [{"index": 0, "id": "call_1", "function": {
            "name": "get_ticket", "arguments": '{"ticket_id":',
        }}]}),
        chunk({"tool_calls": [{"index": 0, "function": {"arguments": ' "T1001"}'}}]}, "tool_calls"),
        b"data: [DONE]",
    )
    answer_round = FakeModelStream(
        chunk({"content": "工单"}), chunk({"content": "处理中"}, "stop"), b"data: [DONE]",
    )
    ticket = {"ok": True, "data": {"ticket_id": "T1001"}}
    with (
        patch.dict("os.environ", {"DEEPSEEK_API_KEY": "test-key"}),
        patch("agent.requests.post", side_effect=[tool_round, answer_round]) as post,
        patch("agent.execute_tool_call", return_value=ticket) as execute,
    ):
        events = read_events(client.post("/ask/stream", json={"question": "T1001 怎样了？"}))
    assert [event for event, _ in events] == ["round", "clear", "tool", "round", "delta", "delta", "result"]
    execute.assert_called_once_with("get_ticket", '{"ticket_id": "T1001"}')
    assert all(call.kwargs["stream"] and call.kwargs["json"]["stream"] for call in post.call_args_list)
    assert events[-1][1]["data"] == "工单处理中"
    assert events[-1][1]["tool_calls"] == [events[2][1]]
    assert tool_round.closed and answer_round.closed

    interrupted = FakeModelStream(chunk({"content": "部分内容"}))
    with patch.dict("os.environ", {"DEEPSEEK_API_KEY": "test-key"}), patch("agent.requests.post", return_value=interrupted):
        events = read_events(client.post("/ask/stream", json={"question": "继续"}))
    assert events[-2] == ("delta", {"text": "部分内容"})
    assert not events[-1][1]["ok"]
    assert interrupted.closed
    print("SSE 工具参数分片、增量输出和中断测试通过")


if __name__ == "__main__":
    main()
