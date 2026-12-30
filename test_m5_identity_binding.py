"""Offline regressions for original refund identity bindings."""
import unittest
from unittest.mock import patch

from m3_workflow_baseline import run_fixed_workflow
from m5_hybrid import run_hybrid_diagnosis
from test_m5_conflict_regression import agent_result, decision, A, CASE

KEY = "KEY-ORIGINAL"
R = "R-1"
REQ = "REQ-A"


def record(rid=R, key=KEY):
    return {"order_no": A, "refund_id": rid, "idempotency_key": key, "status": "succeeded"}


def lookup(name, args, data):
    return {"tool": name, "arguments": args, "ok": True, "result": {"ok": True, "data": data}}


class IdentityBindingRegression(unittest.IsolatedAsyncioTestCase):
    async def run_workflow(self, trace, *, ticket=None, failure=None, initial=None, history=None):
        ticket = ticket or {"order_no": A, "refund_id": R, "idempotency_key": KEY, "request_id": REQ}
        def fake(name, arguments):
            if name == "get_ticket":
                data = ticket
            elif name == "get_ticket_failure" and failure is not None:
                data = failure
            elif name == "query_order_refunds" and history is not None:
                data = history
            elif name in {"query_refund_by_id", "query_refund_by_idempotency_key"} and initial is not None:
                data = initial
            elif name == "search_refund_knowledge":
                data = {"results": []}
            else:
                return {"ok": False, "error": {"error_code": "TIMEOUT"}}
            return {"ok": True, "data": data}
        with patch("m3_workflow_baseline.m3_tools.call_tool", side_effect=fake):
            return await run_hybrid_diagnosis(
                "T1", workflow_runner=run_fixed_workflow,
                investigator=lambda *_: agent_result(decision("execute_replay", "amount_exceeded", CASE), trace),
            )

    async def test_conflicting_bound_direct_queries_block_replay(self):
        result = await self.run_workflow([
            lookup("query_refund_by_id", {"refund_id": R}, record(key="KEY-OTHER")),
            lookup("query_refund_by_idempotency_key", {"idempotency_key": KEY}, record(rid="R-2")),
        ])
        self.assertIn("identifier_or_order_conflict", result["hybrid"]["reasons"])
        self.assertEqual(result["diagnosis"]["recommended_action"], "manual_handoff")
        self.assertFalse(result["diagnosis"]["replay_recommended"])

    async def test_matching_original_queries_and_other_same_order_history_not_conflict(self):
        result = await self.run_workflow([
            lookup("query_refund_by_id", {"refund_id": R}, record()),
            lookup("query_refund_by_idempotency_key", {"idempotency_key": KEY}, record()),
            lookup("query_order_refunds", {"order_no": A}, [record(), record("R-2", "KEY-OTHER")]),
        ])
        self.assertNotIn("identifier_or_order_conflict", result["hybrid"]["reasons"])
        self.assertFalse(result["hybrid"]["guard_triggered"])

    async def test_unrelated_direct_lookup_not_treated_as_original(self):
        result = await self.run_workflow([
            lookup("query_refund_by_id", {"refund_id": "R-2"}, record("R-2", "KEY-OTHER"))
        ])
        self.assertNotIn("identifier_or_order_conflict", result["hybrid"]["reasons"])
        # R-2 does not contradict R-1, but cannot resolve the failed R-1 lookup.
        self.assertTrue(result["hybrid"]["guard_triggered"])
        self.assertFalse(result["diagnosis"]["evidence_sufficient"])
        self.assertFalse(result["diagnosis"]["replay_recommended"])

    async def test_bound_initial_direct_result_mismatch_blocks_fast_path(self):
        result = await self.run_workflow([], initial=record(key="KEY-OTHER"))
        self.assertIn("identifier_or_order_conflict", result["hybrid"]["reasons"])
        self.assertFalse(result["diagnosis"]["replay_recommended"])

    async def test_bound_idempotency_conflict_preserves_query_exception(self):
        failure = {"request_id": REQ, "error_code": "IDEMPOTENCY_KEY_CONFLICT",
                   "business_context": {"order_no": A, "refund_id": R, "idempotency_key": KEY}}
        result = await self.run_workflow([], failure=failure, initial=record("R-2", KEY))
        self.assertEqual(result["hybrid"]["route"], "workflow")
        self.assertEqual(result["diagnosis"]["replay_case"], "idempotency_conflict_query")

    async def test_original_request_context_supplies_missing_ticket_binding(self):
        failure = {"request_id": REQ, "error_code": "REFUND_AMOUNT_EXCEEDED",
                   "business_context": {"order_no": A, "refund_id": R, "idempotency_key": KEY}}
        result = await self.run_workflow(
            [], ticket={"order_no": A, "request_id": REQ}, failure=failure,
            initial=record(key="KEY-OTHER"),
        )
        self.assertIn("identifier_or_order_conflict", result["hybrid"]["reasons"])
        self.assertFalse(result["diagnosis"]["replay_recommended"])


if __name__ == "__main__":
    unittest.main()

