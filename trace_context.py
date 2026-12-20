"""Support 服务跨 HTTP/MCP 调用的请求关联上下文。

不依赖 OpenTelemetry：
- FastAPI 入口复用或生成 X-Request-ID；
- Portal/RAG HTTP client 自动透传；
- MCP stdio 子进程通过 M5_REQUEST_ID 环境变量继承一次诊断的 trace。
"""

from __future__ import annotations

import os
import re
import uuid
import contextvars
from datetime import datetime
from typing import Any

from fastapi import FastAPI, Request

REQUEST_ID_HEADER = "X-Request-ID"
REQUEST_ID_ENV = "M5_REQUEST_ID"
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "support_request_id", default=None
)


def generate_request_id() -> str:
    return f"support-{datetime.now().strftime('%Y%m%d%H%M%S%f')}-{uuid.uuid4().hex[:12]}"


def normalize_request_id(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip()
    return value if REQUEST_ID_PATTERN.fullmatch(value) else None


def get_request_id() -> str | None:
    return request_id_var.get()


def set_request_id(request_id: str | None) -> str | None:
    if request_id:
        request_id_var.set(request_id)
    return request_id_var.get()


def init_from_env() -> str | None:
    """MCP Server 子进程启动时继承父进程的诊断请求 ID。"""
    return set_request_id(normalize_request_id(os.getenv(REQUEST_ID_ENV)))


def tracing_headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    headers = dict(extra or {})
    request_id = normalize_request_id(get_request_id())
    if request_id:
        headers[REQUEST_ID_HEADER] = request_id
    return headers


def mcp_subprocess_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(base_env or os.environ)
    request_id = normalize_request_id(get_request_id())
    if request_id:
        env[REQUEST_ID_ENV] = request_id
    return env


def instrument_fastapi(app: FastAPI) -> None:
    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next: Any):
        request_id = (
            normalize_request_id(request.headers.get(REQUEST_ID_HEADER))
            or generate_request_id()
        )
        token = request_id_var.set(request_id)
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        response.headers[REQUEST_ID_HEADER] = request_id
        return response
