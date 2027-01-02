"""Offline replay. No model or portal connection."""
import json
from pathlib import Path
from statistics import median
from run import HERE, audit, sha256, patch

# Replay the historical grading rules from the frozen commit, including CRLF checkouts.
import subprocess
from types import ModuleType
old = subprocess.check_output(["git","show","389d6b6:scripts/conditional_audit.py"],cwd=HERE)
audit = ModuleType("scripts.frozen_audit")
audit.__package__ = "scripts"
for filename, digest in json.loads((HERE/"results/freeze.json").read_text()).items():
    content = old if filename=="conditional_audit.py" else (HERE/filename).read_bytes()
    lf = content.replace(b"\r\n", b"\n")
    assert digest in {sha256(lf).hexdigest(), sha256(lf.replace(b"\n",b"\r\n")).hexdigest()}
exec(compile(old, "frozen_audit", "exec"), audit.__dict__)
grades = json.loads((HERE/"grades.json").read_text())
cases = {r.split("|")[0]:r.split("|")[1:] for r in (HERE/"cases.psv").read_text(encoding="utf8").splitlines()}
rows = [json.loads(l) for l in (HERE/"results/trace.jsonl").read_text(encoding="utf8").splitlines()]
assert len(rows)==30 and len({(r["case"],r["mode"]) for r in rows})==30
for r in rows:
    status, codes, jobs, q, _, ref, pos, neg = cases[r["case"]]
    data = dict(attempts=[dict(direction=k,http_status=int(v)) for k,v in
                         (x.split(":") for x in codes.split(",") if x)],
                jobs=[dict(job_type=k,status=v) for k,v in
                      (x.split(":") for x in jobs.split(",") if x)])
    now = dict(evidence=dict(status=status), snapshot=dict(job_rows=data["jobs"]))
    if r["mode"]!="natural":
        assert r["draft"]==dict(items=[dict(text=pos if r["mode"]=="valid" else neg,refs=[ref])])
    replies=[r["draft"]]+([r["review"]] if "review" in r else [])
    with patch.object(audit,"report_json",side_effect=replies) as ask:
        state,_ = audit.assess(q,audit.trigger(q,now),now,data)
        assert state["result"]==r["result"] and ask.call_count==len(replies)
    r["good"] = grades[r["case"]] if r["mode"]=="natural" else r["mode"]=="valid"
for natural in [True,False]:
    subset=[r for r in rows if (r["mode"]=="natural")==natural]
    for stage, kept in [("draft",subset),("rules",[r for r in subset if "review" in r]),
                        ("audit",[r for r in subset if r["result"]=="passed"])]:
        print(natural,stage,sum(r["good"] for r in kept),len(kept),len(subset))
calls=[c for r in rows for c in r["calls"]]
print(len(calls),sum(c["usage"][0]["total_tokens"] for c in calls),
      median(r["calls"][-1]["seconds"] for r in rows if r["mode"]=="natural" and "review" in r))
