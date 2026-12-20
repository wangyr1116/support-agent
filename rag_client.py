"""RAG 检索 HTTP 客户端；检索失败不能抹掉已经拿到的门户证据。"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from trace_context import REQUEST_ID_HEADER, tracing_headers


def search_runbook(question: str, top_k: int = 4, timeout: float = 8.0) -> dict:
    base_url = (os.getenv("RAG_BASE_URL") or "http://127.0.0.1:8000").rstrip("/")
    body = json.dumps({"question": question, "top_k": top_k}).encode("utf-8")
    request = urllib.request.Request(
        f"{base_url}/search",
        data=body,
        headers=tracing_headers({
            "Content-Type": "application/json",
            "Accept": "application/json",
        }),
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
            upstream_request_id = response.headers.get(REQUEST_ID_HEADER)
        if isinstance(data, dict) and upstream_request_id:
            # 不改变检索结果主体，只在传输元数据中补充 RAG 响应 trace。
            data["_trace"] = {"request_id": upstream_request_id, "service": "rag-qa-system"}
        return {"ok": True, "data": data, "error": None}
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return {"ok": False, "data": None, "error": f"RAG 检索失败：{exc}"}
