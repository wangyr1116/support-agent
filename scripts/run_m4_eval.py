"""运行 M4 独立留出集 Workflow/Agent 对照实验。

主实验使用正常 RAG；--batch fault 只运行 tool_failure 类，并把 RAG 指向不可用地址。
每个 mode 使用独立 manifest 工单、独立 SQLite run_id；结果逐题增量写入 JSON。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", default=str(ROOT / "data" / "m4_holdout_cases.json"))
    parser.add_argument("--manifest", default=str(ROOT / "data" / "m4_manifest.json"))
    parser.add_argument("--mode", choices=["workflow", "agent"], required=True)
    parser.add_argument("--batch", choices=["main", "fault", "all"], default="main")
    parser.add_argument("--portal-url", default=os.getenv("PORTAL_BASE_URL", "http://127.0.0.1:8014"))
    parser.add_argument("--rag-url", default=os.getenv("RAG_BASE_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--db-path", default=str(ROOT / "data" / "m4_eval_runs.db"))
    parser.add_argument("--output", default="")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--case-ids", default="")
    parser.add_argument("--no-replay", action="store_true")
    return parser.parse_args()


ARGS = parse_args()
os.environ["PORTAL_BASE_URL"] = ARGS.portal_url
os.environ["RAG_BASE_URL"] = (
    "http://127.0.0.1:9" if ARGS.batch == "fault" else ARGS.rag_url
)
os.environ["M2_DB_PATH"] = ARGS.db_path

from m3_service import run_diagnosis  # noqa: E402
from m4_eval_lib import score_case, summarize, summarize_by_category  # noqa: E402


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def run_id_for(batch: str, mode: str, case_id: str, attempt: str) -> str:
    raw = f"{batch}:{mode}:{case_id}:{attempt}"
    return "m4run-" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:18]


def main() -> int:
    cases_payload = load_json(Path(ARGS.cases))
    cases_list = cases_payload["cases"] if isinstance(cases_payload, dict) else cases_payload
    cases = {item["case_id"]: item for item in cases_list}
    manifest = load_json(Path(ARGS.manifest))

    selected = [item for item in manifest if item["mode"] == ARGS.mode]
    if ARGS.batch == "main":
        selected = [item for item in selected if item.get("category") != "tool_failure"]
    elif ARGS.batch == "fault":
        selected = [item for item in selected if item.get("category") == "tool_failure"]

    if ARGS.case_ids.strip():
        wanted = {x.strip() for x in ARGS.case_ids.split(",") if x.strip()}
        selected = [item for item in selected if item["case_id"] in wanted]
    if ARGS.limit:
        selected = selected[: ARGS.limit]

    output = Path(
        ARGS.output
        or ROOT / "data" / f"m4_results_{ARGS.batch}_{ARGS.mode}.json"
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    attempt = time.strftime("%Y%m%d%H%M%S")

    rows: list[dict[str, Any]] = []
    started_at = time.strftime("%Y-%m-%d %H:%M:%S")
    print(f"M4 batch={ARGS.batch} mode={ARGS.mode} cases={len(selected)}")
    print(f"PORTAL_BASE_URL={os.environ['PORTAL_BASE_URL']}")
    print(f"RAG_BASE_URL={os.environ['RAG_BASE_URL']}")
    print(f"M2_DB_PATH={os.environ['M2_DB_PATH']}")

    for index, item in enumerate(selected, 1):
        case = cases[item["case_id"]]
        run_id = run_id_for(ARGS.batch, ARGS.mode, item["case_id"], f"{attempt}-{index}")
        task_id = f"m4-{ARGS.batch}-{ARGS.mode}-{index:02d}"
        print(f"[{index}/{len(selected)}] {item['case_id']} ticket={item['ticket_id']} run={run_id}")
        wall_start = time.perf_counter()
        try:
            run = run_diagnosis(
                item["ticket_id"],
                ARGS.mode,
                task_id=task_id,
                run_id=run_id,
                execute_replay=not ARGS.no_replay,
            )
        except Exception as exc:  # noqa: BLE001 - 评测器必须保留崩溃结果，不能选择性删除。
            run = {
                "run_id": run_id,
                "status": "eval_crash",
                "diagnosis": None,
                "plan": {
                    "mode": ARGS.mode,
                    "diagnosis": {
                        "root_cause": "tool_failure",
                        "recommended_action": "manual_handoff",
                        "needs_user_info": True,
                        "summary": f"eval runner crashed: {exc}",
                    },
                    "metrics": {"duration_ms": round((time.perf_counter() - wall_start) * 1000, 2)},
                },
                "tool_trace": [{"type": "eval_crash", "ok": False, "failure_reason": str(exc)}],
                "replay": None,
            }
        row = score_case(case, item, run, batch=ARGS.batch)
        row["wall_clock_ms"] = round((time.perf_counter() - wall_start) * 1000, 2)
        rows.append(row)
        output.write_text(
            json.dumps({
                "schema_version": "m4-results-v1",
                "batch": ARGS.batch,
                "mode": ARGS.mode,
                "started_at": started_at,
                "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "config": {
                    "portal_url": os.environ["PORTAL_BASE_URL"],
                    "rag_url": os.environ["RAG_BASE_URL"],
                    "db_path": os.environ["M2_DB_PATH"],
                    "replay_enabled": not ARGS.no_replay,
                },
                "summary": summarize(rows),
                "category_summary": summarize_by_category(rows),
                "rows": rows,
            }, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(
            f"  passed={row['passed']} root={row['actual_root_cause']} "
            f"action={row['actual_action']} evidence={row['evidence_coverage']:.0%} "
            f"tools={row['tool_calls']} ms={row['duration_ms']} tokens={row['total_tokens']}"
        )

    print(json.dumps(summarize(rows), ensure_ascii=False, indent=2))
    print(f"saved: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
