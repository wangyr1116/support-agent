"""Replay the seven frozen drafts, substituting live review only."""
import live
from live import patch, os, sys, TestClient, app, table, replay, events, json, ark, exchange, score
from scripts import conditional_audit as audit

if __name__ == "__main__":
    assert sys.argv[1:] == ["--live-public"] and os.getenv("ARK_API_KEY")
    assert ark.URL == "https://ark.cn-beijing.volces.com/api/v3/chat/completions"
    with (open("ark-fixed.jsonl","x",encoding="utf8") as out,
          patch.dict(os.environ,LAB_QUERY_TICKET="T",LAB_PLANNER="ark",LAB_AUDIT="1"),
          patch.object(ark,"exchange",exchange),TestClient(app) as client):
        for c,p in zip(table("cases.psv"),table("probes.psv"),strict=True):
            assert c["id"] == p["id"]
            if p["draft"] == "-":
                continue
            events.clear()
            def review(prompt,context):
                if prompt == audit.GENERATE:
                    return dict(items=[dict(text=p["draft"],refs=p["refs"].split(","))])
                assert prompt == audit.AUDIT
                return ark.report_json(prompt,context)
            with patch.object(audit,"report_json",review):
                r=replay(client,{k:c[k] for k in ("question","status","channels","job","context")},events)
            for item in events:
                item["role"]="audit"
            row=dict(id=c["id"],raw=score(c,"verified",p["draft"]),
                     ok=score(c,r["action"],r["answer"]),**r)
            print(json.dumps(row,ensure_ascii=False),file=out,flush=True)
            print(c["id"],r["audit"],row["ok"],flush=True)
            if r["audit"]=="unavailable" or r["action"]=="503":
                raise SystemExit("service error")
