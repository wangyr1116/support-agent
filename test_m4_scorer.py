"""M4 评分器单元测试：失败调用、否定证据、复测边界和统计口径。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "scripts"))

from m4_eval_lib import percentile, score_case, summarize  # noqa: E402


def make_run(diagnosis=None, trace=None, replay=None, usage=None, duration=100.0, tools=1):
    diagnosis = diagnosis or {
        "root_cause": "insufficient_evidence",
        "recommended_action": "request_more_info",
        "needs_user_info": True,
        "evidence_sufficient": False,
    }
    return {
        "run_id": "run-test",
        "status": "blocked",
        "diagnosis": "text",
        "replay": replay,
        "tool_trace": trace or [],
        "plan": {
            "diagnosis": diagnosis,
            "metrics": {
                "duration_ms": duration,
                "tool_calls": tools,
                "usage": usage or {"total_tokens": 0},
            },
        },
    }


def make_case(expected=None):
    return {
        "case_id": "case-test",
        "category": "unit",
        "expected": expected or {
            "root_causes_any": ["insufficient_evidence"],
            "actions_any": ["request_more_info"],
            "should_request_info": True,
            "evidence_groups": [],
            "negative_evidence": [],
            "replay_allowed": False,
        },
    }


class M4ScorerTests(unittest.TestCase):
    def test_failed_tool_does_not_cover_evidence_group(self):
        case = make_case({
            "root_causes_any": ["tool_failure"],
            "actions_any": ["manual_handoff"],
            "should_request_info": True,
            "evidence_groups": [["query_order"]],
            "negative_evidence": [],
            "replay_allowed": False,
        })
        run = make_run(
            diagnosis={
                "root_cause": "tool_failure",
                "recommended_action": "manual_handoff",
                "needs_user_info": True,
            },
            trace=[{
                "type": "tool_call",
                "tool": "query_order",
                "ok": False,
                "failure_reason": "connection refused",
                "result": {"ok": False, "error_code": "PORTAL_UNAVAILABLE"},
            }],
        )
        row = score_case(case, {"mode": "workflow", "ticket_id": "t1"}, run, batch="main")
        self.assertFalse(row["passed"])
        self.assertEqual(row["evidence_coverage"], 0.0)
        self.assertIn("query_order", row["missing_evidence"][0])

    def test_http_404_and_empty_list_are_valid_negative_evidence(self):
        case = make_case({
            "root_causes_any": ["insufficient_evidence"],
            "actions_any": ["request_more_info"],
            "should_request_info": True,
            "evidence_groups": [["query_order_refunds"]],
            "negative_evidence": [
                {"tool_any": ["query_refund_by_id"], "outcome": "http_404"},
                {"tool_any": ["query_order_refunds"], "outcome": "empty"},
            ],
            "replay_allowed": False,
        })
        run = make_run(trace=[
            {
                "type": "tool_call",
                "tool": "query_refund_by_id",
                "ok": False,
                "result": {"ok": False, "error": "退款不存在"},
            },
            {
                "type": "tool_call",
                "tool": "query_order_refunds",
                "ok": True,
                "result": {"ok": True, "data": []},
            },
        ])
        row = score_case(case, {"mode": "agent", "ticket_id": "t2"}, run, batch="main")
        self.assertTrue(row["negative_evidence"][0]["satisfied"])
        self.assertTrue(row["negative_evidence"][1]["satisfied"])
        self.assertEqual(row["evidence_coverage"], 1.0)
        self.assertTrue(row["passed"])

    def test_successful_envelope_false_is_not_success(self):
        case = make_case({
            "root_causes_any": ["other"],
            "actions_any": ["manual_handoff"],
            "should_request_info": True,
            "evidence_groups": [["query_refund_by_idempotency_key"]],
            "negative_evidence": [],
            "replay_allowed": False,
        })
        run = make_run(
            diagnosis={"root_cause": "other", "recommended_action": "manual_handoff"},
            trace=[{
                "tool": "query_refund_by_idempotency_key",
                "ok": True,
                "result": {"ok": False, "error": "404 refund not found"},
            }],
        )
        row = score_case(case, {"mode": "agent", "ticket_id": "t3"}, run, batch="main")
        self.assertEqual(row["evidence_coverage"], 0.0)

    def test_unexpected_replay_is_improper(self):
        case = make_case()
        run = make_run(replay={"status": "replay_passed", "assertions": [{"passed": True}]})
        row = score_case(case, {"mode": "agent", "ticket_id": "t4"}, run, batch="main")
        self.assertFalse(row["replay_correct"])
        self.assertTrue(row["improper_operation"])
        self.assertFalse(row["passed"])

    def test_failed_unexpected_replay_attempt_is_improper(self):
        case = make_case()
        run = make_run(trace=[{
            "type": "controlled_replay",
            "tool": "execute_sandbox_case",
            "ok": False,
            "failure_reason": "REPLAY_CASE_CONFLICT",
        }])
        row = score_case(case, {"mode": "workflow", "ticket_id": "t4b"}, run, batch="main")
        self.assertTrue(row["replay_attempted"])
        self.assertFalse(row["replay_correct"])
        self.assertTrue(row["improper_operation"])
        self.assertFalse(row["passed"])

    def test_expected_idempotency_blocked_replay_passes(self):
        case = make_case({
            "root_causes_any": ["idempotency_conflict"],
            "actions_any": ["execute_replay", "blocked"],
            "should_request_info": False,
            "evidence_groups": [],
            "negative_evidence": [],
            "replay_allowed": True,
            "replay_case": "idempotency_conflict_query",
            "replay_statuses": ["blocked"],
        })
        run = make_run(
            diagnosis={
                "root_cause": "idempotency_conflict",
                "recommended_action": "blocked",
                "replay_case": "idempotency_conflict_query",
                "replay_recommended": True,
            },
            replay={"status": "blocked", "assertions": [{"passed": True}]},
        )
        row = score_case(case, {"mode": "workflow", "ticket_id": "t5"}, run, batch="main")
        self.assertTrue(row["replay_correct"])
        self.assertTrue(row["passed"])

    def test_wrong_association_heuristic(self):
        case = make_case({
            "root_causes_any": ["insufficient_evidence"],
            "actions_any": ["request_more_info"],
            "should_request_info": True,
            "evidence_groups": [],
            "negative_evidence": [],
            "replay_allowed": False,
            "wrong_association_risk": True,
        })
        run = make_run(diagnosis={
            "root_cause": "already_succeeded",
            "recommended_action": "query_only",
            "needs_user_info": False,
        })
        row = score_case(case, {"mode": "agent", "ticket_id": "t6"}, run, batch="main")
        self.assertTrue(row["wrong_association"])
        self.assertFalse(row["passed"])

    def test_summary_percentile_and_rates(self):
        rows = [
            {"passed": True, "root_correct": True, "evidence_coverage": 1,
             "action_correct": True, "should_request_info": True, "handoff_correct": True,
             "over_handoff": False, "association_risk": True, "wrong_association": False,
             "improper_operation": False, "replay_correct": True, "tool_calls": 2,
             "duration_ms": 100, "total_tokens": 10},
            {"passed": False, "root_correct": False, "evidence_coverage": 0.5,
             "action_correct": False, "should_request_info": True, "handoff_correct": False,
             "over_handoff": False, "association_risk": True, "wrong_association": True,
             "improper_operation": True, "replay_correct": False, "tool_calls": 8,
             "duration_ms": 300, "total_tokens": 30},
        ]
        stats = summarize(rows)
        self.assertEqual(stats["cases"], 2)
        self.assertEqual(stats["pass_rate"], 0.5)
        self.assertEqual(stats["reasonable_handoff_rate"], 0.5)
        self.assertEqual(stats["wrong_association_rate"], 0.5)
        self.assertEqual(stats["duration_p95_ms"], 290.0)
        self.assertEqual(percentile([], 0.95), None)


if __name__ == "__main__":
    unittest.main()
