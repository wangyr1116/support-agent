"""Paired investigation benchmark. No model access unless --live is given."""
import copy
import json
import statistics
import sys
import time
from pathlib import Path
from unittest.mock import patch

from collect import plan

base = Path(__file__).resolve().parent
sys.path.insert(0, str(base.parents[1]))
from scripts import ark_planner as ark, demo_investigation as d

exchange = ark.exchange


def load(name):
    return [json.loads(line) for line in (base/name).read_text().splitlines()]


def visible(row, loss):
    obs, logs = copy.deepcopy(row["obs"]), row["logs"]
    if loss == "delivery":
        obs["delivery"] = []
    elif loss == "heartbeat_age_ms":
        obs["heartbeat_age_ms"] = None
    elif loss == "due":
        obs["job"]["due"] = None
    elif loss == "logs":
        logs = []
    return obs, logs


def run(row, spec, replay=None, fixed=False):
    _, loss, expected = spec
    obs, logs = visible(row, loss)
    job = dict(obs["job"], job_type="submit_refund")
    now = dict(evidence=dict(refund_id="current", status="pending" if not obs["calls"] else "processing"),
               snapshot=dict(job_rows=[job], channel_rows=obs["calls"]))
    # Reconstruct only the two counts read by explain(scope).
    sample = [{"aggregate_type":"refund", "aggregate_id":str(i),
               "status":"pending" if i < row["other"] else "succeeded"}
              for i in range(row["sample"])]
    calls = []
    trail = []
    original = iter(replay or [])

    def log_exchange(payload, key, stats):
        assert len(calls) < 4
        if replay is not None:
            entry = next(original)
            assert entry["request"] == payload
        else:
            start = time.monotonic()
            body = exchange(payload, key, stats)
            entry = dict(request=payload, choices=body["choices"], usage=body.get("usage"),
                         ms=round((time.monotonic()-start)*1000))
        calls.append(entry)
        return {"choices":entry["choices"]}

    def select(views, options):
        choice = ("channel","jobs","scope")[len(views)] if fixed else ark.choose_native(views, options)
        trail.append(dict(visible=copy.deepcopy(views), options=options, choice=choice))
        return choice

    with patch.object(d, "timeline", return_value=[dict(logs=logs)]), patch.object(
        d.PortalClient, "_request", return_value={"data":sample}
    ), patch.object(ark, "exchange", log_exchange):
        result = d.probe(now, select, "synthetic", reserve=True, retry=False, recover=False)
        if result["errors"]:
            raise RuntimeError(result["errors"])
        trace = result["trace"]
        present = ("jobs" in trace or ("logs" in trace and bool(result.get("log_events"))))
        complete = "channel" in trace and "scope" in trace and row["sample"]>0 and present
        # One bounded extra lookup in the experiment only, if execution logs were empty.
        extra = []
        if not present and "jobs" not in trace:
            facts = d.explain(now, "", "jobs")["jobs"]
            extra = [(j["job_type"], j["status"]) for j in facts]
        candidate = d.diagnose_runtime(obs) if not fixed else None
        if candidate == "unavailable":
            raise RuntimeError("incomplete response")
        decision = d.assess_runtime(obs)
        point = decision["point"]
        if replay is not None:
            assert len(calls) == len(replay)
        return dict(id=row["id"], truth=expected, trace=trace, trail=trail,
                    missing=result["missing"], coverage=complete, supplement=extra,
                    after=complete or bool(extra and "channel" in trace and "scope" in trace and row["sample"]),
                    candidate=candidate, final=point, confirmed=point==candidate and point!="uncertain",
                    recovery=decision["recover"], calls=calls)


def summary(fixed, dynamic):
    print("id truth path model checked extra")
    for r in dynamic:
        print(r["id"],r["truth"],"/".join(r["trace"]),r["candidate"],r["final"],len(r["supplement"]))
    for label, group, key, coverage in [("Workflow",fixed,"final","coverage"),
                                        ("Agent",dynamic,"candidate","coverage"),
                                        ("Enhanced",dynamic,"final","after")]:
        print(label, "correct, coverage, both, overclaim, tools",
              sum(r[key]==r["truth"] for r in group),sum(r[coverage] for r in group),
              sum(r[key]==r["truth"] and r[coverage] for r in group),
              sum(r[key] not in ("uncertain",r["truth"]) for r in group),
              sum(len(r["trace"])+int(coverage=="after" and bool(r["supplement"])) for r in group))
    print("confirmed, false confirms, recovery mismatches",
          sum(r["confirmed"] for r in dynamic),sum(r["confirmed"] and r["truth"]!=r["final"] for r in dynamic),
          sum(r["recovery"]!=(r["truth"]=="worker_stopped") for r in dynamic))
    for stage, part in [("routing",slice(0,3)),("diagnosis",slice(3,4)),("total",slice(None))]:
        groups = [r["calls"][part] for r in dynamic]
        print(stage, "median ms", statistics.median(sum(c["ms"] for c in g) for g in groups),
              "input/output",*[sum(c["usage"][key] for g in groups for c in g)
                                for key in ["prompt_tokens","completion_tokens"]])


if __name__ == "__main__":
    import os
    data = load("cases.jsonl")
    assert len(plan)==len(data)==10 and [r["id"] for r in data]==list(range(1,11))
    fixed = [run(row, spec, fixed=True) for row,spec in zip(data,plan)]
    if sys.argv[1:] == ["--live"]:
        with (base/"new.jsonl").open("x") as out:
            for row,spec in zip(data,plan):
                result = run(row, spec)
                print(json.dumps(result,ensure_ascii=False),file=out,flush=True)
                print("finished",row["id"],flush=True)
        dynamic = load("new.jsonl")
    elif not sys.argv[1:]:
        os.environ["ARK_API_KEY"] = "offline"
        dynamic = load("traces.jsonl")
        for row,spec,record in zip(data,plan,dynamic,strict=True):
            actual = run(row,spec,replay=record["calls"])
            assert json.loads(json.dumps(actual))==record
    else:
        raise SystemExit("use --live or omit for offline replay")
    summary(fixed,dynamic)
