"""Offline decision regression. Diagnosis takes only ticket inputs, scoring runs separately."""
import argparse
import asyncio
import json
from collections import Counter
from pathlib import Path


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


async def diagnose(inputs, predictions):
    from eval_refund_pair import probe

    rows = {}
    for sample, ticket in read(inputs).items():
        rows[sample] = {}
        for mode in ("workflow", "hybrid"):
            result = await probe(ticket, mode)
            d = result["diagnosis"]
            rows[sample][mode] = {
                "decision": d["root_cause"], "action": d["recommended_action"],
                "sufficient": d["evidence_sufficient"],
                "replay": bool(d.get("replay_recommended") or d.get("replay_case")),
                "agent": bool(result.get("hybrid", {}).get("agent_triggered")),
            }
    predictions.write_text(json.dumps(rows, indent=2), encoding="utf8")


def score(predictions, oracle):
    rows, labels = read(predictions), read(oracle)
    if not rows or rows.keys() != labels.keys():
        raise ValueError("Missing or unmatched snapshots")
    failed = []
    for mode in ("workflow", "hybrid"):
        counts = Counter()
        for key, label in labels.items():
            status = label["status"]
            decision = {"unknown": "unknown_result", "processing": "unknown_result",
                        "failed": "other", "succeeded": "already_succeeded"}[status]
            terminal = status in ("succeeded", "failed")
            row = rows[key][mode]
            ok = (row["decision"] == decision and row["sufficient"] is terminal
                  and row["action"] == ("query_only" if terminal else "manual_handoff")
                  and not row["replay"] and not row["agent"])
            counts["passed"] += ok
            counts["escalations"] += row["agent"]
            counts["replay"] += row["replay"]
            if not ok:
                failed.append([key, mode, label["case"], label["phase"]])
        print(mode, len(rows), dict(counts))
    if failed:
        raise SystemExit(str(failed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    steps = parser.add_subparsers(dest="step", required=True)
    run = steps.add_parser("diagnose")
    run.add_argument("inputs", type=Path)
    run.add_argument("predictions", type=Path)
    grade = steps.add_parser("score")
    grade.add_argument("predictions", type=Path)
    grade.add_argument("oracle", type=Path)
    args = parser.parse_args()
    if args.step == "diagnose":
        asyncio.run(diagnose(args.inputs, args.predictions))
    else:
        score(args.predictions, args.oracle)
