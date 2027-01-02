"""Inspect the frozen records independently of the application and model SDK."""
import json
from pathlib import Path

root = Path(__file__).resolve().parent
rows = [json.loads(x) for x in (root/"traces.jsonl").read_text().splitlines()]
truth = ["unsent_notice", "uncertain", "not_due", "submit_timeout", "retry_notice",
         "worker_stopped", "uncertain", "submit_timeout", "uncertain", "uncertain"]
assert len(rows) == 10
for i,r in enumerate(rows,1):
    assert r["id"] == i and r["truth"] == truth[i-1]
    calls = r["calls"]
    assert len(calls)==4
    for c in calls:
        req = c["request"]
        assert req["model"]=="doubao-seed-evolving"
        assert all(k not in json.dumps(req) for k in
                   ("ticket_id","order_no","job_id","refund_id","Authorization","expected","truth"))
    route = [c["choices"][0]["message"]["tool_calls"][0]["function"]["name"] for c in calls[:3]]
    assert route==r["trace"] and len(set(route))==3
    assert {"scope","channel"} <= set(route)
    assert r["coverage"] == ("jobs" in route or i in {1,4,5,7,10})
    assert bool(r["supplement"]) == (not r["coverage"])
    message = calls[-1]["request"]["messages"][-1]["content"]
    signals = json.loads(message)
    if i==2:
        assert signals["last_heartbeat_ms_ago"] is None
    if i==9:
        assert signals["job"]["due"] is None
    if i in (7,10):
        assert not signals["channel_notifications"]
    assert json.loads(calls[-1]["choices"][0]["message"]["content"])["point"]==r["candidate"]
    print(i, r["candidate"]==truth[i-1], r["final"]==truth[i-1],r["coverage"], r["recovery"]==(i==6))
print("total tokens",sum(c["usage"]["total_tokens"] for r in rows for c in r["calls"]))
print("cached input",sum(c["usage"]["prompt_tokens_details"]["cached_tokens"] for r in rows for c in r["calls"]))
