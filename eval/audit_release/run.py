"""Replay archived responses offline using the original audited source."""

import sys
import json
import hashlib
from pathlib import Path
from unittest.mock import patch

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parents[1]))
from scripts import ark_planner as ark  # noqa: E402


def parse(line):
    cid, status, codes, jobs, q, *_ = line.split("|")
    data = dict(
        attempts=[
            dict(direction=k, http_status=int(v))
            for k, v in (x.split(":") for x in codes.split(",") if x)
        ],
        jobs=[
            dict(job_type=k, status=v)
            for k, v in (x.split(":") for x in jobs.split(",") if x)
        ],
    )
    now = dict(evidence=dict(status=status), snapshot=dict(job_rows=data["jobs"]))
    return cid, (q, a.trigger(q, now), now, data)


def read(name):
    return (D / name).read_text(encoding="utf8").splitlines()


def main():
    # The first round belongs to fe2fabb. Verify the exact historical source before replay.
    import subprocess
    from types import ModuleType

    global a
    old = subprocess.check_output(
        ["git", "show", "fe2fabb:scripts/conditional_audit.py"], cwd=D
    )
    a = ModuleType("scripts.frozen_audit")
    a.__package__ = "scripts"

    frozen = {
        p.name: hashlib.sha256(p.read_text(encoding="utf8").encode()).hexdigest()
        for p in (D / "cases.psv",)
    }
    frozen["conditional_audit.py"] = hashlib.sha256(old).hexdigest()
    frozen["run.py"] = hashlib.sha256(
        subprocess.check_output(
            ["git", "show", "fe2fabb:eval/audit_release/run.py"], cwd=D
        )
    ).hexdigest()
    assert frozen == json.loads((D / "freeze.json").read_text())
    exec(compile(old, "frozen_audit", "exec"), a.__dict__)
    saved = iter(map(json.loads, read("trace.jsonl")))
    old = dict(parse(line) for line in read("../audit_pair/cases.psv"))
    trials = []
    for r in map(json.loads, read("../audit_pair/results/trace.jsonl")):
        if r["mode"] == "natural":
            trials.append((r["case"], old[r["case"]], r["draft"]))
    trials.extend((*parse(line), None) for line in read("cases.psv"))
    total = 0
    for cid, args, draft in trials:
        assert args[1]
        record = dict(case=cid, model=ark.MODEL)
        prior = next(saved)

        def reply(prompt, context):
            nonlocal total
            key = "draft" if prompt == a.GENERATE else "review"
            if key == "draft" and draft:
                return draft
            total += 1
            assert total <= 25
            record[key] = prior[key]
            return record[key]

        with patch.object(a, "report_json", reply):
            state, _ = a.assess(*args)
        record["result"] = state["result"]
        assert state["result"] != "unavailable"
        assert record == prior
        print(cid, state["result"], flush=True)
    print("calls", total)
    assert next(saved, None) is None


if __name__ == "__main__":
    main()
