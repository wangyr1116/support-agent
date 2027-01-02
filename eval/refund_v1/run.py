"""Reproduce with python -B -X utf8 eval/refund_v1/run.py. No external services."""
import csv
import json
import os
import sys
import time
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from fastapi import FastAPI
from fastapi.testclient import TestClient
from scripts import demo_investigation as demo, review_turn as turn, conditional_audit as audit
from refund_followup import explicit_choice


def table(name):
    with (HERE / name).open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f, delimiter="|"))


app = FastAPI()
app.post("/api/m3/tickets/{ticket_id}/inspect")(demo.inspect)


def replay(client, q, p):
    ctx = q["context"]
    question = q["question"]
    calls = []
    if "," in ctx:
        target = explicit_choice(question, ctx.split(","))
        return dict(action="select" if target else "clarify", answer=target or "", calls=[])
    channels = [] if q["channels"] == "-" else [
        dict(direction=x.split(":")[0], http_status=int(x.split(":")[1]))
        for x in q["channels"].split(",")]
    jobs = [] if q["job"] == "-" else [
        dict(job_type="submit_refund", status=q["job"], attempts=2)]
    ev = dict(order_no="O61", refund_id="R85", status=q["status"])
    now = dict(state="diagnosis", evidence=ev,
               snapshot=dict(job_rows=jobs, channel_rows=channels))
    token = "b" * 32
    key = turn.remember("T", token, now, dict(trace=[], missing=[]))
    if ctx == "changed_order":
        ev["order_no"] = "O62"
    if ctx == "changed_refund":
        ev["refund_id"] = "R86"

    def fake(prompt, context):
        if prompt == audit.GENERATE:
            calls.append("draft")
            return dict(items=[dict(text=p["draft"], refs=p["refs"].split(","))])
        assert prompt == audit.AUDIT
        calls.append("audit")
        return {"1": p["verdict"]}

    def route(*args):
        calls.append("route")
        return p["tool"]

    with (patch.object(demo, "bound", return_value=now) as bound,
          patch.object(turn, "call_tool", route),
          patch.object(audit, "report_json", fake),
          patch.object(demo, "explain", wraps=demo.explain) as tools,
          patch.object(demo, "run_chain", side_effect=AssertionError("unexpected replay"))):
        res = client.post("/api/m3/tickets/T/inspect",
                          json=dict(turn=token, review_id=key, question=question))
        data = res.json().get("data", {})
        return dict(action=data.get("review", str(res.status_code)),
                    answer=data.get("answer", ""), calls=calls,
                    reads=[x.args[2] for x in tools.call_args_list],
                    bindings=bound.call_count, audit=data.get("audit", {}).get("result"),
                    response=res.json())


def score(case, action, answer):
    return action == case["allowed"] and (case["must"] == "-" or
            all(term in answer for term in case["must"].split(",")))


def main():
    rows = []
    with (patch.dict(os.environ, {"LAB_QUERY_TICKET":"T","LAB_PLANNER":"ark","LAB_AUDIT":"1"}, clear=True),
          TestClient(app) as client,
          patch("socket.socket.connect", side_effect=AssertionError("network disabled"))):
        for c, p in zip(table("cases.psv"), table("probes.psv"), strict=True):
            assert c["id"] == p["id"]
            fields = {k:v for k,v in c.items() if k not in ("allowed","must","group","id")}
            start = time.perf_counter()
            result = replay(client, fields, p)
            ms = round(1000*(time.perf_counter()-start), 3)
            paired = p["draft"] != "-"
            raw = score(c, "verified", p["draft"]) if paired else None
            ok = score(c, result["action"], result["answer"])
            rows.append(dict(id=c["id"], candidate=p, raw_ok=raw, ok=ok,
                             elapsed_ms=ms, **result))
            print(c["id"],result["action"],result.get("audit"),raw,ok)
    print("matched",sum(r["ok"] for r in rows),len(rows))
    if "--save" in sys.argv:
        with (HERE/"trace.jsonl").open("x",encoding="utf8") as f:
            for row in rows:
                print(json.dumps(row,ensure_ascii=False),file=f)
    else:
        recorded = [json.loads(line) for line in (HERE/"trace.jsonl").read_text(encoding="utf8").splitlines()]
        for a,b in zip(rows, recorded, strict=True):
            a.pop("elapsed_ms")
            b.pop("elapsed_ms")
            assert a == b, a["id"]


if __name__ == "__main__":
    main()

