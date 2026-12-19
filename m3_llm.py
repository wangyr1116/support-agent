"""M3 动态 Tool Calling 模型客户端。

模型只能选择 M3 暴露的只读工具；本模块不处理退款写操作、金额或幂等参数。
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

ENDPOINT = "https://api.deepseek.com/chat/completions"
DEFAULT_MODEL = "deepseek-chat"


class LLMCallError(RuntimeError):
    pass


def chat_completion(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    *,
    timeout: float = 45.0,
    temperature: float = 0.1,
) -> dict[str, Any]:
    api_key = os.getenv("DEEPSEEK_API_KEY")
    if not api_key:
        raise LLMCallError("未配置 DEEPSEEK_API_KEY")

    payload: dict[str, Any] = {
        "model": os.getenv("DEEPSEEK_MODEL") or DEFAULT_MODEL,
        "temperature": temperature,
        "messages": messages,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"

    request = urllib.request.Request(
        ENDPOINT,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise LLMCallError(f"HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise LLMCallError(str(exc)) from exc

    try:
        message = body["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMCallError("模型响应结构不完整") from exc

    return {
        "message": message,
        "model": body.get("model") or payload["model"],
        "usage": body.get("usage") or {},
    }
