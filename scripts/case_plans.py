"""Evidence-driven plans for the local workbench. No external replay URLs."""

import json
import os
from pathlib import Path
from fastapi import HTTPException, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, Field
from request_evidence import LOG_PATH, retest_demo_request, classify_failure

if __package__:
    from .action_registry import resolve, permits
else:
    from action_registry import resolve, permits


EXECUTORS = {
    "refund": {"timeout", "query_success", "success", "failure", "control"},
    "user_api": {"rename_email"},
}
RULES = json.loads(
    Path(__file__).with_name("replay_rules.json").read_text(encoding="utf8")
)


def match_checks(business, facts):
    matches = [
        rule
        for rule in RULES
        if rule["business"] == business
        and rule["when"]
        and all(k in facts and facts[k] == v for k, v in rule["when"].items())
    ]
    if len(matches) != 1:
        return {}
    rule = matches[0]
    if not set(rule["checks"]) <= EXECUTORS[business]:
        return {}
    return {
        key: dict(
            label=label,
            reason=rule["reasons"][key],
            source=rule["source"],
            target=rule["target"],
        )
        for key, label in rule["checks"].items()
    }


def refund_plans(result):
    status = result.get("evidence", {}).get("status")
    if status not in ("unknown", "processing") or result.get("state") != "diagnosis":
        return {}
    snap = result.get("snapshot", {})
    rows = snap.get("channel_rows", [])
    submits = [r for r in rows if r.get("direction") == "submit"]
    queries = [r for r in rows if r.get("direction") == "query"]
    if (
        len(submits) != 1
        or len(rows) != 1 + len(queries)
        or any(q.get("http_status") != 200 for q in queries)
    ):
        return {}
    if any(j.get("status") == "dead" for j in snap.get("job_rows", [])):
        return {}
    return match_checks(
        "refund",
        dict(
            status=status,
            submit=submits[0].get("http_status"),
            query="answered" if queries else "absent",
        ),
    )


def samples():
    for line in LOG_PATH.read_text(encoding="utf8").splitlines():
        row = json.loads(line)
        if (
            row["ticket_id"] == "T1001"
            and row["request_id"] in ("req-001", "req-002", "req-003")
            and row["status_code"] == 422
        ):
            yield row
    for code, detail in [
        (401, "Unauthorized"),
        (403, "Forbidden"),
        (429, "Too Many Requests"),
        (409, "Conflict"),
    ]:
        yield dict(
            request_id=f"demo-{code}",
            status_code=code,
            detail=detail,
            payload={"email": "demo@example.test"},
        )


def describe(row):
    result = retest_demo_request(row)
    changes = result["data"].get("changed_fields", []) if result["ok"] else []
    fix = len(changes) == 1
    plans = (
        match_checks(
            "user_api",
            dict(
                http=row["status_code"],
                alias=changes[0]["from"],
                field=changes[0]["to"],
            ),
        )
        if fix
        else {}
    )
    issue = (
        ("alias" if fix else result["data"].get("status"))
        if row["status_code"] == 422
        else classify_failure(row)
    )
    operations = resolve("user_api", dict(issue=issue, replay=bool(plans)))
    title = {
        "alias": "字段名不匹配",
        "need_input": "缺少邮箱值",
        "invalid_value": "邮箱格式错误",
        "authentication_error": "身份验证未通过",
        "authorization_error": "无权创建用户",
        "rate_limited": "请求被限流",
        "conflict": "用户状态冲突",
    }.get(issue, "请核对请求")
    code = row["status_code"]
    advice = (
        "请将邮箱字段 email_address 改为 email，保留原值。"
        if fix
        else (operations[0]["note"] if operations else "请人工核对接口记录。")
    )
    return dict(
        ticket_id="API-" + row["request_id"],
        ticket_kind="user_api",
        request_id=row["request_id"],
        description=f"创建用户返回 {code} · {title}",
        status_code=code,
        fields=list(row["payload"]),
        detail=row["detail"],
        operations=operations,
        actions=["copy_ticket"],
        plans=plans,
        advice=advice,
        draft=operations[0].get("draft", advice) if operations else advice,
    )


class RequestAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: str | None = None
    question: str | None = Field(None, min_length=1, max_length=120)


def list_api():
    return {"ok": True, "data": [describe(row) for row in samples()]}


def api_action(ticket_id: str, body: RequestAction):
    row = next((r for r in samples() if "API-" + r["request_id"] == ticket_id), None)
    if not row:
        raise HTTPException(404)
    info = describe(row)
    if (body.question is None) == (body.scenario is None):
        raise HTTPException(422)
    if body.question is not None:
        topic = "all"
        if os.getenv("LAB_PLANNER") == "ark":
            if __package__:
                from .ark_planner import report_json, RouteError
            else:
                from ark_planner import report_json, RouteError
            try:
                choice = report_json(
                    '按问题选择要核对的记录。仅输出 {"topic":"fields"} 或 {"topic":"retest"} 或 {"topic":"all"}。字段问题选fields，复测条件选retest，其他选all。',
                    {
                        "问题": body.question,
                        "字段": info["fields"],
                        "错误": info["detail"],
                    },
                )
                if isinstance(choice, dict) and choice.get("topic") in (
                    "fields",
                    "retest",
                    "all",
                ):
                    topic = choice["topic"]
            except RouteError:
                pass
        facts = (
            "接口要求 email，收到的字段为 " + ("、".join(info["fields"]) or "空") + "。"
        )
        if info["status_code"] != 422:
            facts = f"接口返回 HTTP {info['status_code']}。 "
        eligibility = (
            "可以在副本上验证字段改名。"
            if info["plans"]
            else "当前没有匹配的自动复测方案。"
        )
        return {
            "ok": True,
            "data": {
                "answer": (facts if topic != "retest" else "")
                + info["advice"]
                + (eligibility if topic != "fields" else "")
            },
        }
    if body.scenario not in info["plans"] or not permits(info["operations"], "replay"):
        raise HTTPException(409)
    from api import demo_http_replay_user

    sandbox = FastAPI()
    sandbox.post("/demo/replay/users")(demo_http_replay_user)
    fixed = retest_demo_request(row)["data"]["corrected_payload"]
    with TestClient(sandbox) as client:
        before = client.post("/demo/replay/users", json=row["payload"])
        after = client.post("/demo/replay/users", json=fixed)
    if (
        before.status_code != 422
        or after.status_code != 200
        or after.json().get("accepted") is not True
    ):
        raise HTTPException(409)
    return {
        "ok": True,
        "data": {
            "run": {
                "mode": body.scenario,
                "steps": [
                    "原请求复现 HTTP 422",
                    "仅修改字段名，保留原值",
                    "隔离接口返回 HTTP 200，未创建用户",
                ],
            }
        },
    }
