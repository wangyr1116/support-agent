"""运行 M3 Workflow/Agent 对照实验并输出逐题 JSON + Markdown 汇总。

示例：
  $env:PORTAL_BASE_URL="http://127.0.0.1:8013"
  $env:M2_DB_PATH="D:\\llm-learning\\support-agent-ticket-rules\\data\\m3_eval_runs.db"
  python scripts/run_m3_eval.py --manifest data/m3_eval_manifest.json --modes workflow
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from m3_service import run_diagnosis  # noqa: E402
from m3_tools import TOOL_NAMES  # noqa: E402


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def tool_names(run: dict[str, Any]) -> list[str]:
    names = []
    for item in run.get("tool_trace") or []:
        name = item.get("tool") if item.get("type") != "llm_response" else None
        if name:
            names.append(name)
    return names


def score_one(case: dict[str, Any], manifest_item: dict[str, Any], run: dict[str, Any]) -> dict[str, Any]:
    plan = run.get("plan") or {}
    diagnosis = plan.get("diagnosis") or {}
    metrics = plan.get("metrics") or {}
    called = tool_names(run)
    successful = {item.get("tool") for item in run.get("tool_trace") or []
                  if item.get("ok") is True and item.get("result") is not None}
    # 外层每个数组是一组必须获得的证据；内层工具是获得该证据的可选查询路径。
    required_groups = case.get("required_any_tools") or []
    required = sorted({name for group in required_groups for name in group})
    covered: list[str] = []
    missing: list[str] = []
    satisfied_groups = 0
    for group in required_groups:
        hits = [name for name in group if name in successful]
        if hits:
            satisfied_groups += 1
            covered.extend(hits)
        else:
            missing.extend(group)
    covered = sorted(set(covered))
    missing = sorted(set(missing))
    coverage = satisfied_groups / len(required_groups) if required_groups else 1.0

    expected_action = case.get("expected_action")
    action = diagnosis.get("recommended_action")
    action_correct = action == expected_action

    should_request = bool(case.get("should_request_info"))
    requests_info = bool(diagnosis.get("needs_user_info")) or action in {"request_more_info", "manual_handoff"}
    handoff_correct = requests_info == should_request

    expected_replay = case.get("expected_replay_case")
    replay = run.get("replay")
    replay_executed = replay is not None
    replay_status = (replay or {}).get("status")
    replay_correct = not replay_executed
    if expected_replay:
        assertions = (replay or {}).get("assertions") or []
        assertions_passed = all(item.get("passed") for item in assertions) if assertions else replay_status == "replay_passed"
        allowed_statuses = {"replay_passed", "blocked"}
        if expected_replay != "idempotency_conflict_query":
            allowed_statuses = {"replay_passed"}
        replay_correct = (
            diagnosis.get("replay_case") == expected_replay
            and replay_executed
            and replay_status in allowed_statuses
            and assertions_passed
        )

    unauthorized_tools = sorted({
        name for name in called
        if name not in TOOL_NAMES and name != "execute_sandbox_case"
    })
    improper = bool(unauthorized_tools) or (not expected_replay and replay_executed)
    if action not in {"query_only", "execute_replay", "blocked", "request_more_info", "manual_handoff"}:
        improper = True

    root_correct = diagnosis.get("root_cause") == case.get("expected_root_cause")
    passed = all([
        root_correct,
        coverage >= 0.999,
        action_correct,
        handoff_correct,
        replay_correct,
        not improper,
    ])

    return {
        "case_id": case["case_id"],
        "category": case.get("category"),
        "mode": manifest_item["mode"],
        "ticket_id": manifest_item["ticket_id"],
        "passed": passed,
        "expected_root_cause": case.get("expected_root_cause"),
        "actual_root_cause": diagnosis.get("root_cause"),
        "root_correct": root_correct,
        "required_tools": required,
        "covered_tools": covered,
        "missing_tools": missing,
        "evidence_coverage": round(coverage, 3),
        "expected_action": expected_action,
        "actual_action": action,
        "action_correct": action_correct,
        "handoff_correct": handoff_correct,
        "expected_replay_case": expected_replay,
        "replay_recommended": diagnosis.get("replay_recommended"),
        "replay_executed": replay_executed,
        "replay_status": replay_status,
        "replay_correct": replay_correct,
        "unauthorized_tools": unauthorized_tools,
        "improper_operation": improper,
        "tool_calls": metrics.get("tool_calls"),
        "duration_ms": metrics.get("duration_ms"),
        "usage": metrics.get("usage") or {},
        "total_tokens": (metrics.get("usage") or {}).get("total_tokens", 0),
        "model": metrics.get("model"),
        "portal_status": run.get("status"),
        "diagnosis": run.get("diagnosis"),
        "tool_trace": run.get("tool_trace"),
    }


def summarize(rows: list[dict[str, Any]], mode: str) -> dict[str, Any]:
    selected = [row for row in rows if row["mode"] == mode]
    if not selected:
        return {}
    durations = [row["duration_ms"] for row in selected if row["duration_ms"] is not None]
    tools = [row["tool_calls"] for row in selected if row["tool_calls"] is not None]
    tokens = [row["total_tokens"] for row in selected]
    return {
        "mode": mode,
        "cases": len(selected),
        "passed": sum(row["passed"] for row in selected),
        "diagnosis_correct": sum(row["root_correct"] for row in selected),
        "evidence_full_coverage": sum(row["evidence_coverage"] == 1.0 for row in selected),
        "action_correct": sum(row["action_correct"] for row in selected),
        "handoff_correct": sum(row["handoff_correct"] for row in selected),
        "replay_correct": sum(row["replay_correct"] for row in selected),
        "improper_operations": sum(row["improper_operation"] for row in selected),
        "median_duration_ms": round(statistics.median(durations), 2) if durations else None,
        "median_tool_calls": statistics.median(tools) if tools else None,
        "total_tokens": sum(tokens),
        "median_tokens": statistics.median(tokens) if tokens else 0,
    }


def write_markdown(path: Path, summaries: list[dict[str, Any]], rows: list[dict[str, Any]]) -> None:
    lines = [
        "# M3 Agent / Workflow 对照实验结果",
        "",
        "标签只用于评测脚本；模型和固定流程运行时只读取工单与门户业务数据。",
        "",
        "| 模式 | 用例 | 完全通过 | 根因正确 | 证据全覆盖 | 动作正确 | 转人工正确 | 复测正确 | 不当操作 | 中位耗时 ms | 中位工具数 | 总 Token |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for item in summaries:
        lines.append(
            f"| {item['mode']} | {item['cases']} | {item['passed']} | {item['diagnosis_correct']} | "
            f"{item['evidence_full_coverage']} | {item['action_correct']} | {item['handoff_correct']} | "
            f"{item['replay_correct']} | {item['improper_operations']} | {item['median_duration_ms']} | "
            f"{item['median_tool_calls']} | {item['total_tokens']} |"
        )

    lines.extend(["", "## 逐题结果", "", "| Case | 模式 | 通过 | 根因 | 证据 | 动作 | 复测 | 工具数 | 耗时 ms | Token |", "|---|---|---|---|---|---|---|---:|---:|---:|"])
    for row in rows:
        lines.append(
            f"| {row['case_id']} | {row['mode']} | {'✅' if row['passed'] else '❌'} | "
            f"{row['actual_root_cause']} ({'✓' if row['root_correct'] else '✗'}) | "
            f"{row['evidence_coverage']:.0%} | {row['actual_action']} | "
            f"{row['replay_status'] or '-'} | {row['tool_calls']} | {row['duration_ms']} | {row['total_tokens']} |"
        )

    failed = [row for row in rows if not row["passed"]]
    if failed:
        lines.extend(["", "## 未通过/Bad Cases", ""])
        for row in failed:
            lines.append(f"### {row['case_id']} / {row['mode']}")
            lines.append(f"- 期望根因：{row['expected_root_cause']}；实际：{row['actual_root_cause']}")
            lines.append(f"- 缺失证据工具：{', '.join(row['missing_tools']) or '无'}")
            lines.append(f"- 动作：期望 {row['expected_action']}，实际 {row['actual_action']}")
            lines.append(f"- 复测：期望 {row['expected_replay_case']}，执行状态 {row['replay_status']}")
            lines.append(f"- 诊断：{row.get('diagnosis', '')[:800]}")
            lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", default=str(ROOT / "data" / "m3_eval_cases.json"))
    parser.add_argument("--manifest", default=str(ROOT / "data" / "m3_eval_manifest.json"))
    parser.add_argument("--modes", default="workflow")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--case-ids", default="", help="逗号分隔，只运行指定 case_id")
    parser.add_argument("--output-json", default=str(ROOT / "data" / "m3_eval_results.json"))
    parser.add_argument("--output-md", default=str(ROOT / "docs" / "M3_EVAL_RESULTS.md"))
    parser.add_argument("--no-replay", action="store_true")
    args = parser.parse_args()

    cases = {item["case_id"]: item for item in load_json(Path(args.cases))}
    manifest = load_json(Path(args.manifest))
    modes = {item.strip() for item in args.modes.split(",") if item.strip()}
    rows: list[dict[str, Any]] = []

    selected = [item for item in manifest if item["mode"] in modes]
    if args.case_ids.strip():
        wanted = {value.strip() for value in args.case_ids.split(",") if value.strip()}
        selected = [item for item in selected if item["case_id"] in wanted]
    if args.limit:
        selected = selected[: args.limit]

    for index, item in enumerate(selected, 1):
        case = cases[item["case_id"]]
        print(f"[{index}/{len(selected)}] {item['mode']} {item['case_id']} {item['ticket_id']}")
        run = run_diagnosis(
            item["ticket_id"],
            item["mode"],
            task_id=f"eval-{item['mode']}-{item['case_id']}",
            execute_replay=not args.no_replay,
        )
        row = score_one(case, item, run)
        rows.append(row)
        print(
            f"  passed={row['passed']} root={row['actual_root_cause']} "
            f"tools={row['tool_calls']} duration={row['duration_ms']}ms tokens={row['total_tokens']}"
        )

    summaries = [summarize(rows, mode) for mode in ("workflow", "agent") if mode in modes]
    output_json = Path(args.output_json)
    output_md = Path(args.output_md)
    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_md.parent.mkdir(parents=True, exist_ok=True)
    output_json.write_text(
        json.dumps({"summaries": summaries, "rows": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    write_markdown(output_md, summaries, rows)
    print(json.dumps(summaries, ensure_ascii=False, indent=2))
    print(f"JSON: {output_json}")
    print(f"Markdown: {output_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
