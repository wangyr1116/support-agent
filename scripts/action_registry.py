"""Local workbench action policy. The client never provides executable paths."""

import json
import os
from pathlib import Path

RULES = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf8"))
POLICY = {
    "sync": ("updates_original", "authorized_operator", True),
    "view": ("read_only", "viewer", False),
    "focus": ("read_only", "viewer", False),
    "draft": ("draft_only", "operator", False),
    "replay": ("isolated", "sandbox_operator", False),
}
ALLOWED = {
    "refund": {"view", "focus", "draft", "sync", "replay"},
    "user_api": {"draft", "replay"},
}


def resolve(business, facts):
    available = []
    for rule in RULES:
        if rule["business"] != business or rule["executor"] not in ALLOWED[business]:
            continue
        if not rule["when"] or not all(
            k in facts and (facts[k] in v if isinstance(v, list) else facts[k] == v)
            for k, v in rule["when"].items()
        ):
            continue
        risk, permission, confirm = POLICY[rule["executor"]]
        available.append(dict(rule, risk=risk, permission=permission, confirm=confirm))
    return available


def demo_ticket(ticket_id):
    if ticket_id == os.getenv("LAB_QUERY_TICKET"):
        return True
    if not ticket_id or not os.getenv("DEMO_DIALOG_TOKEN"):
        return False
    import re
    import requests
    base = os.getenv("PORTAL_BASE_URL","")
    if not re.fullmatch(r"http://127[.]0[.]0[.]1:[0-9]+",base) or not re.fullmatch(r"T[0-9a-f]{28}", ticket_id):
        return False
    try:
        with requests.Session() as client:
            client.trust_env = False
            resp = client.get(base+"/lab/issued/"+ticket_id,timeout=2,allow_redirects=False,
                              headers={"X-Demo-Support":os.environ["DEMO_DIALOG_TOKEN"]})
            return resp.status_code == 200 and resp.json().get("issued") is True
    except (requests.RequestException,ValueError):
        return False


def refund_options(ticket_id, result, plans):
    ev = result.get("evidence", {})
    snap = result.get("snapshot") or {}
    rows = snap.get("channel_rows", [])
    submits = [r for r in rows if r.get("direction") == "submit"]
    stage = result.get("state")
    identified = bool(ev.get("refund_id") and ev.get("order_no"))
    conflict = (
        stage == "manual_handoff" or len(submits) > 1 or (bool(snap) and not identified)
    )
    return resolve(
        "refund",
        dict(
            stage=stage,
            bound=bool(snap),
            identified=identified,
            conflict=conflict,
            authorized=demo_ticket(ticket_id),
            status=ev.get("status"),
            submitted=len(submits) == 1 and submits[0].get("http_status") in (202, 504),
            job_issue=ev.get("status") == "pending"
            or any(
                j.get("status") in ("retry", "dead") for j in snap.get("job_rows", [])
            ),
            attempts=bool(rows),
            replay=bool(plans) and not conflict,
        ),
    )


def permits(options, executor):
    return any(o["executor"] == executor for o in options)
