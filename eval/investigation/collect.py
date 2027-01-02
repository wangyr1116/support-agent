"""Collect minimal synthetic evidence in a disposable followup_lab database."""
import json
import runpy
import subprocess
import sys
import time
import uuid
from pathlib import Path
from unittest.mock import patch

import requests

base = Path(__file__).resolve().parent
# Injection, simulated telemetry loss, expected observable finding.
plan = [
    ("callback", "", "unsent_notice"),
    ("queue", "heartbeat_age_ms", "uncertain"),
    ("scheduled", "", "not_due"),
    ("submit_timeout", "", "submit_timeout"),
    ("delivery_fail", "", "retry_notice"),
    ("queue", "", "worker_stopped"),
    ("callback", "delivery", "uncertain"),
    ("submit_timeout", "logs", "submit_timeout"),
    ("scheduled", "due", "uncertain"),
    ("delivery_fail", "delivery", "uncertain"),
]


def collect(env):
    origin = env["PORTAL_BASE_URL"]
    client = requests.Session()
    client.trust_env = False

    def api(path, body=None, private=False):
        headers = {"Origin": origin}
        if private:
            headers["X-Demo-Support"] = env["DEMO_DIALOG_TOKEN"]
        r = client.request("GET" if body is None else "POST", origin+path,
                           json=body, headers=headers, timeout=10, allow_redirects=False)
        if r.status_code not in (200, 201):
            raise RuntimeError(r.status_code)
        return r.json()

    with (base/"fresh.jsonl").open("x") as out:
        for i, (mode, loss, expected) in enumerate(plan, 1):
            order = api("/lab/checkout", dict(amount=10000, request=str(uuid.uuid4()), integrated=True))["order_no"]
            api("/lab/checkout/"+order, {"action":"pay"})
            api("/lab/settings", {"target":mode})
            rid = api("/lab/orders/"+order+"/refund", dict(amount=1100+100*i, request=str(uuid.uuid4())))["refund_id"]
            for _ in range(90):
                if api("/lab/refunds/"+rid+"/progress")["attention"]:
                    break
                time.sleep(.1)
            else:
                raise RuntimeError("missing attention")
            tid = api("/lab/refunds/"+rid+"/escalate", {})["ticket_id"]
            obs = api("/lab/observations/"+tid+"/"+rid, private=True)
            assert obs.pop("refund_id") == rid
            obs["job"].pop("job_id")
            trace = api("/lab/timeline/"+tid)["data"]
            assert trace["refund_id"] == rid
            logs = [{k:r.get(k) for k in ("event","status","http")}
                    for e in trace["events"] for r in e.get("logs", [])][:12]
            jobs = api("/api/m5/jobs?limit=50")["data"]
            count = len({j["aggregate_id"] for j in jobs if j.get("aggregate_type")=="refund"
                         and j["aggregate_id"] != rid and j["status"] in ("pending","retry","dead")})
            row = dict(id=i, obs=obs, logs=logs, sample=len(jobs), other=count)
            print(json.dumps(row), file=out, flush=True)
            print("collected", i, flush=True)


if __name__ == "__main__":
    run = subprocess.run

    def intercept(args, *a, **kw):
        if "scripts/followup_demo.py" in args:
            return collect(kw["env"])
        return run(args, *a, **kw)

    sys.path.insert(0, str(base.parents[1]/"scripts"))
    sys.argv = ["scripts/followup_lab.py", "--demo"]
    with patch.object(subprocess, "run", intercept):
        runpy.run_path(sys.argv[0], run_name="__main__")
