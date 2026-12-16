"""Run a local browser demo of SSE and request replay without calling a model."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep
from unittest.mock import patch

import uvicorn

from api import app


def demo_model(payload, api_key):
    question = payload["messages"][-1]["content"]
    yield "delta", {"text": "已收到你的问题。"}
    sleep(1)
    if question == "演示断流":
        raise ValueError("模拟上游响应提前结束")
    yield "delta", {"text": "这是本地 SSE 演示。"}
    return {"choices": [{"message": {
        "role": "assistant", "content": "已收到你的问题。这是本地 SSE 演示。",
    }, "finish_reason": "stop"}]}


def main():
    demo_search = {"ok": True, "error": None, "data": {"results": [{
        "source": "本地演示资料", "chunk_id": 0, "chunk": "校验错误时检查请求体字段及其格式。",
    }]}}
    with (
        TemporaryDirectory() as folder,
        patch.dict(os.environ, {"DEEPSEEK_API_KEY": "offline-demo"}),
        patch("task_store.DB_PATH", Path(folder) / "tasks.db"),
        patch("agent._stream_model", side_effect=demo_model),
        patch("task_workflow.search_docs", return_value=demo_search),
        patch("api.generate_advice", return_value={
            "ok": True, "error": None, "data": {"advice": "请检查测试请求里的邮箱字段。"},
        }),
    ):
        uvicorn.run(app, host="127.0.0.1", port=8001)


if __name__ == "__main__":
    main()
