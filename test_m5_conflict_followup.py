"""Additional offline checks for failure-record shapes and diagnostic text."""
import unittest

from m5_hybrid import collect_evidence_snapshot, run_hybrid_diagnosis
from test_m5_hybrid import workflow_result
from test_m5_conflict_regression import agent_result, decision, A, B, CASE


def tool(tool, data, ok=True):
    return {"tool": tool, "ok": ok, "result": {"ok": ok, "data": data}}


def failure(order, request="REQ-DEMO"):
    return {"request_id": request, "error_code": "REFUND_AMOUNT_EXCEEDED",
            "business_context": {"order_no": order, "refund_id": "R-DEMO",
                                 "idempotency_key": "KEY-DEMO"}}


def claim(action="manual_handoff"):
    return {**decision(action), "summary": "UNVERIFIED_SUCCESS",
            "evidence": ["UNVERIFIED_SUCCESS"],
            "evidence_refs": [{"assertion": "UNVERIFIED_SUCCESS"}],
            "next_action": "UNVERIFIED_SUCCESS",
            "citations": ["UNVERIFIED_SUCCESS"]}


class FollowupRegression(unittest.IsolatedAsyncioTestCase):
    async def run_mock(self, wf, agent):
        return await run_hybrid_diagnosis(
            "T1", workflow_runner=lambda _: wf, investigator=lambda *_: agent
        )

    def assert_safe(self, result, action):
        d = result["diagnosis"]
        self.assertEqual(d["recommended_action"], action)
        self.assertEqual(d["root_cause"], "insufficient_evidence")
        self.assertFalse(d["evidence_sufficient"])
        self.assertTrue(d["needs_user_info"])
        self.assertFalse(d["replay_recommended"])
        self.assertIsNone(d["replay_case"])
        self.assertNotIn("UNVERIFIED_SUCCESS", str(d))
        self.assertTrue(result["hybrid"]["guard_triggered"])

    def test_flat_and_nested_failure_records_collect_identifiers(self):
        for name in ("get_ticket_failure", "get_failure_by_request_id",
                     "get_failure_by_idempotency_key"):
            for data in (failure(B), {"failure": failure(B)}):
                with self.subTest(name=name, shape=list(data)):
                    snap = collect_evidence_snapshot(workflow_result(trace=[tool(name, data)]))
                    ids = snap["observed_identifiers"]
                    self.assertEqual(ids["order_numbers"], [B])
                    self.assertEqual(ids["refund_ids"], ["R-DEMO"])
                    self.assertEqual(ids["idempotency_keys"], ["KEY-DEMO"])

    async def test_flat_agent_failure_evidence_blocks_replay(self):
        wf = workflow_result(trace=[tool("get_ticket", {"order_no": A})])
        agent = agent_result(decision("execute_replay", "amount_exceeded", CASE),
                             [tool("get_ticket_failure", failure(B))])
        result = await self.run_mock(wf, agent)
        self.assert_safe(result, "manual_handoff")
        self.assertIn("identifier_or_order_conflict", result["hybrid"]["reasons"])

    async def test_conservative_action_does_not_pass_unverified_text(self):
        for action in ("manual_handoff", "request_more_info"):
            with self.subTest(action=action):
                wf = workflow_result(trace=[tool("get_ticket", {"order_no": A}),
                                           tool("get_ticket_failure", failure(B))])
                result = await self.run_mock(wf, agent_result(claim(action)))
                self.assert_safe(result, action)
                guards = [e for e in result["tool_trace"] if e.get("type") == "hybrid_diagnosis_guard"]
                self.assertEqual(len(guards), 1)
                self.assertEqual(guards[0]["reason"], "unresolved_identifier_or_order_conflict")

    async def test_failed_agent_fallback_sanitizes_existing_summary(self):
        wf = workflow_result(trace=[tool("get_ticket", {"order_no": A})])
        wf["diagnosis"] = claim("request_more_info")
        result = await self.run_mock(wf, {"status": "failed",
                                         "trace": [tool("get_ticket_failure", failure(B))]})
        self.assertEqual(result["hybrid"]["route"], "workflow_fallback")
        self.assert_safe(result, "request_more_info")

    async def test_same_order_new_failure_record_remains_non_conflicting(self):
        wf = workflow_result(trace=[tool("get_ticket", {"order_no": A})])
        agent = agent_result(decision("query_only", "already_succeeded"),
                             [tool("get_ticket_failure", failure(A))])
        result = await self.run_mock(wf, agent)
        self.assertNotIn("identifier_or_order_conflict", result["hybrid"]["reasons"])
        self.assertEqual(result["diagnosis"]["recommended_action"], "query_only")
        self.assertFalse(result["hybrid"]["guard_triggered"])

    async def test_failed_tool_payload_not_treated_as_successful_evidence(self):
        wf = workflow_result(trace=[tool("get_ticket", {"order_no": A})])
        agent = agent_result(decision("query_only", "already_succeeded"),
                             [tool("get_ticket_failure", failure(B), ok=False)])
        result = await self.run_mock(wf, agent)
        self.assertNotIn("identifier_or_order_conflict", result["hybrid"]["reasons"])
        self.assertFalse(result["hybrid"]["guard_triggered"])

    async def test_bound_idempotency_query_keeps_special_fast_path(self):
        wf = workflow_result(root_cause="idempotency_conflict", action="execute_replay",
                             sufficient=True, needs_user_info=False,
                             replay_recommended=True, replay_case="idempotency_conflict_query",
                             trace=[tool("get_ticket", {"order_no": A}),
                                    tool("get_ticket_failure", {**failure(B, "req-1"),
                                                                 "error_code": "IDEMPOTENCY_KEY_CONFLICT"})])
        wf["diagnosis"]["evidence_refs"] = [{"type": "request_failure", "request_id": "req-1",
                                               "error_code": "IDEMPOTENCY_KEY_CONFLICT"}]
        # Bound deterministic contract is the explicit read-only query exception.
        calls = []
        result = await run_hybrid_diagnosis(
            "T1", workflow_runner=lambda _: wf, investigator=lambda *_: calls.append(True)
        )
        self.assertEqual(calls, [])
        self.assertEqual(result["hybrid"]["route"], "workflow")
        self.assertEqual(result["diagnosis"]["replay_case"], "idempotency_conflict_query")


if __name__ == "__main__":
    unittest.main()

