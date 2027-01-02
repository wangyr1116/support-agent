"""Local demo only. Read from Portal, never pass original identifiers to replay."""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

import m2_store
from portal_client import PortalClient
from refund_followup import investigate

if __package__:
    from .action_registry import refund_options, permits, demo_ticket
    from .case_plans import refund_plans
else:
    from action_registry import refund_options, permits, demo_ticket
    from case_plans import refund_plans

ROOT = Path(__file__).resolve().parents[2]
BUSY = threading.Lock()


class Inspect(BaseModel):
    model_config = ConfigDict(extra="forbid")
    turn: str = Field(pattern=r"^[a-f0-9]{32}$")
    question: str | None = Field(None, max_length=160)
    deep: bool = False
    review_id: str | None = Field(None, pattern=r"^[a-f0-9]{32}$")
    scenario: (
        Literal["success", "failure", "timeout", "control", "query_success"] | None
    ) = None


def run_chain(mode):
    if not BUSY.acquire(False):
        raise HTTPException(409, "正在复测，请稍等")
    try:
        p = subprocess.run(
            [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                str(Path(__file__).with_name("followup_lab.py")),
                "--chain",
                mode,
            ],
            env={
                k: v
                for k, v in os.environ.items()
                if "KEY" not in k and "SECRET" not in k
            },
            capture_output=True,
            encoding="utf8",
            errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if p.returncode:
            raise HTTPException(502, "隔离复测未通过，不能据此判断原单")
        return json.loads(
            next(
                line[7:] for line in p.stdout.splitlines() if line.startswith("RESULT ")
            )
        )
    finally:
        BUSY.release()


def bound(ticket_id, body):
    with m2_store.db() as db:
        row = db.execute(
            "SELECT result FROM refund_followups WHERE turn=? AND ticket=? AND created>unixepoch()-1800 AND NOT EXISTS (SELECT 1 FROM refund_followups WHERE parent=?)",
            (body.turn, ticket_id, body.turn),
        ).fetchone()
    if not row:
        raise HTTPException(409, "请刷新原单")
    prior = json.loads(row["result"])
    if "snapshot" not in prior:
        raise HTTPException(409, "仅支持异步退款")
    now = investigate(ticket_id, None, None)
    if "snapshot" not in now or now["evidence"] != prior["evidence"]:
        raise HTTPException(409, "原单已变化，请刷新")
    if getattr(body, "scenario", None) and any(
        now["snapshot"][k] != prior["snapshot"][k] for k in ("job_rows", "channel_rows")
    ):
        raise HTTPException(409, "复测依据已更新，请刷新原单")
    return now


def ticket_actions(ticket_id, result):
    actions = ["copy_ticket"]
    if result.get("state") == "manual_handoff":
        return actions + ["copy_handoff"]
    if not result.get("snapshot"):
        if result.get("state") in ("confirm", "ask", "diagnosis"):
            actions.append("restart")
        return actions
    actions.append("refresh")
    status = result["evidence"]["status"]
    if status in ("pending", "processing", "unknown"):
        actions.append("resume" if result.get("hold") else "hold")
    if permits(refund_options(ticket_id, result, {}), "sync"):
        actions.append("sync")
    if status == "failed":
        actions.append("copy_handoff")
    return actions


def recommend_replay(now, data, options=None):
    plans = refund_plans(now)
    if (
        not plans
        or (set(data.get("missing", [])) - {"scope"})
        or data.get("audit", {}).get("result", "passed") != "passed"
    ):
        return None
    if not {"channel", "jobs"} <= set(data.get("trace", [])) and not {
        "channel",
        "logs",
    } <= set(data.get("trace", [])):
        return None
    if options is not None and not permits(options, "replay"):
        return None
    if len(plans) == 1 and options is None:
        return dict(mode=next(iter(plans)), by="rule")
    context = {
        "状态": now["evidence"]["status"],
        "渠道": [[r.get("direction"), r.get("http_status")] for r in data["attempts"]][
            :10
        ],
        "任务": [[r.get("job_type"), r.get("status")] for r in data["jobs"]][:10],
        "日志": data.get("log_events", [])[:10],
        "允许方案": {key: p["label"] for key, p in plans.items()},
    }
    prompt = '根据商家调查记录，从允许方案中选一项最值得优先验证的行为。仅输出 JSON {"mode":"方案键"}。没有合适项则返回 {"mode":null}。不能执行操作。'
    if options is not None:
        context["操作"] = {o["id"]: [o["title"], o["note"]] for o in options}
        prompt = '根据记录对操作按优先顺序排序，核实原单优先于实验。另从允许方案中选一项沙箱复测。仅输出 JSON {"order":["操作键"],"mode":"方案键"}，order包含全部操作键各一次。不执行操作。'
    try:
        choice = report_json(
            prompt,
            context,
        )
    except RouteError:
        return None
    if (
        not isinstance(choice, dict)
        or set(choice) != ({"mode", "order"} if options is not None else {"mode"})
        or not isinstance(choice["mode"], str)
        or choice["mode"] not in plans
    ):
        return None
    if options is not None:
        order = choice["order"]
        if (
            not isinstance(order, list)
            or not all(isinstance(i, str) for i in order)
            or sorted(order) != sorted(o["id"] for o in options)
        ):
            return None
        return dict(mode=choice["mode"], by="model", order=order)
    return dict(mode=choice["mode"], by="model")


def first_review(ticket_id, body, now, data):
    if __package__:
        from . import conditional_audit as audit
    else:
        import conditional_audit as audit
    reason = audit.trigger("", now)
    unresolved = now["evidence"]["status"] in ("unknown", "processing")
    if (
        not reason
        and unresolved
        and (
            any(
                (a.get("http_status") or 0) >= 400 or a.get("error_code")
                for a in data["attempts"]
            )
            or any(j.get("status") in ("dead", "retry") for j in data["jobs"])
        )
    ):
        reason = "原因分析"
    if not reason:
        return
    question = "根据本单记录，哪些异常已经确认，能否定位原因？给出一项只读核查建议。"
    result, _ = audit.assess(question, reason, now, data)
    latest = bound(ticket_id, body)
    if any(
        latest["snapshot"][k] != now["snapshot"][k]
        for k in ("job_rows", "channel_rows")
    ):
        raise HTTPException(409, "记录已变化，请刷新")
    data["audit"] = result


def assess_runtime(obs):
    job = obs["job"]
    calls = obs["calls"]
    elapsed = obs["heartbeat_age_ms"]
    due = obs["others_due"]
    notes = [f"其他已到期、未领取的退款提交任务 {due} 笔。"]
    recover = False
    if job["status"] == "pending" and not calls:
        notes.append(f"任务已入队 {job['age']} 秒，尝试 {job['attempts']} 次。")
        if job["due"] == 0:
            notes.append("尚未到调度时间，等待任务到期。")
        elif obs["alive"] is True:
            notes.append("消费线程仍在运行，请观察下一次领取记录。")
        elif job["due"] == 1 and obs["alive"] is False and elapsed is not None and elapsed >= 1000 and job["attempts"] == 0:
            notes.append(f"任务已到期，负责本笔退款的消费线程已结束，最后心跳距今 {elapsed/1000:.1f} 秒。未发现渠道提交，可恢复该消费线程。")
            recover = True
        else:
            notes.append("消费状态尚未核实，请检查心跳和调度记录。")
    else:
        for call in calls:
            if call["direction"] == "submit":
                us = call.get("demo_elapsed_us")
                if us is not None:
                    notes.append(f"提交请求耗时 {us/1000:.1f} 毫秒。")
                if call["http_status"] == 504:
                    notes.append("504 无法区分网络故障和渠道处理延迟。")
        if not any(c["direction"]=="webhook" for c in calls):
            rows = obs["delivery"]
            if len(rows)==1 and rows[0]["status"]=="pending" and rows[0]["attempts"]==0:
                notes.append("模拟渠道已有通知待发送，投递次数为 0，商家尚未收到回调。")
            elif len(rows)==1 and rows[0]["status"]=="pending" and (rows[0]["attempts"] or 0)>0:
                notes.append(f"通知已尝试投递 {rows[0]['attempts']} 次，仍在等待重试。商家尚未收到回调。")
            else:
                notes.append("商家未收到回调，需核对渠道投递记录。")
    point = "uncertain"
    if recover:
        point = "worker_stopped"
    elif job["status"] == "pending" and not calls and job["due"] == 0:
        point = "not_due"
    elif any(c["direction"]=="submit" and c["http_status"]==504 for c in calls):
        point = "submit_timeout"
    elif (any(c["direction"]=="submit" and c["http_status"]==202 for c in calls)
          and not any(c["direction"]=="webhook" for c in calls)
          and len(obs["delivery"])==1 and obs["delivery"][0]["status"]=="pending"
          and isinstance(obs["delivery"][0]["attempts"],int) and obs["delivery"][0]["attempts"]>=0):
        point = "retry_notice" if obs["delivery"][0]["attempts"] else "unsent_notice"
    return {"notes":notes,"recover":recover,"point":point}


def diagnose_runtime(obs):
    # Fixed synthetic fields only. No case name, ticket, notes or expected answer.
    signals = {
        "job":{k:obs["job"][k] for k in ("status","attempts","age","due")},
        "worker_alive":obs["alive"],"last_heartbeat_ms_ago":obs["heartbeat_age_ms"],
        "other_due":obs["others_due"],
        "requests":[{k:c.get(k) for k in ("direction","http_status","demo_elapsed_us")}
                    for c in obs["calls"]],
        "channel_notifications":[{k:d[k] for k in ("status","attempts")} for d in obs["delivery"]],
    }
    try:
        result = report_json(
            'Identify the first observed blockage of a synthetic refund. Return only JSON '
            '{"point":"..."} using one of not_due (scheduled later), worker_stopped '
            '(due, consumer ended before claiming), submit_timeout (submission returned 504), '
            'unsent_notice (accepted but notification not dispatched), retry_notice '
            '(notification attempted and awaiting retry), uncertain. '
            'A worker normally ends after submitting. Do not infer an infrastructure cause.',
            signals)
        point = result.get("point") if isinstance(result,dict) else None
        if point in ("worker_stopped","not_due","submit_timeout","unsent_notice","retry_notice","uncertain"):
            return point
    except RouteError:
        pass
    return "unavailable"


def runtime_check(ticket, now, *, model=False):
    import requests
    import re
    base = os.getenv("PORTAL_BASE_URL","")
    rid = now["evidence"]["refund_id"]
    if (not re.fullmatch(r"http://127[.]0[.]0[.]1:[0-9]+",base)
            or not re.fullmatch(r"T[0-9a-f]{28}", ticket)
            or not re.fullmatch(r"M5R[0-9a-f]+",rid)):
        return None
    try:
        with requests.Session() as client:
            client.trust_env = False
            resp = client.get(f"{base}/lab/observations/{ticket}/{rid}",timeout=4,
                headers={"X-Demo-Support":os.environ["DEMO_DIALOG_TOKEN"]}, allow_redirects=False)
            if resp.status_code != 200:
                return None
            obs = resp.json()
        jobs = [j for j in now["snapshot"]["job_rows"] if j["job_type"]=="submit_refund"]
        if (len(jobs)!=1 or obs["refund_id"]!=rid or any(
                jobs[0][k]!=obs["job"][k] for k in ("job_id","status","attempts"))):
            return None
        assessment = assess_runtime(obs)
        assessment["signals"] = dict(due=obs["job"]["due"], attempts=obs["job"]["attempts"],
            worker_alive=obs["alive"], heartbeat_age_ms=obs["heartbeat_age_ms"],
            delivery=[(r["status"],r["attempts"]) for r in obs["delivery"][:5]])
        if model and now["evidence"]["status"] not in ("succeeded","failed"):
            assessment["candidate"] = diagnose_runtime(obs)
            assessment["verified"] = (assessment["candidate"] == assessment["point"]
                                      and assessment["point"]!="uncertain")
        return assessment
    except (requests.RequestException, KeyError, ValueError, TypeError):
        return None


def record_check(ticket, turn, rid, passed):
    with m2_store.db() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS recovery_checks(
            turn TEXT PRIMARY KEY,ticket TEXT,rid TEXT,checked INTEGER)""")
        db.execute("DELETE FROM recovery_checks WHERE turn=? OR checked<unixepoch()-120",(turn,))
        if passed:
            db.execute("INSERT INTO recovery_checks VALUES(?,?,?,unixepoch())",(turn,ticket,rid))


def investigate_pay(ticket_id,body,now):
    if __package__:
        from . import agent_case
    else:
        import agent_case
    from refund_followup import read as load_ticket, report_resolver
    ev=now["evidence"]
    ticket=load_ticket("get_ticket",ticket_id=ticket_id)
    issue=agent_case.safe_issue(ticket.get("description")) if ticket.get("ticket_id")==ticket_id else ""
    data=dict(attempts=[],jobs=[],scope=None,answer="",agent_case=True)
    if "revision" in ev and report_resolver:
        data["peers"]=agent_case.peers(report_resolver(ticket_id),ev)
    runtime=runtime_check(ticket_id,now) or {"recover":False,"notes":[]}

    def read(tool,d):
        if tool=="scope":
            d["scope"]=explain(now,"","scope")["scope"]
            return d["scope"].get("sample")
        if tool=="logs":
            d["log_events"]=[(r["event"],r.get("status"),r.get("http"))
                for event in timeline(ticket_id,now) for r in event.get("logs",[])][:10]
            return d["log_events"]
        if tool=="channel":
            d["attempts"]=now["snapshot"]["channel_rows"]
            return d["attempts"]
        d["jobs"]=now["snapshot"]["job_rows"]
        d["signals"]=runtime.get("signals")
        return d["jobs"]

    agent_case.investigate(issue or "核对本笔退款的处理进度，排查异常并提出核查建议。",now,data,read)
    fresh=bound(ticket_id,body)
    if any(fresh["snapshot"][k]!=now["snapshot"][k] for k in ("job_rows","channel_rows")):
        raise HTTPException(409,"调查期间原单发生变化，请刷新")
    data.update(runtime=runtime,attempts=now["snapshot"]["channel_rows"],jobs=now["snapshot"]["job_rows"])
    record_check(ticket_id,body.turn,ev["refund_id"],runtime["recover"])
    data["review_id"]=remember(ticket_id,body.turn,now,data)
    return data


def inspect(ticket_id: str, body: Inspect):
    now = bound(ticket_id, body)
    if body.review_id:
        if body.deep or body.scenario or not body.question or not body.question.strip():
            raise HTTPException(400)
        return {"ok": True, "data": follow_review(ticket_id, body, now)}
    if body.scenario:
        plans = refund_plans(now)
        if (
            body.deep
            or body.question
            or body.scenario not in plans
            or not permits(refund_options(ticket_id, now, plans), "replay")
        ):
            raise HTTPException(409)
        return {"ok": True, "data": {"run": run_chain(body.scenario)}}
    if body.deep:
        if body.question:
            raise HTTPException(400)
        native = os.getenv("LAB_PLANNER") == "ark"
        if (native and os.getenv("LAB_AUDIT")=="1" and demo_ticket(ticket_id)
                and now["evidence"].get("order_no","").startswith("PAY-")):
            return {"ok":True,"data":investigate_pay(ticket_id,body,now)}
        data = probe(now, choose_native if native else choose, ticket_id=ticket_id)
        data["provider"] = "ark" if native else "offline"
        if native and demo_ticket(ticket_id):
            data["conditional_audit"] = native and os.getenv("LAB_AUDIT") == "1"
            if data["conditional_audit"]:
                first_review(ticket_id, body, now, data)
                suggestion = recommend_replay(
                    now, data, refund_options(ticket_id, now, refund_plans(now))
                )
                if suggestion:
                    fresh = bound(ticket_id, body)
                    if any(
                        fresh["snapshot"][key] != now["snapshot"][key]
                        for key in ("job_rows", "channel_rows")
                    ):
                        raise HTTPException(409, "调查记录已更新，请刷新原单")
                    data["recommendation"] = suggestion
            data["review_id"] = remember(ticket_id, body.turn, now, data)
        if now.get("evidence",{}).get("order_no","").startswith("PAY-") and demo_ticket(ticket_id):
            runtime = runtime_check(ticket_id,now,model=native)
            if native:
                fresh=bound(ticket_id,body)
                if any(fresh["snapshot"][k]!=now["snapshot"][k] for k in ("job_rows","channel_rows")):
                    raise HTTPException(409, "调查期间原单发生变化，请刷新")
            data["runtime"] = runtime or {"notes":["运行记录不可用，请刷新后再查。"],"recover":False}
            record_check(ticket_id,body.turn,now["evidence"]["refund_id"],data["runtime"]["recover"])
        return {"ok": True, "data": data}
    data = explain(now, body.question or "")
    if not body.question:
        data["timeline"] = timeline(ticket_id, now)
    return {"ok": True, "data": data}


def timeline(ticket_id, now):
    if demo_ticket(ticket_id):
        from portal_client import PortalHTTPError, PortalUnavailable

        try:
            trace = (
                PortalClient()._request("GET", f"/lab/timeline/{ticket_id}").get("data")
            )
            if trace and all(
                trace.get(k) == now["evidence"][k]
                for k in ("refund_id", "order_no", "status")
            ):
                return trace["events"]
        except (PortalHTTPError, PortalUnavailable):
            pass
    return []


def explain(now, q, selected=None):
    s = now["snapshot"]
    jobs = s["job_rows"]
    attempts = s["channel_rows"]
    tool = selected
    source = "规则核查"
    if not tool:
        if any(
            k in q for k in ("其他", "积压", "多少", "范围", "队列", "偶发", "批量")
        ):
            tool = "scope"
        elif any(
            k in q.lower()
            for k in ("存活", "心跳", "崩溃", "日志", "部署", "失联", "cpu")
        ):
            tool = "missing"
        elif any(k in q for k in ("渠道", "回调", "响应", "超时", "504")):
            tool = "channel"
        elif any(k in q.lower() for k in ("worker", "领取", "任务", "提交")):
            tool = "jobs"
        else:
            tool = "auto" if not q else "missing"
    scope = None
    facts = []
    if tool in ("jobs", "auto"):
        submit = next((j for j in jobs if j["job_type"] == "submit_refund"), None)
        if submit and submit["status"] == "succeeded":
            facts.append(
                "提交任务已执行完毕。只代表 Worker 完成了提交步骤，退款仍需核对渠道结果。"
            )
        else:
            facts.append("提交任务仍在排队，尚未被领取。" if submit and submit["status"] == "pending" else "尚无提交任务执行完成的证据。")
        if any(
            j["job_type"] == "query_refund" and j["status"] == "pending" for j in jobs
        ):
            facts.append("查单任务还在等待领取。练习环境按步运行，没有常驻轮询。")
    if tool in ("channel", "auto"):
        if now["evidence"]["status"] in ("succeeded", "failed"):
            facts.append("门户已记录最终结果，历史超时不代表当前状态。")
        elif any(r["http_status"] == 504 for r in attempts):
            facts.append(
                "交互记录出现 HTTP 504，不能确定渠道是否已处理。核对原退款的查单或回调结果，避免直接重发。"
            )
        elif not attempts:
            facts.append("没有查到渠道交互记录。")
        else:
            facts.append("渠道已受理，尚未看到退款终态。请核对回调和原单。" if any(a["http_status"] == 202 for a in attempts) else "已查到渠道交互，见下方响应码。")
    if tool == "scope":
        rows = PortalClient()._request("GET", "/api/m5/jobs", params={"limit": 50})[
            "data"
        ]
        others = {
            r["aggregate_id"]
            for r in rows
            if r.get("aggregate_type") == "refund"
            and r["aggregate_id"] != now["evidence"]["refund_id"]
            and r["status"] in ("pending", "retry", "dead")
        }
        scope = dict(sample=len(rows), other_pending_or_retry_or_dead=len(others))
        facts.append(
            f"最近 {len(rows)} 条任务中，另有 {len(others)} 笔退款存在等待、重试或死信任务。不能仅凭任务状态判断大面积故障。"
        )
    if not facts:
        facts.append(
            "目前只能查任务、渠道交互和队列范围，没有进程心跳、部署或完整日志证据。建议挂起并交运维核实。"
        )
    return dict(
        scope=scope,
        source=source,
        tool=tool,
        answer="".join(facts),
        jobs=jobs,
        attempts=attempts,
    )


if __package__:
    from .ark_planner import report_json, RouteError, choose_native, call_tool, LABELS
else:
    from ark_planner import report_json, RouteError, choose_native, call_tool, LABELS


def decode_route(result, code):
    row = (result.get("results") or [{}])[0]
    if code:
        raise RouteError(row.get("error") or result.get("error") or "gateway_error")
    try:
        obj = json.loads(row["content"])
        if (
            not isinstance(obj, dict)
            or set(obj) != {"tool"}
            or not isinstance(obj["tool"], str)
        ):
            raise ValueError
        return obj["tool"]
    except (ValueError, KeyError, TypeError) as exc:
        raise RouteError("invalid_json") from exc


def choose(views, options):
    raise RouteError("offline")


def probe(
    now, planner=choose, ticket_id=None, *, reserve=True, retry=True, recover=True
):
    from portal_client import PortalHTTPError, PortalUnavailable

    views = {}
    answers = []
    data = explain(now, "")
    errors = []
    routes = []
    fallback = False
    retried = False
    for step in range(4):
        if step == 3:
            # One extra read only when model-led investigation lacks execution evidence.
            if planner is not choose_native or fallback or not ticket_id:
                break
            if "logs" in views and not views["logs"] and "jobs" not in views:
                extra = "jobs"
            elif "jobs" in views and "logs" not in views and (
                not views["jobs"] or any(status in ("retry", "dead") for _, status in views["jobs"])
            ):
                extra = "logs"
            else:
                break
        options = [
            k
            for k in ("channel", "scope", "logs", "jobs")
            if k not in views and (k != "logs" or ticket_id)
        ]
        required = [k for k in ("channel", "scope") if k not in views]
        if reserve and required and len(required) == 3 - len(views):
            options = required
        if step == 3:
            options = [extra] if extra in options else []
        if not options:
            break
        while not fallback:
            try:
                tool = planner(views, options)
                if tool not in options:
                    raise RouteError("duplicate" if tool in views else "invalid_choice")
                break
            except RouteError as exc:
                reason = str(exc)
            except Exception:
                reason = "planner_error"
            errors.append(reason)
            if (
                retry
                and not retried
                and reason
                in (
                    "no_final_answer",
                    "invalid_json",
                    "duplicate",
                    "invalid_choice",
                    "truncated_response",
                )
            ):
                retried = True
                continue
            fallback = True
        if fallback:
            if not recover:
                break
            tool = "jobs" if not data["attempts"] and "jobs" in options else options[0]
        routes.append({"tool": tool, "by": "rule" if fallback else "model"})
        try:
            result = explain(now, "", tool) if tool != "logs" else None
        except (PortalUnavailable, PortalHTTPError):
            errors.append("portal_error")
            routes[-1]["failed"] = True
            break
        if tool == "logs":
            rows = [
                log for item in timeline(ticket_id, now) for log in item.get("logs", [])
            ]
            views[tool] = data["log_events"] = [
                (r["event"], r.get("status"), r.get("http")) for r in rows
            ][:12]
            answers.append(f"找到 {len(rows)} 条商家日志。")
            continue
        if tool == "scope":
            data["scope"] = views[tool] = result["scope"]
        elif tool == "channel":
            views[tool] = ([(a.get("direction"), a["http_status"]) for a in data["attempts"][:10]]
                           if planner is choose_native else [a["http_status"] for a in data["attempts"][:10]])
        else:
            views[tool] = [(j["job_type"], j["status"]) for j in data["jobs"]][:10]
        answers.append(result["answer"])
    if "scope" not in views:
        answers.append("尚未核对其他退款的范围，不能判断是否为批量异常。")
    missing = [k for k in ("channel", "scope") if k not in views]
    if not ({"jobs", "logs"} & views.keys()):
        missing.append("execution")
    if "scope" in views and not views["scope"].get("sample"):
        missing.append("scope")
    if "channel" in views and not views["channel"]:
        missing.append("channel")
    if "logs" in views and not views["logs"]:
        missing.append("logs")
    if "jobs" in views and not views["jobs"]:
        missing.append("jobs")
    source = (
        ("模型选路中断 · 规则补查" if recover else "模型选路中断")
        if fallback
        else ("模型选路" if planner is not choose else "规则查证")
    )
    if planner is choose:
        source = "规则查证"
        errors = [e for e in errors if e != "offline"]
    data.update(
        source=source,
        tool="deep",
        trace=list(views),
        answer="".join(answers),
        routes=routes,
        errors=errors,
        missing=missing,
    )
    return data


class ConfirmQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    turn: str = Field(pattern=r"^[a-f0-9]{32}$")
    confirmed: bool = Field(strict=True)


def release_job(ticket_id: str, body: ConfirmQuery):
    import requests
    import re

    if not body.confirmed or not demo_ticket(ticket_id):
        raise HTTPException(403)
    now = bound(ticket_id, body)
    ev = now["evidence"]
    rid = ev["refund_id"]
    base = os.environ["PORTAL_BASE_URL"]
    if (not re.fullmatch(r"http://127[.]0[.]0[.]1:[0-9]+", base)
            or not re.fullmatch(r"T[0-9a-f]{28}", ticket_id)
            or not re.fullmatch(r"M5R[0-9a-f]+", rid)
            or ev["status"] != "pending" or now["snapshot"]["channel_rows"]):
        raise HTTPException(409, "当前记录不支持恢复")
    with m2_store.db() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='recovery_checks'").fetchone() or not db.execute(
                "SELECT 1 FROM recovery_checks WHERE turn=? AND ticket=? AND rid=? AND checked>=unixepoch()-120",
                (body.turn,ticket_id,rid)).fetchone():
            raise HTTPException(409,"请先查证当前任务")
    if not (runtime_check(ticket_id,now) or {}).get("recover"):
        raise HTTPException(409,"恢复证据不足")
    with requests.Session() as client:
        client.trust_env = False
        try:
            result = client.post(f"{base}/lab/dispatch/{ticket_id}/{rid}", timeout=15,
                                 headers={"X-Demo-Support":os.environ["DEMO_DIALOG_TOKEN"]},
                                 allow_redirects=False)
        except requests.RequestException:
            raise HTTPException(502, "请重新核实原任务") from None
        if result.status_code != 200 or result.json().get("refund_id") != rid:
            raise HTTPException(409, "恢复未确认，请刷新原单")
    return {"ok":True,"data":{"refund_id":rid}}


def check_channel(ticket_id: str, body: ConfirmQuery):
    import re
    from portal_client import PortalUnavailable, PortalHTTPError

    if not body.confirmed or not demo_ticket(ticket_id):
        raise HTTPException(403)
    client = PortalClient(timeout=12)
    if not re.fullmatch(r"http://127[.]0[.]0[.]1:[0-9]+", client.base_url):
        raise HTTPException(403)
    now = bound(ticket_id, body)
    ev = now["evidence"]
    rid = ev["refund_id"]
    if ev["status"] not in ("unknown", "processing") or not permits(
        refund_options(ticket_id, now, {}), "sync"
    ):
        raise HTTPException(409, "当前状态无需查单")
    with m2_store.db() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS channel_checks(
            turn TEXT PRIMARY KEY,ticket TEXT,refund TEXT,created INTEGER DEFAULT(unixepoch()),outcome TEXT)""")
        saved = db.execute(
            """INSERT OR IGNORE INTO channel_checks(turn,ticket,refund,outcome)
            SELECT ?,?,?,'unverified' WHERE NOT EXISTS
            (SELECT 1 FROM channel_checks WHERE refund=? AND created>unixepoch()-60)""",
            (body.turn, ticket_id, rid, rid),
        )
        if saved.rowcount != 1:
            raise HTTPException(429, "请刷新记录，一分钟内无需重复查单")
    try:
        client._request("POST", f"/api/m5/refunds/{rid}/query")
    except (PortalUnavailable, PortalHTTPError):
        raise HTTPException(502, "未确认结果，请刷新门户") from None
    latest = investigate(ticket_id, None, None)
    state = latest["evidence"]
    if (
        "snapshot" not in latest
        or state["refund_id"] != rid
        or state["order_no"] != ev["order_no"]
        or not isinstance(now["snapshot"]["queries"], int)
        or latest["snapshot"]["queries"] != now["snapshot"]["queries"] + 1
    ):
        raise HTTPException(409, "未核实查询记录，请刷新")
    with m2_store.db() as db:
        db.execute(
            "UPDATE channel_checks SET outcome=? WHERE turn=?",
            (state["status"], body.turn),
        )
    return {"ok": True, "data": {"status": state["status"]}}


if __package__:
    from .review_turn import remember, investigate_turn
else:
    from review_turn import remember, investigate_turn


def follow_review(ticket_id, body, now):
    if not demo_ticket(ticket_id) or os.getenv("LAB_PLANNER") != "ark":
        raise HTTPException(403)
    return investigate_turn(ticket_id, body, now, bound, timeline, explain)
