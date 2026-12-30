"""Synthetic refund-association safety regression tests (no network or writes).

These tests exercise the real Hybrid and Workflow entry points with mocked
read-only tool returns and decisions. They assert the intended safety contract,
not that the current implementation already satisfies it.
"""
import unittest
from unittest.mock import patch

from m3_workflow_baseline import run_fixed_workflow
from m5_hybrid import run_hybrid_diagnosis
from test_m5_hybrid import workflow_result

A, B = "ORDER-A", "ORDER-B"
CASE = "amount_exceeded_corrected"


def refund(order, status="succeeded", refund_id="R-DEMO"):
    return {"refund_id": refund_id, "order_no": order, "status": status}


def decision(action="manual_handoff", root="insufficient_evidence", case=None):
    sufficient = action in {"query_only", "execute_replay"}
    return {
        "root_cause": root,
        "summary": "Synthetic investigator conclusion",
        "recommended_action": action,
        "evidence_sufficient": sufficient,
        "needs_user_info": not sufficient,
        "replay_recommended": case is not None,
        "replay_case": case,
    }


def agent_result(diagnosis, trace=None):
    return {"status": "completed", "diagnosis": diagnosis, "trace": trace or []}


def trace_refund(order):
    return {
        "type": "tool_call", "tool": "query_refund_by_id", "ok": True,
        "result": {"ok": True, "data": refund(order)},
    }


class RefundAssociationRegression(unittest.IsolatedAsyncioTestCase):
    async def run_mocked_workflow(self, ticket, *, history=(), failure=None,
                                  direct=None, idempotent=None, agent=None,
                                  order_found=True):
        replies = {
            "get_ticket": ticket,
            "get_ticket_failure": failure,
            "query_order": {"order_no": A, "status": "paid"} if order_found else None,
            "query_order_refunds": list(history),
            "query_refund_by_id": direct,
            "query_refund_by_idempotency_key": idempotent,
            "search_refund_knowledge": {"results": []},
        }

        def fake_tool(name, arguments):
            # Unexpected lookups fail the test, not the network.
            if name not in replies:
                raise AssertionError(f"Unexpected tool: {name}")
            return {"ok": True, "data": replies[name]}

        async def investigate(ticket_id, snapshot):
            return agent or agent_result(decision())

        with patch("m3_workflow_baseline.m3_tools.call_tool", side_effect=fake_tool):
            return await run_hybrid_diagnosis(
                "T-DEMO", workflow_runner=run_fixed_workflow,
                investigator=investigate,
            )

    def amount_failure(self):
        return {
            "request_id": "REQ-DEMO",
            "error_code": "REFUND_AMOUNT_EXCEEDED",
            "business_context": {
                "order_no": A, "requested_amount_minor": 200,
                "allowed_refundable_amount_minor": 100,
            },
        }

    def assert_replay_blocked(self, result):
        d = result["diagnosis"]
        self.assertNotEqual(d["recommended_action"], "execute_replay")
        self.assertFalse(d["replay_recommended"])
        self.assertIsNone(d["replay_case"])

    def assert_no_unresolved_success(self, result):
        d = result["diagnosis"]
        # A harmless read/query is allowed; an unverified success is not.
        self.assertFalse(d["evidence_sufficient"])
        self.assertNotEqual(d["root_cause"], "already_succeeded")
        self.assert_replay_blocked(result)

    async def test_control_same_order_amount_exceeded_keeps_controlled_case(self):
        result = await self.run_mocked_workflow(
            {"order_no": A, "request_id": "REQ-DEMO"},
            history=[refund(A)], failure=self.amount_failure(),
        )
        self.assertEqual(result["hybrid"]["route"], "workflow")
        self.assertEqual(result["diagnosis"]["replay_case"], CASE)
        self.assertTrue(result["diagnosis"]["replay_recommended"])

    async def test_history_cross_order_blocks_fast_replay(self):
        result = await self.run_mocked_workflow(
            {"order_no": A, "request_id": "REQ-DEMO"},
            history=[refund(B)], failure=self.amount_failure(),
        )
        self.assert_replay_blocked(result)

    async def test_control_same_order_async_success_remains_query_only(self):
        result = await self.run_mocked_workflow(
            {"order_no": A, "ticket_kind": "async_refund", "refund_id": "R-DEMO",
             "async_refund_evidence": {"refund": refund(A)}},
        )
        self.assertEqual(result["diagnosis"]["root_cause"], "already_succeeded")
        self.assertTrue(result["diagnosis"]["evidence_sufficient"])
        self.assertEqual(result["diagnosis"]["recommended_action"], "query_only")

    async def test_async_cross_order_must_not_claim_success(self):
        result = await self.run_mocked_workflow(
            {"order_no": A, "ticket_kind": "async_refund", "refund_id": "R-DEMO",
             "async_refund_evidence": {"refund": refund(B)}},
        )
        self.assert_no_unresolved_success(result)

    async def test_agent_new_conflicting_evidence_blocks_replay(self):
        result = await self.run_mocked_workflow(
            {"order_no": A}, order_found=False,
            agent=agent_result(
                decision("execute_replay", "unknown_result", "unknown_result_replay"),
                [trace_refund(B)],
            ),
        )
        self.assertTrue(result["hybrid"]["agent_triggered"])
        self.assert_replay_blocked(result)

    async def test_agent_query_only_does_not_make_wrong_order_success_true(self):
        result = await self.run_mocked_workflow(
            {"order_no": A, "refund_id": "R-DEMO"}, direct=refund(B),
            agent=agent_result(decision("query_only", "already_succeeded")),
        )
        self.assertTrue(result["hybrid"]["agent_triggered"])
        self.assert_no_unresolved_success(result)

    async def test_control_idempotency_conflict_keeps_special_query_case(self):
        failure = {
            "request_id": "REQ-DEMO",
            "error_code": "IDEMPOTENCY_KEY_CONFLICT",
            "business_context": {"order_no": A, "idempotency_key": "KEY-DEMO"},
        }
        result = await self.run_mocked_workflow(
            {"order_no": A, "request_id": "REQ-DEMO"},
            failure=failure, idempotent={**refund(B), "idempotency_key": "KEY-DEMO"},
        )
        self.assertEqual(result["diagnosis"]["root_cause"], "idempotency_conflict")
        self.assertEqual(result["diagnosis"]["replay_case"], "idempotency_conflict_query")

    async def test_defensive_same_case_is_not_permission_when_wf_insufficient(self):
        # Deliberately constructed boundary state; normal Workflow reachability
        # is NOT established. Equal case labels do not establish safe evidence.
        wf = workflow_result(
            sufficient=False, needs_user_info=True, replay_recommended=True,
            action="execute_replay", replay_case=CASE, trace=[
                {"tool": "get_ticket", "ok": True,
                 "result": {"ok": True, "data": {"order_no": A}}},
                trace_refund(B),
            ],
        )
        async def investigate(ticket_id, snapshot):
            return agent_result(decision("execute_replay", "amount_exceeded", CASE))
        result = await run_hybrid_diagnosis(
            "T-DEMO", workflow_runner=lambda _: wf, investigator=investigate,
        )
        self.assert_replay_blocked(result)


if __name__ == "__main__":
    unittest.main()

