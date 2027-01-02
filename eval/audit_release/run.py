"""Default offline. --live creates a new trace, never overwrites it."""
import sys, json, hashlib
from pathlib import Path
from unittest.mock import patch

D = Path(__file__).resolve().parent
sys.path.insert(0,str(D.parents[1]))
from scripts import conditional_audit as a, ark_planner as ark


def parse(line):
    cid,status,codes,jobs,q,*_ = line.split("|")
    data = dict(attempts=[dict(direction=k,http_status=int(v)) for k,v in
                          (x.split(":") for x in codes.split(",") if x)],
                jobs=[dict(job_type=k,status=v) for k,v in
                      (x.split(":") for x in jobs.split(",") if x)])
    now = dict(evidence=dict(status=status),snapshot=dict(job_rows=data["jobs"]))
    return cid,(q,a.trigger(q,now),now,data)


def read(name):
    return (D/name).read_text(encoding="utf8").splitlines()


def main(live):
    frozen = {p.name:hashlib.sha256(p.read_text(encoding="utf8").encode()).hexdigest()
              for p in (D/"cases.psv", Path(__file__), Path(a.__file__))}
    if live:
        with (D/"freeze.json").open("x") as f:
            json.dump(frozen,f)
        output = (D/"trace.jsonl").open("x",encoding="utf8")
    else:
        assert frozen==json.loads((D/"freeze.json").read_text())
        saved = iter(map(json.loads,read("trace.jsonl")))
    old = dict(parse(l) for l in read("../audit_pair/cases.psv"))
    trials = []
    for r in map(json.loads,read("../audit_pair/results/trace.jsonl")):
        if r["mode"]=="natural":
            trials.append((r["case"],old[r["case"]],r["draft"]))
    trials.extend((*parse(l),None) for l in read("cases.psv"))
    total=0
    for cid,args,draft in trials:
        assert args[1]
        record = dict(case=cid,model=ark.MODEL)
        if not live:
            prior = next(saved)
        def reply(prompt,context):
            nonlocal total
            key="draft" if prompt==a.GENERATE else "review"
            if key=="draft" and draft:
                return draft
            total+=1
            assert total<=25
            record[key]=ark.report_json(prompt,context) if live else prior[key]
            return record[key]
        with patch.object(a,"report_json",reply):
            state,_=a.assess(*args)
        record["result"]=state["result"]
        assert state["result"]!="unavailable"
        if live:
            print(json.dumps(record,ensure_ascii=False),file=output,flush=True)
        else:
            assert record==prior
        print(cid,state["result"],flush=True)
    print("calls",total)
    if not live:
        assert next(saved,None) is None


if __name__=="__main__":
    main(sys.argv[1:]==["--live"])
