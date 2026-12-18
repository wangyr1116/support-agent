from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

import request_evidence
import task_store
import task_workflow
from api import app
from dispatcher import dispatch_tool
from request_evidence import (
    classify_failure,
    execute_http_replay,
    find_request_evidence,
    retest_demo_request,
)
from tool_specs import TOOL_SPECS


def test_domain_rules():
    assert find_request_evidence("req-001")["ticket_id"] == "T1001"
    assert find_request_evidence("req-001", "T1001") is not None
    assert find_request_evidence("req-001", "T9999") is None
    assert find_request_evidence("") is None

    fixed = retest_demo_request(find_request_evidence("req-001"))
    assert fixed["ok"] is True
    assert fixed["data"]["from"] == "email_address"
    assert fixed["data"]["to"] == "email"
    assert fixed["data"]["changed_fields"] == [
        {"from": "email_address", "to": "email"}
    ]
    assert fixed["data"]["corrected_payload"] == {
        "email": "demo@example.test"
    }

    invalid_format = retest_demo_request(find_request_evidence("req-002"))
    assert invalid_format["ok"] is False
    assert invalid_format["data"]["status"] == "invalid_value"
    assert invalid_format["data"]["changed_fields"] == []
    assert "格式" in invalid_format["error"]

    missing_value = retest_demo_request(find_request_evidence("req-003"))
    assert missing_value["ok"] is False
    assert missing_value["data"]["status"] == "need_input"
    assert missing_value["data"]["need_user_input"] is True
    assert "补充" in missing_value["error"]

    print("请求证据领域规则验证通过")


def test_non_validation_failures_are_not_auto_renamed():
    cases = [
        ({"status_code": 401, "detail": "Unauthorized"},
         "authentication_error", "check_credentials"),
        ({"status_code": 403, "detail": "Forbidden"},
         "authorization_error", "check_permission"),
        ({"status_code": 503, "detail": "connection timeout"},
         "upstream_or_connectivity", "diagnose_connectivity"),
        ({"status_code": 404, "detail": "Not Found"},
         "not_found", "verify_url_and_resource"),
        ({"status_code": 409, "detail": "Conflict"},
         "conflict", "check_resource_state"),
        ({"status_code": 429, "detail": "Too Many Requests"},
         "rate_limited", "backoff_and_retry"),
    ]

    for extra, failure_type, action in cases:
        evidence = {"request_id": "req-manual", "payload": {}, **extra}
        result = retest_demo_request(evidence)
        assert result["ok"] is False
        assert result["data"]["failure_type"] == failure_type
        assert result["data"]["repair_action"] == action
        assert result["data"]["auto_fixable"] is False
        assert "corrected_payload" not in result["data"]

    unknown_field = retest_demo_request({
        "request_id": "req-extra",
        "status_code": 422,
        "detail": "body.username: Extra inputs are not permitted",
        "payload": {"username": "demo"},
    })
    assert unknown_field["data"]["failure_type"] == "unknown_field"
    assert unknown_field["data"]["repair_action"] == "inspect_contract_or_user_input"

    assert classify_failure({"status_code": 422, "detail": "body.email: Field required"}) == "missing_field"
    print("非字段类故障分类与人工分流验证通过")


def test_http_replay_executor():
    def response_handler(request):
        if request.url.path == "/ok":
            return httpx.Response(200, json={"accepted": True, "email": request.content.decode()})
        if request.url.path == "/invalid":
            return httpx.Response(
                422,
                json={
                    "detail": [
                        {
                            "loc": ["body", "email"],
                            "msg": "value is not a valid email address",
                        }
                    ]
                },
            )
        if request.url.path == "/conflict":
            return httpx.Response(409, json={"detail": "Conflict"})
        raise AssertionError(f"unexpected path: {request.url.path}")

    transport = httpx.MockTransport(response_handler)

    ok = execute_http_replay(
        {"email": "demo@example.test"},
        endpoint_url="http://replay-test/ok",
        transport=transport,
    )
    assert ok["ok"] is True
    assert ok["data"]["http_status"] == 200
    assert ok["data"]["validation"] == "http_test_endpoint"
    assert ok["data"]["response_body"]["accepted"] is True

    invalid = execute_http_replay(
        {"email": "invalid"},
        endpoint_url="http://replay-test/invalid",
        transport=transport,
    )
    assert invalid["ok"] is False
    assert invalid["data"]["http_status"] == 422
    assert invalid["data"]["status"] == "invalid_value"
    assert invalid["data"]["repair_action"] == "ask_user_for_valid_value"

    conflict = execute_http_replay(
        {"email": "demo@example.test"},
        endpoint_url="http://replay-test/conflict",
        transport=transport,
    )
    assert conflict["ok"] is False
    assert conflict["data"]["failure_type"] == "conflict"
    assert conflict["data"]["repair_action"] == "check_resource_state"

    def unavailable_handler(request):
        raise httpx.ConnectError("connection refused")

    unavailable = execute_http_replay(
        {"email": "demo@example.test"},
        endpoint_url="http://replay-test/down",
        transport=httpx.MockTransport(unavailable_handler),
    )
    assert unavailable["ok"] is False
    assert unavailable["data"]["status"] == "http_endpoint_unavailable"
    assert unavailable["data"]["repair_action"] == "start_local_replay_endpoint"

    fixed = retest_demo_request(
        find_request_evidence("req-001"),
        replay_mode="http",
        endpoint_url="http://replay-test/ok",
        transport=transport,
    )
    assert fixed["ok"] is True
    assert fixed["data"]["http_status"] == 200
    assert fixed["data"]["changed_fields"] == [
        {"from": "email_address", "to": "email"}
    ]

    print("HTTP 复测状态码解析、异常分流和字段上下文验证通过")


def test_dispatcher_tools():
    names = [tool["function"]["name"] for tool in TOOL_SPECS]
    assert names == [
        "get_ticket",
        "search_docs",
        "list_tickets",
        "find_request_evidence",
        "replay_request_fix",
    ]

    found = dispatch_tool("find_request_evidence", {"request_id": "req-001"})
    assert found["ok"] is True
    assert found["data"]["request_id"] == "req-001"

    replayed = dispatch_tool(
        "replay_request_fix",
        {"request_id": "req-001", "ticket_id": "T1001"},
    )
    assert replayed["ok"] is True
    assert replayed["data"]["to"] == "email"

    need_input = dispatch_tool("replay_request_fix", {"request_id": "req-003"})
    assert need_input["ok"] is False
    assert need_input["data"]["status"] == "need_input"

    assert dispatch_tool("replay_request_fix", {})["ok"] is False
    assert dispatch_tool(
        "replay_request_fix",
        {"request_id": "req-001", "extra": 1},
    )["ok"] is False

    print("请求证据工具分发验证通过")


def test_api_persists_replay():
    client = TestClient(app)
    ticket_data = {
        "ticket_id": "T1001",
        "title": "FastAPI 接口返回 422",
        "status": "处理中",
        "category": "request_validation",
    }
    search_ok = {"ok": True, "data": {"results": []}, "error": None}

    with TemporaryDirectory() as folder:
        db_path = Path(folder) / "tasks.db"
        with patch.object(task_store, "DB_PATH", db_path):
            with patch.object(
                task_workflow,
                "dispatch_tool",
                return_value={"ok": True, "data": ticket_data, "error": None},
            ):
                with patch.object(
                    task_workflow,
                    "search_docs",
                    return_value=search_ok,
                ):
                    created = client.post("/ticket-tasks", json={"ticket_id": "T1001"})
                    assert created.status_code == 200
                    task_id = created.json()["task_id"]
                    task_url = f"/ticket-tasks/{task_id}"

                    evidence = client.post(
                        f"{task_url}/request-evidence",
                        json={"request_id": "req-001"},
                    )
                    assert evidence.status_code == 200
                    assert evidence.json()["ok"] is True

                    http_result = {
                        "ok": True,
                        "error": None,
                        "data": {
                            "status": "passed",
                            "http_status": 200,
                            "response_body": {"accepted": True},
                            "validation": "http_test_endpoint",
                            "repair_action": "rename_field_and_http_replay",
                            "message": "HTTP 复测通过",
                        },
                    }
                    with patch.object(
                        request_evidence,
                        "execute_http_replay",
                        return_value=http_result,
                    ) as http_mock:
                        replay = client.post(f"{task_url}/demo-retest")
                        assert replay.status_code == 200
                        replay_body = replay.json()
                        assert replay_body["ok"] is True
                        assert replay_body["data"]["http_status"] == 200
                        assert replay_body["data"]["from"] == "email_address"
                        assert http_mock.called

                    saved = client.get(task_url).json()
                    auto_retest = saved["data"]["ticket"]["auto_retest"]
                    assert auto_retest["ok"] is True
                    assert auto_retest["request_id"] == "req-001"
                    assert auto_retest["data"]["http_status"] == 200
                    assert auto_retest["data"]["corrected_payload"] == {
                        "email": "demo@example.test"
                    }

                    missing_task = client.post(
                        "/ticket-tasks", json={"ticket_id": "T1001"}
                    ).json()
                    missing_url = f"/ticket-tasks/{missing_task['task_id']}"
                    missing_evidence = client.post(
                        f"{missing_url}/request-evidence",
                        json={"request_id": "req-003"},
                    )
                    assert missing_evidence.json()["ok"] is True

                    missing_replay = client.post(f"{missing_url}/demo-retest")
                    missing_body = missing_replay.json()
                    assert missing_body["ok"] is False
                    assert missing_body["data"]["status"] == "need_input"

                    saved_missing = client.get(missing_url).json()
                    saved_auto = saved_missing["data"]["ticket"]["auto_retest"]
                    assert saved_auto["ok"] is False
                    assert saved_auto["data"]["need_user_input"] is True

    print("API 自动复测与结果持久化验证通过")


def test_live_validation_capture():
    with TemporaryDirectory() as folder, patch.object(task_store, "DB_PATH", Path(folder) / "tasks.db"):
        client = TestClient(app)
        failure = client.post(
            "/demo/test/users/T1001",
            json={"email_address": "demo@example.test", "unrelated": "discard this"},
        )
        assert failure.status_code == 422
        request_id = failure.json()["request_id"]
        assert failure.headers["X-Request-ID"] == request_id
        assert request_evidence.find_request_evidence(request_id, "T9999") is None
        captured = request_evidence.find_request_evidence(request_id, "T1001")
        assert captured["source"] == "local_validation"
        assert captured["payload"] == {"email_address": "demo@example.test"}
        assert "body.email" in captured["detail"]

        plain_failure = client.post("/demo/replay/users", json={})
        assert plain_failure.status_code == 422
        assert "X-Request-ID" not in plain_failure.headers


if __name__ == "__main__":
    test_live_validation_capture()
    test_domain_rules()
    test_non_validation_failures_are_not_auto_renamed()
    test_http_replay_executor()
    test_dispatcher_tools()
    test_api_persists_replay()
