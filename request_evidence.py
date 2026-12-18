"""Read request logs and replay safe local request repairs.

The module separates evidence lookup, failure classification, repair
decisions, and replay execution. The default executor validates payloads
in-process; HTTP mode calls an isolated local test endpoint and records
its real status code and response.

It does not modify the business client, retry non-idempotent operations,
call external production systems, or invent missing values.
"""

import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, Field, ValidationError
from task_store import load_request_validation_log


LOG_PATH = Path(__file__).with_name("demo_request_logs.jsonl")

EMAIL_PATTERN = r"^[^\s@]+@[^\s@]+\.[^\s@]+$"

DEFAULT_HTTP_REPLAY_URL = os.getenv(
    "DEMO_REPLAY_URL",
    "http://127.0.0.1:8001/demo/replay/users",
)

# Contract-driven aliases can be expanded as real endpoint fields are added.
FIELD_ALIASES = {"email_address": "email"}


class DemoEmailRequest(BaseModel):
    # Local stand-in for the demo endpoint's request validation rule.
    email: str = Field(pattern=EMAIL_PATTERN)


# Local validators stand in for endpoint validation or a future test-request executor.
FIELD_VALIDATORS = {
    "email": lambda value: DemoEmailRequest.model_validate({"email": value}),
}


def _is_nonempty_string(value):
    return isinstance(value, str) and bool(value.strip())


def find_request_evidence(request_id, ticket_id=None):
    """Find a captured validation error or a bundled offline example."""
    if not _is_nonempty_string(request_id):
        return None
    request_id = request_id.strip()

    if ticket_id is not None:
        if not _is_nonempty_string(ticket_id):
            return None
        ticket_id = ticket_id.strip()

    captured = load_request_validation_log(request_id, ticket_id)
    if captured is not None:
        return captured

    with LOG_PATH.open(encoding="utf-8") as log:
        for line in log:
            if not line.strip():
                continue
            record = json.loads(line)
            if record.get("request_id") != request_id:
                continue
            if ticket_id is not None and record.get("ticket_id") != ticket_id:
                continue
            return record
    return None


def classify_failure(evidence):
    """Classify common request failures without claiming every case is auto-fixable."""
    if not isinstance(evidence, dict):
        return "unknown"

    status_code = evidence.get("status_code")
    text = " ".join(
        str(evidence.get(key, ""))
        for key in ("detail", "error", "message")
    ).lower()

    if status_code == 422 or any(
        keyword in text
        for keyword in ("validation", "field required", "unprocessable", "invalid")
    ):
        if any(keyword in text for keyword in ("field required", "missing")):
            return "missing_field"
        if any(keyword in text for keyword in ("extra", "unexpected", "not permitted")):
            return "unknown_field"
        if any(keyword in text for keyword in ("type", "integer", "number", "boolean")):
            return "type_error"
        if any(keyword in text for keyword in ("format", "email", "invalid")):
            return "invalid_value"
        return "validation_error"

    if status_code == 401:
        return "authentication_error"
    if status_code == 403:
        return "authorization_error"
    if status_code == 404:
        return "not_found"
    if status_code == 409:
        return "conflict"
    if status_code == 429:
        return "rate_limited"
    if status_code in (502, 503, 504) or any(
        keyword in text
        for keyword in ("timeout", "timed out", "connection", "unreachable", "connect")
    ):
        return "upstream_or_connectivity"
    return "unknown"


def _target_field(detail, payload):
    match = re.search(r"body\.([A-Za-z_][A-Za-z0-9_]*)", detail or "")
    if match:
        return match.group(1)

    for old_name, new_name in FIELD_ALIASES.items():
        if new_name in payload or old_name in payload:
            return new_name

    if "email" in (detail or "").lower() or any("email" in key for key in payload):
        return "email"
    return None


def _failure(request_id, status, error, **extra):
    data = {
        "request_id": request_id,
        "status": status,
        "message": error,
        "auto_fixable": False,
        **extra,
    }
    return {"ok": False, "data": data, "error": error}


def _manual_dispatch(request_id, failure_type, repair_action, message):
    return _failure(
        request_id,
        "manual_handling",
        message,
        failure_type=failure_type,
        repair_action=repair_action,
    )


def _response_detail_text(response_body):
    """Extract FastAPI's validation detail into text that classify_failure can use."""
    if not isinstance(response_body, dict) or "detail" not in response_body:
        return json.dumps(response_body, ensure_ascii=False)[:1000]

    detail = response_body["detail"]
    if isinstance(detail, list):
        parts = []
        for item in detail:
            if isinstance(item, dict):
                location = ".".join(
                    str(part) for part in item.get("loc", []) if part != "body"
                )
                message = item.get("msg", "")
                parts.append(f"{location}: {message}".strip(": "))
            else:
                parts.append(str(item))
        return "; ".join(parts)
    return str(detail)


def _http_dispatch(request_id, response, failure_type, status, action, message):
    result = _failure(
        request_id,
        status,
        message,
        failure_type=failure_type,
        repair_action=action,
        auto_fixable=False,
        http_status=response.status_code,
        response_body=_safe_json(response),
        validation="http_test_endpoint",
    )
    return result


def _safe_json(response):
    try:
        return response.json()
    except ValueError:
        return {"raw_text": response.text[:500]}


def execute_http_replay(payload, *, endpoint_url=None, timeout=2.0, transport=None):
    """POST the repaired payload to an isolated endpoint and classify its real response."""
    url = endpoint_url or DEFAULT_HTTP_REPLAY_URL
    if transport is None:
        target = urlsplit(url)
        if (
            target.scheme != "http"
            or target.hostname != "127.0.0.1"
            or target.path != "/demo/replay/users"
            or target.username or target.password or target.query or target.fragment
        ):
            return _failure(None, "invalid_demo_endpoint", "复测只允许访问本地隔离测试接口")

    try:
        if transport is not None:
            client = httpx.Client(transport=transport, timeout=timeout)
        else:
            client = httpx.Client(timeout=timeout, trust_env=False)
        with client:
            response = client.post(url, json=payload)
    except httpx.RequestError as exc:
        return _failure(
            None,
            "http_endpoint_unavailable",
            f"无法连接本地复测接口：{type(exc).__name__}。请先启动本地 API 服务。",
            repair_action="start_local_replay_endpoint",
            endpoint=url,
            validation="http_test_endpoint",
        )

    response_body = _safe_json(response)
    detail_text = _response_detail_text(response_body)

    if 200 <= response.status_code < 300:
        return {
            "ok": True,
            "error": None,
            "data": {
                "status": "passed",
                "message": f"修正后的请求已通过本地测试接口复测，HTTP {response.status_code}。",
                "repair_action": "rename_field_and_http_replay",
                "validation": "http_test_endpoint",
                "http_status": response.status_code,
                "response_body": response_body,
                "endpoint": url,
                "auto_fixable": True,
            },
        }

    failure_type = classify_failure(
        {"status_code": response.status_code, "detail": detail_text}
    )

    if response.status_code == 422:
        if failure_type == "missing_field":
            return _http_dispatch(
                None,
                response,
                failure_type,
                "need_input",
                "ask_user_for_value",
                f"HTTP 复测仍返回 422：{detail_text or '缺少必填字段'}，请补充真实值。",
            )
        if failure_type in {"invalid_value", "type_error"}:
            return _http_dispatch(
                None,
                response,
                failure_type,
                "invalid_value",
                "ask_user_for_valid_value",
                f"HTTP 复测仍返回 422：{detail_text or '字段值格式不正确'}，请补充有效值。",
            )
        return _http_dispatch(
            None,
            response,
            failure_type,
            "manual_handling",
            "inspect_contract_or_user_input",
            f"HTTP 复测返回 422：{detail_text or '请求契约不匹配'}，需要核对接口定义。",
        )

    known_actions = {
        "authentication_error": (
            "check_credentials",
            "HTTP 复测返回 401：需要检查测试接口的鉴权配置或 Token。",
        ),
        "authorization_error": (
            "check_permission",
            "HTTP 复测返回 403：当前测试身份没有该接口权限。",
        ),
        "not_found": (
            "verify_url_and_resource",
            "HTTP 复测返回 404：请核对复测接口路径和资源 ID。",
        ),
        "conflict": (
            "check_resource_state",
            "HTTP 复测返回 409：请求与当前测试资源状态冲突，不应盲目重复提交。",
        ),
        "rate_limited": (
            "backoff_and_retry",
            "HTTP 复测返回 429：触发限流，应退避后再试。",
        ),
        "upstream_or_connectivity": (
            "diagnose_connectivity",
            "HTTP 复测遇到超时、连接或上游错误，应检查本地服务状态。",
        ),
    }
    if failure_type in known_actions:
        action, message = known_actions[failure_type]
        result = _manual_dispatch(None, failure_type, action, message)
        result["data"].update(
            {
                "http_status": response.status_code,
                "response_body": response_body,
                "validation": "http_test_endpoint",
                "endpoint": url,
            }
        )
        return result

    return _http_dispatch(
        None,
        response,
        failure_type,
        "http_error",
        "inspect_http_response",
        f"HTTP 复测未通过，状态码 {response.status_code}。",
    )


def retest_demo_request(evidence, *, replay_mode="local", endpoint_url=None,
                        timeout=2.0, transport=None):
    """Classify a failed request and, when safe, repair and validate its payload."""
    if not isinstance(evidence, dict):
        return _failure(None, "evidence_not_found", "未找到可复测的请求证据")

    request_id = evidence.get("request_id")
    payload = evidence.get("payload")
    if not isinstance(payload, dict):
        payload = {}

    failure_type = classify_failure(evidence)

    # Non-payload failures should not be handled by renaming request fields.
    if failure_type == "authentication_error":
        return _manual_dispatch(
            request_id,
            failure_type,
            "check_credentials",
            "这是鉴权失败，不应通过修改业务请求字段修复；请检查 Token、登录态或接口密钥。",
        )
    if failure_type == "authorization_error":
        return _manual_dispatch(
            request_id,
            failure_type,
            "check_permission",
            "这是权限不足，需要确认账号、角色或资源授权，不能自动改写请求。",
        )
    if failure_type == "upstream_or_connectivity":
        return _manual_dispatch(
            request_id,
            failure_type,
            "diagnose_connectivity",
            "这是连接、超时或上游服务问题，应检查本地服务状态、网络和超时配置后再重试。",
        )
    if failure_type == "not_found":
        return _manual_dispatch(
            request_id,
            failure_type,
            "verify_url_and_resource",
            "接口路径或资源不存在，应核对 URL、资源 ID 和环境，而不是猜测字段映射。",
        )
    if failure_type == "conflict":
        return _manual_dispatch(
            request_id,
            failure_type,
            "check_resource_state",
            "请求与当前资源状态冲突，应先查询最新状态并确认是否允许重试，避免重复创建或覆盖。",
        )
    if failure_type == "rate_limited":
        return _manual_dispatch(
            request_id,
            failure_type,
            "backoff_and_retry",
            "请求被限流，应按限流策略退避后重试，不能立即重复提交。",
        )
    if failure_type in {"unknown_field", "type_error", "validation_error", "unknown"}:
        return _manual_dispatch(
            request_id,
            failure_type,
            "inspect_contract_or_user_input",
            "当前错误不属于可安全自动改名的字段别名问题，需要核对接口契约、字段类型或用户输入。",
        )

    target_field = _target_field(evidence.get("detail"), payload)
    if target_field is None:
        return _manual_dispatch(
            request_id,
            failure_type,
            "identify_target_field",
            "未能从校验信息中确定需要修复的字段，请补充接口定义或完整 422 响应。",
        )

    source_field = None
    renamed = False
    if target_field in payload:
        value = payload.get(target_field)
    else:
        source_field = next(
            (
                old_name
                for old_name, new_name in FIELD_ALIASES.items()
                if new_name == target_field and old_name in payload
            ),
            None,
        )
        if source_field is None:
            return _failure(
                request_id,
                "need_input",
                "请求缺少目标字段和已知别名字段，工具没有可靠值可填，请补充真实请求值后复测。",
                failure_type=failure_type,
                repair_action="ask_user_for_value",
                need_user_input=True,
            )
        value = payload.get(source_field)
        renamed = True

    if value is None or (isinstance(value, str) and not value.strip()):
        return _failure(
            request_id,
            "need_input",
            "请求缺少有效字段值，工具不能编造数据，请补充真实值后复测。",
            failure_type=failure_type,
            repair_action="ask_user_for_value",
            need_user_input=True,
        )

    corrected_payload = dict(payload)
    changed_fields = []
    if renamed:
        corrected_payload.pop(source_field, None)
        corrected_payload[target_field] = value
        changed_fields.append({"from": source_field, "to": target_field})

    replay_context = {
        "request_id": request_id,
        "failure_type": failure_type,
        "changed_fields": changed_fields,
        "corrected_payload": corrected_payload,
        "scope_note": "仅复测当前隔离测试请求；彻底修复旧客户端仍需修改客户端发数字段，不代表真实业务写入。",
    }
    if renamed:
        replay_context["from"] = source_field
        replay_context["to"] = target_field

    if replay_mode == "http":
        replay_result = execute_http_replay(
            corrected_payload,
            endpoint_url=endpoint_url,
            timeout=timeout,
            transport=transport,
        )
        replay_result["data"].update(replay_context)
        if replay_result["ok"] and renamed:
            http_status = replay_result["data"].get("http_status")
            replay_result["data"]["message"] = (
                f"已将 {source_field} 修正为 {target_field}，"
                f"并通过本地测试接口 HTTP 复测（HTTP {http_status}）。"
            )
        return replay_result

    if replay_mode != "local":
        return _failure(
            request_id,
            "unsupported_replay_mode",
            f"不支持的复测模式：{replay_mode}",
            repair_action="use_local_or_http",
        )

    validator = FIELD_VALIDATORS.get(target_field)
    if validator is None:
        return _failure(
            request_id,
            "validator_not_configured",
            f"已识别字段 {target_field}，但尚未配置该字段的本地校验器或 HTTP 复测接口。",
            failure_type=failure_type,
            repair_action="connect_real_test_endpoint",
            changed_fields=changed_fields,
            corrected_payload=corrected_payload,
        )

    try:
        validator(value)
    except ValidationError:
        if renamed:
            error = "字段名已修正，但字段值仍未通过校验，请补充有效值。"
        else:
            error = "字段名正确，但字段值未通过校验，请检查输入格式。"
        return _failure(
            request_id,
            "invalid_value",
            error,
            failure_type=failure_type,
            repair_action="ask_user_for_valid_value",
            changed_fields=changed_fields,
            corrected_payload=corrected_payload,
        )

    message = "测试请求字段名已修正，并通过本地复测校验。" if renamed else "本地复测校验通过。"
    data = {
        **replay_context,
        "status": "passed",
        "message": message,
        "repair_action": "rename_field_and_local_validate",
        "auto_fixable": True,
        "validation": "local_contract_validator",
    }
    return {"ok": True, "data": data, "error": None}


def get_request_evidence(request_id, ticket_id=None):
    """Tool-facing wrapper with a stable result envelope."""
    if not _is_nonempty_string(request_id):
        return {"ok": False, "data": None, "error": "request_id 必须是非空字符串"}
    if ticket_id is not None and not _is_nonempty_string(ticket_id):
        return {"ok": False, "data": None, "error": "ticket_id 必须是非空字符串"}

    evidence = find_request_evidence(request_id, ticket_id)
    if evidence is None:
        return {
            "ok": False,
            "data": None,
            "error": "未找到匹配的请求日志，请手动补充报错详情。",
        }
    return {"ok": True, "data": evidence, "error": None}


def replay_request_fix(request_id, ticket_id=None):
    """Expose local validation to the model without accepting a network destination."""
    evidence_result = get_request_evidence(request_id, ticket_id)
    if not evidence_result["ok"]:
        return evidence_result
    return retest_demo_request(evidence_result["data"])
