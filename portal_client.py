"""Support Agent 访问 API 门户的唯一 HTTP 边界。

禁止在这里连接门户 MySQL；所有工单、证据、订单和复测状态都来自门户 API。
使用标准库 urllib，避免为跨服务脚本额外引入 requests 依赖。
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from trace_context import tracing_headers


class PortalUnavailable(RuntimeError):
    """门户连接失败、超时或返回非预期响应。"""


class PortalHTTPError(RuntimeError):
    def __init__(self, status_code: int, body: Any):
        super().__init__(f"Portal HTTP {status_code}: {body}")
        self.status_code = status_code
        self.body = body


class PortalClient:
    def __init__(self, base_url: str | None = None, timeout: float = 5.0):
        self.base_url = (base_url or os.getenv("PORTAL_BASE_URL") or "http://127.0.0.1:8010").rstrip("/")
        self.timeout = timeout

    def _request(self, method: str, path: str, **kwargs) -> Any:
        url = f"{self.base_url}{path}"
        params = kwargs.get("params")
        if params:
            url = f"{url}?{urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})}"

        body = None
        headers = {"Accept": "application/json"}
        if "json" in kwargs and kwargs["json"] is not None:
            body = json.dumps(kwargs["json"], ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if "headers" in kwargs:
            headers.update(kwargs["headers"])
        # 当前诊断链路 ID 优先，避免调用方传入旧 header 切断关联。
        headers.update(tracing_headers())

        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                error_body = json.loads(raw)
            except json.JSONDecodeError:
                error_body = {"raw_text": raw[:1000]}
            raise PortalHTTPError(exc.code, error_body) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise PortalUnavailable(str(exc)) from exc

        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {"raw_text": raw[:1000]}

    def list_tickets(self, status: str | None = None) -> list[dict[str, Any]]:
        result = self._request("GET", "/api/tickets", params={"status": status})
        return result.get("data", [])

    def get_ticket(self, ticket_id: str) -> dict[str, Any]:
        result = self._request("GET", f"/api/tickets/{ticket_id}")
        return result["data"]

    def get_failure(self, ticket_id: str) -> dict[str, Any]:
        result = self._request("GET", f"/api/tickets/{ticket_id}/failure")
        return result["data"]

    def get_order(self, order_no: str) -> dict[str, Any]:
        result = self._request("GET", f"/api/sandbox/orders/{order_no}")
        return result["data"]

    def list_refunds(self, order_no: str) -> list[dict[str, Any]]:
        if os.getenv("DEMO_DIALOG_TOKEN") and order_no.startswith("PAY-"):
            return self._request("GET", f"/lab/history/{order_no}")["data"]
        result = self._request("GET", f"/api/sandbox/orders/{order_no}/refunds")
        return result.get("data", [])

    def get_refund(self, refund_id: str) -> dict[str, Any]:
        if os.getenv("DEMO_DIALOG_TOKEN") and refund_id.startswith("M5R"):
            return self._request("GET", f"/api/m5/refunds/{refund_id}")["data"]
        result = self._request("GET", f"/api/sandbox/refunds/{refund_id}")
        return result["data"]

    def get_refund_by_idempotency_key(self, idempotency_key: str) -> dict[str, Any]:
        encoded = urllib.parse.quote(idempotency_key, safe="")
        result = self._request("GET", f"/api/sandbox/refunds/by-idempotency-key/{encoded}")
        return result["data"]

    def get_failure_by_request_id(self, request_id: str) -> dict[str, Any]:
        result = self._request("GET", f"/api/request-failures/{request_id}")
        return result["data"]

    def get_failure_by_idempotency_key(self, idempotency_key: str) -> dict[str, Any]:
        encoded = urllib.parse.quote(idempotency_key, safe="")
        result = self._request("GET", f"/api/request-failures/by-idempotency-key/{encoded}")
        return result["data"]

    def create_ticket(self, payload: dict[str, Any]) -> dict[str, Any]:
        result = self._request("POST", "/api/tickets", json=payload)
        return result["data"]

    def add_evidence_link(self, ticket_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        result = self._request(
            "POST", f"/api/tickets/{ticket_id}/evidence-links", json=payload
        )
        return result["data"]

    def start_run(self, ticket_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", f"/api/tickets/{ticket_id}/agent-runs", json=payload)

    def finalize_run(self, run_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", f"/api/agent/runs/{run_id}/finalize", json=payload)

    def execute_replay_case(self, payload: dict[str, Any]) -> dict[str, Any]:
        result = self._request("POST", "/api/agent/replay-cases/execute", json=payload)
        return result["data"]
