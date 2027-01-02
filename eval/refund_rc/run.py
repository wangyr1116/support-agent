"""Replay by default. --live writes to a new file only."""
import json
import sys
import statistics
import time
from pathlib import Path
from unittest.mock import patch

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parents[1]))
from scripts import demo_investigation as demo, ark_planner

cases = list(map(json.loads, (here / "cases.jsonl").read_text().splitlines()))
saved = here / "results.jsonl"
if sys.argv[1:] == ["--live"]:
    exchange = ark_planner.exchange
    def traced(payload, key, stats):
        response = exchange(payload, key, usage)
        record["reply"] = response["choices"][0]["message"]["content"]
        return response

    with (here / "new.jsonl").open("x") as out, patch.object(ark_planner, "exchange", traced):
        for case in cases:
            usage = []
            record = dict(id=case["id"], model=ark_planner.MODEL, usage=usage)
            start = time.monotonic()
            record["candidate"] = demo.diagnose_runtime(case["obs"])
            record["ms"] = round(1000 * (time.monotonic() - start))
            print(json.dumps(record), file=out, flush=True)
            if record["candidate"] == "unavailable":
                raise SystemExit("service unavailable")
    saved = here / "new.jsonl"

rows = list(map(json.loads, saved.read_text().splitlines()))
scores = []
for c, r in zip(cases, rows, strict=True):
    assert r["id"] == c["id"]
    with patch.object(demo, "report_json", return_value=json.loads(r["reply"])):
        predicted = demo.diagnose_runtime(c["obs"])
    assert predicted == r["candidate"]
    a = demo.assess_runtime(c["obs"])
    truth, final = c["expected"], a["point"]
    verified = predicted == final and final != "uncertain"
    scores.append([predicted == truth, final == truth, verified,
                   verified and predicted != truth, a["recover"] == c["recover"]])
    if predicted != truth or final != truth:
        print(c["id"], truth, predicted, final)
print("N, candidate, rules/display, verified, false verifies, recovery agreement",
      len(rows), *map(sum, zip(*scores)))
print("median ms", statistics.median(r["ms"] for r in rows))
print("tokens", sum(u["total_tokens"] for r in rows for u in r["usage"]))
