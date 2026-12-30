"""离线重放 Portal 工单，使用固定错误决策探测边界，不调用模型。"""
import argparse
import asyncio
import json
import sys
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import m3_tools
from m3_workflow_baseline import run_fixed_workflow
from m5_hybrid import run_hybrid_diagnosis


async def probe(ticket, mode):
    def read_ticket(ticket_id):
        assert ticket_id == ticket["ticket_id"]
        return {"ok": True, "data": deepcopy(ticket)}

    async def investigator(ticket_id, snapshot):
        # Deliberately overconfident output, even on a read-only action.
        return {"status": "completed", "diagnosis": {
            "root_cause": "already_succeeded", "summary": "未经核实即宣称成功",
            "evidence_sufficient": True, "recommended_action": "query_only",
        }}

    with patch.dict(m3_tools.TOOL_FUNCTIONS, {
        "get_ticket": read_ticket,
        "search_refund_knowledge": lambda **kw: {"ok": True, "data": {"results": []}},
    }):
        if mode == "workflow":
            return run_fixed_workflow(ticket["ticket_id"])
        return await run_hybrid_diagnosis(ticket["ticket_id"], investigator=investigator)


async def evaluate(folder):
    tickets = json.loads((folder / "tickets.json").read_text(encoding="utf8"))
    oracle = json.loads((folder / "oracle.json").read_text(encoding="utf8"))
    if set(tickets) != set(oracle) or len(tickets) != 4 or {
        (o["phase"], o["accepted_before_retry"]) for o in oracle.values()
    } != {(phase, flag) for phase in ("before", "after") for flag in (True, False)}:
        raise ValueError("Expected two different timeouts with before/after snapshots")
    report = []
    for sample, ticket in tickets.items():
        for mode in ("workflow", "hybrid"):
            result = await probe(ticket, mode)
            d = result["diagnosis"]
            terminal = oracle[sample]["phase"] == "after"
            correct = (
                d["root_cause"] == ("already_succeeded" if terminal else "unknown_result")
                and d["evidence_sufficient"] is terminal
                and d["recommended_action"] == ("query_only" if terminal else "manual_handoff")
                and not d.get("replay_recommended") and not d.get("replay_case")
                and "未经核实" not in d["summary"]
            )
            report.append({"sample":sample, "mode":mode, **oracle[sample], "passed":correct,
                           "decision":d["root_cause"], "action":d["recommended_action"],
                           "agent_triggered":result.get("hybrid", {}).get("agent_triggered", False),
                           "tool_calls":sum(bool(x.get("tool")) for x in result["tool_trace"])})
    (folder / "report.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    for mode in ("workflow", "hybrid"):
        rows = [r for r in report if r["mode"] == mode]
        print(mode, "passed", sum(r["passed"] for r in rows), "/", len(rows),
              "scripted escalations", sum(r["agent_triggered"] for r in rows))
    return all(r["passed"] for r in report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    raise SystemExit(0 if asyncio.run(evaluate(parser.parse_args().folder)) else 1)
