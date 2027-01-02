"""Run only on synthetic data. python eval/audit_pair/run.py --live NEW_DIRECTORY"""
import json
import sys
import time
from pathlib import Path
from unittest.mock import patch
from hashlib import sha256

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from scripts import conditional_audit as audit, ark_planner as ark


def main(out):
    out.mkdir(exist_ok=False)
    inputs = [HERE / "cases.psv", HERE / "protocol.md", Path(audit.__file__), Path(__file__)]
    (out/"freeze.json").write_text(json.dumps({p.name:sha256(p.read_bytes()).hexdigest()
                                              for p in inputs}, indent=2))
    calls = []
    def exchange(payload, key, stats):
        if len(calls) >= 40:
            raise RuntimeError("budget")
        meta = []
        start = time.monotonic()
        result = ark_exchange(payload, key, meta)
        calls.append(dict(seconds=round(time.monotonic()-start,3),usage=meta))
        return result

    ark_exchange = ark.exchange
    for line in inputs[0].read_text(encoding="utf8").splitlines():
        cid, status, codes, jobs, q, _, ref, positive, negative = line.split("|")
        data = dict(attempts=[dict(direction=k,http_status=int(v)) for k,v in
                              (x.split(":") for x in codes.split(",") if x)],
                    jobs=[dict(job_type=k,status=v) for k,v in
                          (x.split(":") for x in jobs.split(",") if x)])
        now = dict(evidence=dict(status=status), snapshot=dict(job_rows=data["jobs"]))
        reason = audit.trigger(q, now)
        assert reason
        for mode, candidate in (("natural",None),("valid",positive),("invalid",negative)):
            record = dict(case=cid,mode=mode,model=ark.MODEL)
            start = len(calls)
            def ask(prompt, context):
                role = "draft" if prompt == audit.GENERATE else "review"
                record[role] = (dict(items=[dict(text=candidate, refs=[ref])])
                                if role == "draft" and candidate else ark.report_json(prompt, context))
                return record[role]
            with patch.object(ark,"exchange",exchange), patch.object(audit,"report_json",ask):
                state, _ = audit.assess(q,reason,now,data)
            record.update(result=state["result"],calls=calls[start:])
            with (out/"trace.jsonl").open("a",encoding="utf8") as f:
                print(json.dumps(record,ensure_ascii=False),file=f)
            if state["result"] == "unavailable":
                raise SystemExit("unavailable")
        print(cid,len(calls),flush=True)


if __name__ == "__main__" and len(sys.argv)==3 and sys.argv[1]=="--live":
    main(Path(sys.argv[2]))
