"""Explicit opt-in only. Cherry and fallback providers are never used."""
from run import HERE, table, score, app, turn, demo, explicit_choice, TestClient, patch
from scripts import ark_planner as ark
import json
import os
import sys
import time
import hashlib

def replay(client, q, calls):
    ctx = q["context"]
    question = q["question"]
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

    with (patch.object(demo, "bound", return_value=now) as bound,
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


original = ark.exchange
used = 0
events = []


def exchange(payload, key, stats):
    global used
    if used >= 40 or payload["model"] != "doubao-seed-evolving":
        raise SystemExit("budget/model mismatch")
    used += 1
    start = time.perf_counter()
    meta = []
    try:
        result = original(payload, key, meta)
    except ark.RouteError as exc:
        raise SystemExit("stopped: " + str(exc)) from None
    choice = result["choices"][0]
    msg = choice["message"]
    names = [x["function"]["name"] for x in msg.get("tool_calls") or []]
    text = msg.get("content") or ""
    if key in text or not (names or text) or choice.get("finish_reason") == "length":
        raise SystemExit("invalid/incomplete response")
    role = "route" if names else ("draft" if len(events) == 0 else "audit")
    events.append(dict(role=role, model=result.get("model"), text=text, tools=names,
                       ms=round(1000*(time.perf_counter()-start)), usage=meta[0]))
    return result


def main():
    if sys.argv[1:] != ["--live-public"] or not os.environ.get("ARK_API_KEY"):
        raise SystemExit("requires explicit --live-public and Ark credentials")
    assert ark.URL == "https://ark.cn-beijing.volces.com/api/v3/chat/completions"
    raw = (HERE/"cases.psv").read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest() == "ce38789b0ed25530505f72608b8f90f60d77728e"
    with (open("ark-results.jsonl","x",encoding="utf8") as log,
          patch.dict(os.environ, LAB_QUERY_TICKET="T", LAB_PLANNER="ark", LAB_AUDIT="1"),
          patch.object(ark,"exchange",exchange), TestClient(app) as client):
        for case in table("cases.psv"):
            events.clear()
            q = {k:v for k,v in case.items() if k not in ("allowed","must","group","id")}
            r = replay(client,q,events)
            ok = score(case,r["action"],r["answer"])
            print(json.dumps(dict(id=case["id"],ok=ok,**r),ensure_ascii=False),file=log,flush=True)
            print(case["id"],r["action"],len(events),used,flush=True)
            if r["action"] == "503" or r.get("audit") == "unavailable":
                raise SystemExit("stop on service error")


if __name__ == "__main__":
    main()
