"""M5 P1B 跨服务 X-Request-ID 验收。

真实启动：
- API Portal :8031（MySQL api_portal_m5）
- RAG        :8032（临时 SQLite 知识库）
- Support    :8033（临时 SQLite 诊断库）

然后：
1. 制造一笔超额退款失败并取得门户 request_id；
2. 通过 Support API 创建工单并运行 workflow；
3. 断言 Portal JSONL 与 RAG JSONL 中存在同一 trace；
4. 启动真实 MCP stdio Server 查询工单，断言 MCP 子进程也把 trace 传到 Portal。
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
LEARNING_ROOT = ROOT.parent
PORTAL_ROOT = LEARNING_ROOT / "api-portal"
RAG_ROOT = LEARNING_ROOT / "rag-qa-system"
PORTAL_PY = PORTAL_ROOT / ".venv" / "Scripts" / "python.exe"
RAG_PY = RAG_ROOT / ".venv" / "Scripts" / "python.exe"

PORTAL_URL = "http://127.0.0.1:8031"
RAG_URL = "http://127.0.0.1:8032"
SUPPORT_URL = "http://127.0.0.1:8033"
RUN_ID = time.strftime("%Y%m%d%H%M%S")
TRACE_ID = f"m5-cross-{RUN_ID}"
MCP_TRACE_ID = f"m5-mcp-{RUN_ID}"
ORDER_NO = f"M5-CROSS-{RUN_ID}"

PORTAL_LOG = PORTAL_ROOT / "data" / "m5_cross_trace_portal.jsonl"
RAG_LOG = RAG_ROOT / "data" / "m5_cross_trace_rag.jsonl"
RAG_DB = RAG_ROOT / "data" / f"m5_cross_rag_{RUN_ID}.db"
SUPPORT_DB = ROOT / "data" / f"m5_cross_support_{RUN_ID}.db"


def wait_port(port: int, timeout: float = 120.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket() as sock:
            sock.settimeout(0.5)
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return True
        time.sleep(0.3)
    return False


def http(method: str, url: str, *, headers: dict | None = None, payload: dict | None = None):
    data = None
    request_headers = dict(headers or {})
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request_headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=request_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read().decode("utf-8")
            body = json.loads(raw) if raw else {}
            return response.status, {k.lower(): v for k, v in response.headers.items()}, body
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw)
        except json.JSONDecodeError:
            body = {"raw": raw}
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, body


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return rows


def run_setup() -> None:
    env = os.environ.copy()
    env.update({
        "DB_NAME": f"api_portal_m5_link_{RUN_ID}",
        "DB_PORT": "3307",
        "DB_HOST": "127.0.0.1",
        "DB_USER": "root",
        "DB_PASSWORD": "",
    })
    code = """
from app.db import init_db, connect
from app.m5_async_refunds import init_m5_schema
from app.m5_jobs import init_job_schema
init_db(); init_m5_schema(); init_job_schema()
with connect() as c:
    with c.cursor() as cur:
        cur.execute('''
            INSERT INTO sandbox_orders
              (order_no,status,total_amount_minor,refunded_amount_minor,currency)
            VALUES (%s,'paid',1000,0,'CNY')
            ON DUPLICATE KEY UPDATE order_no=VALUES(order_no)
        ''', (os.environ["M5_CROSS_ORDER"],))
    c.commit()
print('setup ok')
"""
    env["M5_CROSS_ORDER"] = ORDER_NO
    result = subprocess.run(
        [str(PORTAL_PY), "-c", "import os;" + code],
        cwd=PORTAL_ROOT, env=env, capture_output=True, text=True, timeout=120,
    )
    if result.returncode != 0:
        raise RuntimeError(f"portal setup failed: {result.stdout}\n{result.stderr}")


def start_process(name: str, cmd: list[str], cwd: Path, env: dict) -> subprocess.Popen:
    log_file = ROOT / "data" / f"m5_cross_{name}.log"
    log_handle = log_file.open("w", encoding="utf-8")
    process = subprocess.Popen(
        cmd, cwd=cwd, env=env, stdout=log_handle, stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
    )
    process._log_handle = log_handle  # type: ignore[attr-defined]
    return process


async def verify_mcp(ticket_id: str) -> dict:
    from trace_context import request_id_var
    from m3_agent import McpToolGateway

    request_id_var.set(MCP_TRACE_ID)
    async with McpToolGateway(tool_timeout=30) as gateway:
        return await gateway.call_tool("get_ticket", {"ticket_id": ticket_id})


def main() -> int:
    PORTAL_LOG.unlink(missing_ok=True)
    RAG_LOG.unlink(missing_ok=True)
    RAG_DB.unlink(missing_ok=True)
    SUPPORT_DB.unlink(missing_ok=True)

    run_setup()
    base_env = os.environ.copy()
    base_env["M5_WEBHOOK_URL"] = ""  # 此用例专测商家主动查单兜底
    base_env.update({
        "DB_NAME": f"api_portal_m5_link_{RUN_ID}",
        "DB_PORT": "3307",
        "DB_HOST": "127.0.0.1",
        "DB_USER": "root",
        "DB_PASSWORD": "",
        "M5_LOG_FILE": str(PORTAL_LOG),
        "M5_CHANNEL_BASE_URL": "http://127.0.0.1:8022",
        "M5_LOG_LEVEL": "INFO",
        "PYTHONUNBUFFERED": "1",
    })
    portal = start_process(
        "portal",
        [str(PORTAL_PY), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8031"],
        PORTAL_ROOT, base_env,
    )

    rag_env = os.environ.copy()
    rag_env.update({
        "RAG_CORPUS": "refund",
        "RAG_KNOWLEDGE_PERSIST": "1",
        "RAG_KNOWLEDGE_DB": str(RAG_DB),
        "RAG_TRACE_LOG": str(RAG_LOG),
        "PYTHONUNBUFFERED": "1",
    })
    rag = start_process(
        "rag",
        [str(RAG_PY), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8032"],
        RAG_ROOT, rag_env,
    )

    support_env = os.environ.copy()
    support_env.update({
        "PORTAL_BASE_URL": PORTAL_URL,
        "RAG_BASE_URL": RAG_URL,
        "M2_DB_PATH": str(SUPPORT_DB),
        "PYTHONUNBUFFERED": "1",
    })
    # 验收脚本自身也会直接启动 MCP stdio 子进程，需要同样的门户地址。
    os.environ.update(support_env)
    support = start_process(
        "support",
        [sys.executable, "-m", "uvicorn", "api:app", "--host", "127.0.0.1", "--port", "8033"],
        ROOT, support_env,
    )

    channel = start_process("channel", [str(PORTAL_PY), "-m", "uvicorn", "app.main:m5_channel_app", "--host", "127.0.0.1", "--port", "8022"], PORTAL_ROOT, base_env)
    checks = []

    def record(name: str, ok: bool, detail: dict):
        checks.append({"check": name, "passed": bool(ok), **detail})
        print(f"{'PASS' if ok else 'FAIL'} {name}: {json.dumps(detail, ensure_ascii=False, default=str)[:900]}")
        if not ok:
            raise AssertionError(name)

    try:
        if not wait_port(8031, 60):
            raise RuntimeError("portal did not start; see data/m5_cross_portal.log")
        if not wait_port(8032, 180):
            raise RuntimeError("rag did not start; see data/m5_cross_rag.log")
        if not wait_port(8033, 60):
            raise RuntimeError("support did not start; see data/m5_cross_support.log")

        order_no = ORDER_NO
        status, headers, failure_body = http(
            "POST",
            f"{PORTAL_URL}/api/sandbox/refunds",
            headers={"Idempotency-Key": f"m5-cross-{RUN_ID}", "X-Request-ID": TRACE_ID},
            payload={"order_no": order_no, "amount_minor": 999999, "currency": "CNY"},
        )
        request_id = failure_body.get("request_id")
        record("portal_failure_seeded", status == 422 and bool(request_id),
               {"status": status, "request_id": request_id, "error": failure_body.get("error_code")})

        status, headers, ticket_body = http(
            "POST",
            f"{SUPPORT_URL}/api/m3/tickets",
            headers={"X-Request-ID": TRACE_ID},
            payload={
                "description": "M5 跨服务 trace 验收：超额退款失败",
                "request_id": request_id,
                "order_no": order_no,
            },
        )
        ticket_id = (ticket_body.get("data") or {}).get("ticket_id")
        record("support_create_ticket_trace_header",
               status == 200 and headers.get("x-request-id") == TRACE_ID and bool(ticket_id),
               {"status": status, "ticket_id": ticket_id, "trace": headers.get("x-request-id")})

        status, run_headers, run_body = http(
            "POST",
            f"{SUPPORT_URL}/api/m3/tickets/{ticket_id}/runs",
            headers={"X-Request-ID": TRACE_ID},
            payload={"mode": "workflow", "execute_replay": False},
        )
        record("support_workflow_completed_for_trace",
               status == 200 and run_body.get("ok") is True,
               {"status": status, "response_keys": list(run_body.keys()),
                "run_status": (run_body.get("data") or {}).get("status")})

        if not wait_port(8022, 20):
            raise RuntimeError("mock channel unavailable")
        async_order = f"M5-LINK-{RUN_ID}"
        status, _, _ = http("POST", f"{PORTAL_URL}/api/m5/orders", payload={"order_no": async_order, "total_amount_minor": 10000})
        assert status == 200
        subprocess.run([str(PORTAL_PY), "-m", "app.channel_faults", f"m5-link-{RUN_ID}", "--response", "504"],
                       cwd=PORTAL_ROOT, env=base_env, check=True, timeout=15)
        status, _, body = http("POST", f"{PORTAL_URL}/api/m5/refunds", headers={"Idempotency-Key": f"m5-link-{RUN_ID}"}, payload={"order_no": async_order, "amount_minor": 3000})
        assert status == 200
        refund_id = body["data"]["refund_id"]
        status, _, body = http("POST", f"{PORTAL_URL}/api/m5/refunds/{refund_id}/submit")
        record("async_unknown_creates_incident", status == 200 and body["data"]["status"] == "unknown", {"refund": refund_id})
        http("POST", f"{PORTAL_URL}/api/m5/refunds/{refund_id}/submit")
        _, _, listed = http("GET", f"{SUPPORT_URL}/api/m3/tickets")
        linked = [t for t in listed["data"] if t.get("refund_id") == refund_id and t.get("ticket_kind") == "async_refund"]
        record("async_incident_deduplicated", len(linked) == 1, {"count": len(linked)})
        linked_id = linked[0]["ticket_id"]
        _, _, evidence = http("GET", f"{PORTAL_URL}/api/tickets/{linked_id}")
        record("async_incident_evidence", bool(evidence["data"]["async_refund_evidence"]["attempts"]), {})
        _, _, first_run = http("POST", f"{SUPPORT_URL}/api/m3/tickets/{linked_id}/runs", payload={"mode":"workflow"})
        _, _, first_ticket = http("GET", f"{PORTAL_URL}/api/tickets/{linked_id}")
        record("async_active_stays_investigating", first_run.get("ok") and first_ticket["data"]["status"] == "investigating", {})
        _, _, final = http("POST", f"{PORTAL_URL}/api/m5/refunds/{refund_id}/query")
        deadline = time.monotonic() + 15
        while final["data"]["status"] in {"processing", "unknown"} and time.monotonic() < deadline:
            time.sleep(0.5)
            _, _, final = http("POST", f"{PORTAL_URL}/api/m5/refunds/{refund_id}/query")
        record("async_original_refund_settled", final["data"]["status"] == "succeeded", {})
        _, _, run = http("POST", f"{SUPPORT_URL}/api/m3/tickets/{linked_id}/runs", payload={"mode":"hybrid"})
        _, _, ready = http("GET", f"{PORTAL_URL}/api/tickets/{linked_id}")
        record("async_terminal_ready_for_confirmation", run.get("ok") and ready["data"]["status"] == "pending_user_verification", {"status": ready["data"]["status"]})
        _, _, closed = http("POST", f"{PORTAL_URL}/api/tickets/{linked_id}/verification", payload={"result":"confirmed"})
        record("async_incident_confirmed", closed["data"]["status"] == "resolved", {})

        portal_rows = read_jsonl(PORTAL_LOG)
        trace_portal = [row for row in portal_rows if row.get("request_id") == TRACE_ID]
        portal_paths = {row.get("path") for row in trace_portal}
        record("portal_receives_support_trace",
               any("/api/tickets" in path for path in portal_paths)
               and any(path.endswith("/failure") for path in portal_paths),
               {"paths": sorted(p for p in portal_paths if p)})

        rag_rows = read_jsonl(RAG_LOG)
        trace_rag = [row for row in rag_rows if row.get("request_id") == TRACE_ID and row.get("path") == "/search"]
        record("rag_receives_support_trace",
               len(trace_rag) >= 1 and trace_rag[0].get("status_code") == 200,
               {"rag_calls": trace_rag})

        mcp_result = asyncio.run(verify_mcp(ticket_id))
        # MCP 子进程调用结束后，Portal 日志异步落盘稍等。
        time.sleep(1.0)
        portal_rows = read_jsonl(PORTAL_LOG)
        mcp_portal = [
            row for row in portal_rows
            if row.get("request_id") == MCP_TRACE_ID and f"/api/tickets/{ticket_id}" in row.get("path", "")
        ]
        record("mcp_subprocess_trace_propagates_to_portal",
               isinstance(mcp_result, dict) and mcp_result.get("ok", True) is not False
               and len(mcp_portal) >= 1,
               {"mcp_result_ok": mcp_result.get("ok") if isinstance(mcp_result, dict) else None,
                "portal_logs": mcp_portal[:2]})

    finally:
        for process in (support, rag, portal, channel):
            try:
                process.terminate()
                process.wait(timeout=10)
            except Exception:
                process.kill()
            handle = getattr(process, "_log_handle", None)
            if handle:
                handle.close()

    report = {
        "schema": "m5-cross-service-trace-v1",
        "trace_id": TRACE_ID,
        "mcp_trace_id": MCP_TRACE_ID,
        "ticket_id": locals().get("ticket_id"),
        "passed": sum(1 for item in checks if item["passed"]),
        "total": len(checks),
        "checks": checks,
    }
    output = ROOT / "data" / "m5_cross_service_trace.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"saved: {output}")
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
