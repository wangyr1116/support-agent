"""M5 Workflow+Agent 混合路由、证据复用和写安全闸门测试。"""

from __future__ import annotations

import unittest

from m5_hybrid import (
    apply_escalation_safety,
    collect_evidence_snapshot,
    decide_escalation,
    run_hybrid_diagnosis,
)


def workflow_result(
    *,
    root_cause: str = "insufficient_evidence",
    action: str = "request_more_info",
    sufficient: bool = False,
    needs_user_info: bool = True,
    summary: str = "证据不足",
    trace: list[dict] | None = None,
    replay_recommended: bool = False,
    replay_case: str | None = None,
) -> dict:
    return {
        "diagnosis": {
            "root_cause": root_cause,
            "summary": summary,
            "evidence_sufficient": sufficient,
            "needs_user_info": needs_user_info,
            "recommended_action": action,
            "replay_recommended": replay_recommended,
            "replay_case": replay_case,
        },
        "tool_trace": trace or [],
        "request_id": "req-1",
        "identifiers": {"order_no": "ORDER-A"},
        "citations": [],
    }


class HybridRoutingTest(unittest.TestCase):
    def test_deterministic_safe_replay_does_not_invoke_agent(self):
        result = workflow_result(
            root_cause="amount_exceeded",
            action="execute_replay",
            sufficient=True,
            needs_user_info=False,
            summary="金额超限，可使用受控修正 case",
            replay_recommended=True,
            replay_case="amount_exceeded_corrected",
        )
        snapshot = collect_evidence_snapshot(result)
        self.assertEqual(decide_escalation(result, snapshot), [])

    def test_cross_order_identity_conflict_triggers_readonly_agent(self):
        result = workflow_result(
            summary="订单号与退款记录归属不一致，禁止关联为同一笔退款。",
            trace=[
                {"tool": "get_ticket", "ok": True, "result": {"ok": True, "data": {"order_no": "ORDER-A"}}},
                {"tool": "query_refund_by_id", "ok": True, "result": {"ok": True, "data": {
                    "refund_id": "R-OTHER", "order_no": "ORDER-B", "status": "succeeded",
                }}},
            ],
        )
        snapshot = collect_evidence_snapshot(result)
        reasons = decide_escalation(result, snapshot)
        self.assertIn("identifier_or_order_conflict", reasons)
        self.assertEqual(snapshot["observed_identifiers"]["order_numbers"], ["ORDER-A", "ORDER-B"])
        self.assertIn("query_refund_by_id", snapshot["already_called_tools"])

    def test_missing_identifiers_without_alternate_path_does_not_burn_agent_tokens(self):
        result = workflow_result(
            summary="缺少请求编号、退款号或幂等键。",
            trace=[{"tool": "get_ticket", "ok": True, "result": {"ok": True, "data": {"ticket_id": "T1"}}}],
        )
        snapshot = collect_evidence_snapshot(result)
        self.assertEqual(decide_escalation(result, snapshot), [])


class HybridExecutionTest(unittest.IsolatedAsyncioTestCase):
    async def test_agent_reuses_workflow_evidence_and_trace_is_stage_marked(self):
        wf = workflow_result(
            summary="订单号与退款记录归属不一致。",
            trace=[
                {"tool": "get_ticket", "ok": True, "arguments": {"ticket_id": "T1"},
                 "result": {"ok": True, "data": {"ticket_id": "T1", "order_no": "ORDER-A"}}}
            ],
        )
        seen = {}

        async def workflow_runner(ticket_id):
            self.assertEqual(ticket_id, "T1")
            return wf

        async def investigator(ticket_id, evidence):
            seen["ticket_id"] = ticket_id
            seen["evidence"] = evidence
            return {
                "status": "completed",
                "model": "fake-agent",
                "usage": {"total_tokens": 123},
                "diagnosis": {
                    "root_cause": "insufficient_evidence",
                    "summary": "Agent 复核后仍需补充原请求。",
                    "evidence_sufficient": False,
                    "needs_user_info": True,
                    "recommended_action": "manual_handoff",
                },
                "trace": [
                    {"type": "tool_call", "tool": "query_order", "ok": True,
                     "result": {"ok": True, "data": {"order_no": "ORDER-A"}}}
                ],
            }

        result = await run_hybrid_diagnosis(
            "T1", workflow_runner=workflow_runner, investigator=investigator
        )

        self.assertEqual(result["hybrid"]["route"], "agent")
        self.assertTrue(result["hybrid"]["agent_triggered"])
        self.assertEqual(seen["ticket_id"], "T1")
        self.assertIn("ORDER-A", str(seen["evidence"]))
        stages = [(item.get("stage"), item.get("type") or item.get("tool")) for item in result["tool_trace"]]
        tool_stages = [(item.get("stage"), item.get("tool")) for item in result["tool_trace"] if item.get("tool")]
        self.assertIn(("workflow", "get_ticket"), tool_stages)
        self.assertIn(("agent", "query_order"), tool_stages)
        self.assertIn(("hybrid", "hybrid_route"), stages)

    async def test_agent_unsafe_replay_is_blocked_by_hybrid_guard(self):
        wf = workflow_result(summary="标识冲突，不能安全重放。")
        agent_result = {
            "diagnosis": {
                "root_cause": "unknown_result",
                "summary": "模型错误建议直接复测。",
                "evidence_sufficient": True,
                "needs_user_info": False,
                "recommended_action": "execute_replay",
                "replay_recommended": True,
                "replay_case": "unknown_result_replay",
            }
        }
        diagnosis, event = apply_escalation_safety(
            agent_result, wf, ["identifier_or_order_conflict"]
        )
        self.assertEqual(diagnosis["recommended_action"], "manual_handoff")
        self.assertFalse(diagnosis["replay_recommended"])
        self.assertIsNone(diagnosis["replay_case"])
        self.assertIsNotNone(event)
        self.assertEqual(event["type"], "hybrid_write_guard")

    async def test_agent_failure_falls_back_to_workflow_diagnosis(self):
        wf = workflow_result(
            summary="订单号与退款记录归属不一致，Workflow 保守转人工。",
            trace=[
                {"tool": "query_refund_by_id", "ok": True, "result": {"ok": True, "data": {
                    "refund_id": "R-OTHER", "order_no": "ORDER-B", "status": "succeeded",
                }}}
            ],
        )

        async def workflow_runner(ticket_id):
            return wf

        async def broken_investigator(ticket_id, evidence):
            raise RuntimeError("mcp unavailable")

        result = await run_hybrid_diagnosis(
            "T1", workflow_runner=workflow_runner, investigator=broken_investigator
        )
        self.assertEqual(result["hybrid"]["route"], "workflow_fallback")
        self.assertEqual(result["diagnosis"]["recommended_action"], "request_more_info")
        self.assertTrue(any(item.get("type") == "hybrid_agent_failed" for item in result["tool_trace"]))


if __name__ == "__main__":
    unittest.main()
