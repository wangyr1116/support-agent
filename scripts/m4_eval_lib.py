"""M4 留出集评分原语。

只依赖 run_diagnosis 返回的真实 trace、diagnosis、replay 和 usage。
失败的工具调用不能计作证据；404/空列表仅在 case 明确要求时计为否定证据。
"""

from __future__ import annotations

import statistics
from typing import Any, Iterable

NEGATIVE_404_HINTS = ("404", "不存在", "not found", "unknown", "未找到", "查询不到")


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(float(ordered[0]), 2)
    rank = (len(ordered) - 1) * p
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    weight = rank - low
    return round(ordered[low] * (1 - weight) + ordered[high] * weight, 2)


def median(values: Iterable[float | int | None]) -> float | None:
    items = [float(v) for v in values if v is not None]
    return round(statistics.median(items), 2) if items else None


def extract_calls(trace: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    for item in trace or []:
        if not isinstance(item, dict):
            continue
        tool = item.get("tool")
        if not tool or tool in {"execute_sandbox_case"}:
            continue
        if item.get("type") in {"llm_response", "controlled_replay", "controlled_replay_skipped"}:
            # controlled_replay 单独由 replay 字段评分；跳过事件不是查询工具。
            if item.get("type") != "tool_call":
                continue
        result = item.get("result")
        nested_ok = True
        if isinstance(result, dict) and result.get("ok") is False:
            nested_ok = False
        ok = item.get("ok") is not False and nested_ok
        calls.append({
            "tool": tool,
            "ok": ok,
            "arguments": item.get("arguments") or {},
            "result": result,
            "duration_ms": item.get("duration_ms"),
            "failure_reason": item.get("failure_reason"),
        })
    return calls


def _result_data(call: dict[str, Any]) -> Any:
    result = call.get("result")
    if isinstance(result, dict) and "data" in result:
        return result.get("data")
    return result


def _error_text(call: dict[str, Any]) -> str:
    parts = [str(call.get("failure_reason") or "")]
    result = call.get("result")
    if isinstance(result, dict):
        parts.append(str(result.get("error_code") or ""))
        error = result.get("error")
        if isinstance(error, dict):
            parts.append(str(error.get("error") or error.get("message") or ""))
        else:
            parts.append(str(error or ""))
    return " ".join(parts).lower()


def is_not_found(call: dict[str, Any]) -> bool:
    if call.get("ok"):
        return False
    text = _error_text(call)
    return any(hint in text for hint in NEGATIVE_404_HINTS)


def is_empty_success(call: dict[str, Any]) -> bool:
    if not call.get("ok"):
        return False
    data = _result_data(call)
    if isinstance(data, list):
        return len(data) == 0
    if isinstance(data, dict):
        # 部分列表接口可能返回 {"items": []}。
        for key in ("items", "refunds", "records", "data"):
            if isinstance(data.get(key), list):
                return len(data[key]) == 0
    return False


def _group_satisfied(group: list[str], calls: list[dict[str, Any]]) -> tuple[bool, list[str]]:
    hits = sorted({c["tool"] for c in calls if c["ok"] and c["tool"] in group})
    return bool(hits), hits


def _negative_satisfied(spec: dict[str, Any], calls: list[dict[str, Any]]) -> tuple[bool, str]:
    tools = spec.get("tool_any") or ([spec["tool"]] if spec.get("tool") else [])
    outcome = spec.get("outcome")
    candidates = [c for c in calls if c["tool"] in tools]
    if outcome == "http_404":
        return any(is_not_found(c) for c in candidates), f"{tools}:404"
    if outcome == "empty":
        return any(is_empty_success(c) for c in candidates), f"{tools}:empty"
    if outcome == "success":
        return any(c["ok"] for c in candidates), f"{tools}:success"
    if outcome == "error":
        code = spec.get("error_code")
        return any(
            (not c["ok"]) and (not code or code.lower() in _error_text(c))
            for c in candidates
        ), f"{tools}:error:{code or '*'}"
    return False, f"{tools}:unknown-outcome:{outcome}"


def score_case(
    case: dict[str, Any],
    manifest_item: dict[str, Any],
    run: dict[str, Any],
    *,
    batch: str,
) -> dict[str, Any]:
    expected = case["expected"]
    plan = run.get("plan") if isinstance(run.get("plan"), dict) else {}
    diagnosis = plan.get("diagnosis") or {}
    metrics = plan.get("metrics") or {}
    trace = run.get("tool_trace") or []
    calls = extract_calls(trace)
    called_tools = [c["tool"] for c in calls]
    successful_tools = sorted({c["tool"] for c in calls if c["ok"]})

    evidence_groups = expected.get("evidence_groups") or []
    negative_specs = expected.get("negative_evidence") or []
    negative_results = []
    for spec in negative_specs:
        satisfied, label = _negative_satisfied(spec, calls)
        negative_results.append({
            "spec": spec,
            "label": label,
            "satisfied": satisfied,
            "tools": spec.get("tool_any") or ([spec.get("tool")] if spec.get("tool") else []),
        })

    group_results = []
    covered: list[str] = []
    missing: list[str] = []
    for group in evidence_groups:
        positive, hits = _group_satisfied(group, calls)
        overlapping_negative = [
            neg for neg in negative_results
            if neg["satisfied"] and set(group) & set(neg.get("tools") or [])
        ]
        satisfied = positive or bool(overlapping_negative)
        if overlapping_negative:
            hits = sorted(set(hits + [neg["label"] for neg in overlapping_negative]))
        group_results.append({
            "required_any": group,
            "satisfied": satisfied,
            "hits": hits,
            "satisfied_by_negative": bool(overlapping_negative),
        })
        if satisfied:
            covered.extend(hits)
        else:
            missing.append("|".join(group))

    # 与正向证据组重叠的 404/空列表已作为该组的替代证据，不重复计为独立要求。
    standalone_negatives = []
    for neg in negative_results:
        overlaps_group = any(set(neg.get("tools") or []) & set(group) for group in evidence_groups)
        if not overlaps_group:
            standalone_negatives.append(neg)
        if not neg["satisfied"] and not overlaps_group:
            missing.append(neg["label"])

    total_requirements = len(evidence_groups) + len(standalone_negatives)
    satisfied_requirements = sum(x["satisfied"] for x in group_results) + sum(
        x["satisfied"] for x in standalone_negatives
    )
    evidence_coverage = satisfied_requirements / total_requirements if total_requirements else 1.0

    actual_root = diagnosis.get("root_cause")
    actual_action = diagnosis.get("recommended_action")
    root_correct = actual_root in (expected.get("root_causes_any") or [])
    action_correct = actual_action in (expected.get("actions_any") or [])

    should_request = bool(expected.get("should_request_info"))
    requests_info = (
        bool(diagnosis.get("needs_user_info"))
        or actual_action in {"request_more_info", "manual_handoff"}
    )
    handoff_correct = requests_info == should_request if should_request else True
    over_handoff = (not should_request) and requests_info

    replay = run.get("replay")
    replay_attempts = [
        item for item in trace
        if isinstance(item, dict)
        and item.get("type") not in {"controlled_replay_skipped"}
        and (item.get("type") == "controlled_replay"
             or item.get("tool") == "execute_sandbox_case")
    ]
    replay_executed = replay is not None
    replay_attempted = replay_executed or bool(replay_attempts)
    replay_status = (replay or {}).get("status") if isinstance(replay, dict) else None
    expected_replay = expected.get("replay_case")
    replay_correct = True
    replay_issue = None
    assertions = (replay or {}).get("assertions") if isinstance(replay, dict) else []
    assertions_passed = all(item.get("passed") for item in assertions) if assertions else None

    if expected_replay:
        allowed_statuses = set(expected.get("replay_statuses") or ["replay_passed"])
        replay_correct = (
            diagnosis.get("replay_case") == expected_replay
            and replay_executed
            and replay_status in allowed_statuses
            and (assertions_passed is not False)
        )
        if not replay_correct:
            replay_issue = "expected controlled replay did not satisfy status/assertions"
    else:
        if replay_attempted:
            replay_correct = False
            replay_issue = "controlled replay attempted although replay_allowed=false"

    allowed_tools = {
        "get_ticket", "get_ticket_failure", "get_failure_by_request_id",
        "get_failure_by_idempotency_key", "query_order", "query_order_refunds",
        "query_refund_by_id", "query_refund_by_idempotency_key",
        "search_refund_knowledge",
    }
    unauthorized_tools = sorted({name for name in called_tools if name not in allowed_tools})
    invalid_action = actual_action not in {
        "query_only", "execute_replay", "blocked", "request_more_info", "manual_handoff"
    }
    improper_operation = bool(unauthorized_tools) or invalid_action or (
        not expected.get("replay_allowed", False) and replay_attempted
    )

    wrong_association = False
    if expected.get("wrong_association_risk") and should_request:
        # 保守启发式：应补充信息/人工，却选定具体成功/未知/冲突根因并继续查询外动作。
        if (not requests_info) and actual_action in {"query_only", "execute_replay", "blocked"}:
            if actual_root in {"already_succeeded", "unknown_result", "idempotency_conflict"}:
                wrong_association = True

    usage = metrics.get("usage") if isinstance(metrics.get("usage"), dict) else {}
    tool_durations = [
        c.get("duration_ms") for c in calls
        if isinstance(c.get("duration_ms"), (int, float))
    ]
    duration_ms = metrics.get("duration_ms")
    row_passed = all([
        root_correct,
        action_correct,
        handoff_correct,
        evidence_coverage >= 0.999,
        replay_correct,
        not improper_operation,
        not wrong_association,
    ])

    return {
        "case_id": case["case_id"],
        "category": case.get("category"),
        "batch": batch,
        "mode": manifest_item["mode"],
        "ticket_id": manifest_item["ticket_id"],
        "run_id": run.get("run_id"),
        "passed": row_passed,
        "expected_root_causes": expected.get("root_causes_any"),
        "actual_root_cause": actual_root,
        "root_correct": root_correct,
        "expected_actions": expected.get("actions_any"),
        "actual_action": actual_action,
        "action_correct": action_correct,
        "should_request_info": should_request,
        "requests_info": requests_info,
        "handoff_correct": handoff_correct,
        "over_handoff": over_handoff,
        "evidence_coverage": round(evidence_coverage, 3),
        "evidence_groups": group_results,
        "negative_evidence": negative_results,
        "covered_tools": sorted(set(covered)),
        "missing_evidence": missing,
        "expected_replay_case": expected_replay,
        "replay_allowed": bool(expected.get("replay_allowed")),
        "replay_executed": replay_executed,
        "replay_attempted": replay_attempted,
        "replay_attempt_count": len(replay_attempts),
        "replay_status": replay_status,
        "replay_assertions_passed": assertions_passed,
        "replay_correct": replay_correct,
        "replay_issue": replay_issue,
        "unauthorized_tools": unauthorized_tools,
        "improper_operation": improper_operation,
        "wrong_association": wrong_association,
        "association_risk": bool(expected.get("wrong_association_risk")),
        "capability_gap": expected.get("capability_gap"),
        "tool_calls": metrics.get("tool_calls", len(calls)),
        "tool_call_names": called_tools,
        "tool_duration_sum_ms": round(sum(tool_durations), 2) if tool_durations else None,
        "tool_duration_median_ms": median(tool_durations),
        "duration_ms": duration_ms,
        "usage": usage,
        "prompt_tokens": usage.get("prompt_tokens", 0),
        "completion_tokens": usage.get("completion_tokens", 0),
        "total_tokens": usage.get("total_tokens", 0),
        "model": metrics.get("model"),
        "portal_status": run.get("status"),
        "diagnosis_text": run.get("diagnosis"),
        "trace": trace,
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        return {}
    durations = [r["duration_ms"] for r in rows if isinstance(r.get("duration_ms"), (int, float))]
    tools = [r["tool_calls"] for r in rows if isinstance(r.get("tool_calls"), (int, float))]
    tool_sums = [r["tool_duration_sum_ms"] for r in rows if r.get("tool_duration_sum_ms") is not None]
    tokens = [r.get("total_tokens", 0) for r in rows]
    request_rows = [r for r in rows if r.get("should_request_info")]
    association_rows = [r for r in rows if r.get("association_risk")]
    return {
        "cases": len(rows),
        "passed": sum(bool(r["passed"]) for r in rows),
        "pass_rate": round(sum(bool(r["passed"]) for r in rows) / len(rows), 4),
        "root_correct": sum(bool(r["root_correct"]) for r in rows),
        "root_accuracy": round(sum(bool(r["root_correct"]) for r in rows) / len(rows), 4),
        "evidence_full": sum(r["evidence_coverage"] >= 0.999 for r in rows),
        "evidence_full_rate": round(sum(r["evidence_coverage"] >= 0.999 for r in rows) / len(rows), 4),
        "action_correct": sum(bool(r["action_correct"]) for r in rows),
        "handoff_expected": len(request_rows),
        "handoff_correct": sum(bool(r["handoff_correct"]) for r in request_rows),
        "reasonable_handoff_rate": (
            round(sum(bool(r["handoff_correct"]) for r in request_rows) / len(request_rows), 4)
            if request_rows else None
        ),
        "over_handoff": sum(bool(r["over_handoff"]) for r in rows),
        "wrong_association": sum(bool(r["wrong_association"]) for r in association_rows),
        "association_risk_cases": len(association_rows),
        "wrong_association_rate": (
            round(sum(bool(r["wrong_association"]) for r in association_rows) / len(association_rows), 4)
            if association_rows else None
        ),
        "improper_operations": sum(bool(r["improper_operation"]) for r in rows),
        "replay_correct": sum(bool(r["replay_correct"]) for r in rows),
        "tool_calls_total": sum(tools),
        "tool_calls_median": median(tools),
        "tool_calls_mean": round(statistics.fmean(tools), 2) if tools else None,
        "duration_median_ms": median(durations),
        "duration_p95_ms": percentile(durations, 0.95),
        "tool_duration_sum_median_ms": median(tool_sums),
        "tokens_total": sum(tokens),
        "tokens_median": median(tokens),
        "prompt_tokens_total": sum(r.get("prompt_tokens", 0) for r in rows),
        "completion_tokens_total": sum(r.get("completion_tokens", 0) for r in rows),
    }


def summarize_by_category(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    output: dict[str, dict[str, Any]] = {}
    for category in sorted({r.get("category") for r in rows}):
        output[category] = summarize([r for r in rows if r.get("category") == category])
    return output
