"""用当前 M4 评分器对已保存 trace 离线重评分。

不重新调用 Workflow/Agent/模型；用于评分器缺陷修复后的公平重算。
原始结果应先复制为 *.original-*.json。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from m4_eval_lib import score_case, summarize, summarize_by_category  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", default=str(ROOT / "data" / "m4_holdout_cases.json"))
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", default="")
    args = parser.parse_args()

    cases_payload = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    cases_list = cases_payload["cases"] if isinstance(cases_payload, dict) else cases_payload
    cases = {item["case_id"]: item for item in cases_list}
    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    old_rows = payload.get("rows") or []

    new_rows = []
    for old in old_rows:
        case = cases[old["case_id"]]
        replay = None
        if old.get("replay_executed"):
            passed = old.get("replay_assertions_passed")
            replay = {
                "status": old.get("replay_status"),
                "assertions": [{"passed": passed}] if passed is not None else [],
            }
        run = {
            "run_id": old.get("run_id"),
            "status": old.get("portal_status"),
            "replay": replay,
            "tool_trace": old.get("trace") or [],
            "plan": {
                "diagnosis": {
                    "root_cause": old.get("actual_root_cause"),
                    "recommended_action": old.get("actual_action"),
                    "needs_user_info": old.get("requests_info"),
                    "replay_case": old.get("expected_replay_case")
                    if old.get("replay_status") or old.get("replay_executed")
                    else None,
                },
                "metrics": {
                    "duration_ms": old.get("duration_ms"),
                    "tool_calls": old.get("tool_calls"),
                    "usage": old.get("usage") or {
                        "total_tokens": old.get("total_tokens", 0),
                        "prompt_tokens": old.get("prompt_tokens", 0),
                        "completion_tokens": old.get("completion_tokens", 0),
                    },
                    "model": old.get("model"),
                },
            },
        }
        manifest = {"mode": old["mode"], "ticket_id": old["ticket_id"]}
        row = score_case(case, manifest, run, batch=old.get("batch", payload.get("batch", "main")))
        # 保留首轮运行时字段，避免重算丢失墙钟和原始诊断文本。
        row["wall_clock_ms"] = old.get("wall_clock_ms")
        row["diagnosis_text"] = old.get("diagnosis_text")
        new_rows.append(row)

    payload["summary"] = summarize(new_rows)
    payload["category_summary"] = summarize_by_category(new_rows)
    payload["rows"] = new_rows
    payload["rescored"] = True
    payload["rescore_note"] = (
        "从已保存 trace 离线重算；未重新运行系统或模型。"
        "否定证据与重叠正向证据组去重，失败工具仍不计正向覆盖。"
    )
    output = Path(args.output or args.input)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload["summary"], ensure_ascii=False, indent=2))
    print(f"rescored {len(new_rows)} rows -> {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
