"""M3 固定 Workflow、动态 Agent 循环和执行边界的离线测试。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import m2_store  # noqa: E402
import m3_service  # noqa: E402
import m3_workflow_baseline as baseline  # noqa: E402
from m3_agent import diagnose_with_agent  # noqa: E402
from m3_identifiers import extract_identifiers  # noqa: E402


class FakePortal:
    def __init__(self):
        self.started = []
        self.finalized = []
        self.replays = []

    def start_run(self, ticket_id, payload):
        self.started.append((ticket_id, payload))
        return {"ok": True, "data": {"run_id": payload["run_id"], "status": "running"}}

    def finalize_run(self, run_id, payload):
        self.finalized.append((run_id, payload))
        return {"ok": True, "data": {"run_id": run_id, "status": payload["status"]}}

    def execute_replay_case(self, payload):
        self.replays.append(payload)
        return {"status": "replay_passed", "message": "ok", "assertions": [{"passed": True}]}


class M3IdentifierTest(unittest.TestCase):
    def test_extract_structured_ids_from_natural_language(self):
        ids = extract_identifiers(
            "订单 ORDER-PARTIAL-001 的退款 R20261218141452559913eeb4f91b 失败，"
            "幂等键: idem-test-001，请求 70ddc9fe5e544a9fa8bb48a7b7717af9"
        )
        self.assertEqual(ids["order_no"], "ORDER-PARTIAL-001")
        self.assertEqual(ids["refund_id"], "R20261218141452559913eeb4f91b")
        self.assertEqual(ids["idempotency_key"], "idem-test-001")
        self.assertEqual(ids["request_id"], "70ddc9fe5e544a9fa8bb48a7b7717af9")


class M3FixedWorkflowTest(unittest.TestCase):
    def test_cross_order_refund_requires_clarification(self):
        diagnosis = baseline._classify(
            ticket={"order_no": "ORDER-A"}, failure=None,
            order={"order_no": "ORDER-A"}, refunds=[],
            refund={"refund_id": "R2", "order_no": "ORDER-B", "status": "succeeded"},
            idempotent_refund=None, citations=[],
        )
        self.assertEqual(diagnosis["root_cause"], "insufficient_evidence")
        self.assertEqual(diagnosis["recommended_action"], "request_more_info")
        self.assertFalse(diagnosis["replay_recommended"])

    def test_unknown_result_requires_matching_original_refund_and_supported_code(self):
        context = {"order_no": "ORDER-A", "idempotency_key": "key-123",
                   "requested_amount_minor": 100, "currency": "CNY"}
        original = {"order_no": "ORDER-A", "idempotency_key": "key-123",
                    "amount_minor": 100, "currency": "CNY", "status": "succeeded", "refund_id": "R1"}
        for code, record, expected in (
            ("GATEWAY_TIMEOUT", None, False),
            ("GATEWAY_TIMEOUT", original, False),
            ("REFUND_RESULT_UNKNOWN", None, False),
            ("REFUND_RESULT_UNKNOWN", {**original, "amount_minor": 200}, False),
            ("REFUND_RESULT_UNKNOWN", original, True),
        ):
            with self.subTest(code=code, record=record):
                diagnosis = baseline._classify(
                    ticket={"order_no": "ORDER-A", "request_id": "req1"},
                    failure={"request_id": "req1", "error_code": code, "business_context": context},
                    order={"order_no": "ORDER-A"}, refunds=[], refund=None,
                    idempotent_refund=record, citations=[],
                )
                self.assertEqual(diagnosis["replay_recommended"], expected)
                self.assertEqual(diagnosis["recommended_action"], "execute_replay" if expected else "manual_handoff")
                self.assertEqual(diagnosis["needs_user_info"], not expected)

    def test_amount_failure_uses_same_read_tools_and_recommends_whitelisted_case(self):
        def fake_call(name, arguments):
            if name == "get_ticket":
                return {"ok": True, "data": {
                    "ticket_id": "T1",
                    "request_id": "req1",
                    "description": "退款一直失败",
                    "order_no": "ORDER-PARTIAL-001",
                }}
            if name == "get_ticket_failure":
                return {"ok": True, "data": {
                    "request_id": "req1",
                    "error_code": "REFUND_AMOUNT_EXCEEDED",
                    "error_summary": "超额退款",
                    "business_context": {
                        "order_no": "ORDER-PARTIAL-001",
                        "requested_amount_minor": 8000,
                        "available_amount_minor": 7000,
                    },
                }}
            if name == "query_order":
                return {"ok": True, "data": {"order_no": "ORDER-PARTIAL-001", "status": "partially_refunded"}}
            if name == "query_order_refunds":
                return {"ok": True, "data": [{"refund_id": "R1", "amount_minor": 3000}]}
            if name == "search_refund_knowledge":
                return {"ok": True, "data": {"results": []}}
            return {"ok": True, "data": None}

        original = baseline.m3_tools.call_tool
        baseline.m3_tools.call_tool = fake_call
        try:
            result = baseline.run_fixed_workflow("T1")
        finally:
            baseline.m3_tools.call_tool = original

        diagnosis = result["diagnosis"]
        self.assertEqual(diagnosis["root_cause"], "amount_exceeded")
        self.assertEqual(diagnosis["replay_case"], "amount_exceeded_corrected")
        self.assertTrue(diagnosis["evidence_sufficient"])
        tools = [item["tool"] for item in result["tool_trace"]]
        self.assertIn("get_ticket_failure", tools)
        self.assertIn("query_order", tools)
        self.assertIn("query_order_refunds", tools)


class ScriptedGateway:
    def __init__(self):
        self.calls = []

    async def list_tools(self):
        return [{
            "name": "get_ticket",
            "description": "ticket",
            "inputSchema": {"type": "object", "properties": {"ticket_id": {"type": "string"}}},
        }]

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        return {"ok": True, "data": {"ticket_id": arguments["ticket_id"], "description": "只有订单号", "order_no": "O1"}}

    async def aclose(self):
        return None


class M3AgentLoopTest(unittest.IsolatedAsyncioTestCase):
    async def test_tool_result_is_returned_to_model_and_final_json_normalized(self):
        gateway = ScriptedGateway()
        messages_seen = []

        async def fake_chat(messages, tools):
            messages_seen.extend(messages)
            if not any(m.get("role") == "tool" for m in messages):
                return {
                    "model": "fake-model",
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [{
                            "id": "call-1",
                            "type": "function",
                            "function": {"name": "get_ticket", "arguments": '{"ticket_id":"T1"}'},
                        }],
                    },
                }
            return {
                "model": "fake-model",
                "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
                "message": {
                    "role": "assistant",
                    "content": '{"root_cause":"insufficient_evidence","summary":"缺少请求证据","evidence_sufficient":false,"needs_user_info":true,"recommended_action":"request_more_info"}',
                },
            }

        result = await diagnose_with_agent("T1", gateway=gateway, chat_function=fake_chat)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["diagnosis"]["root_cause"], "insufficient_evidence")
        self.assertEqual(gateway.calls, [("get_ticket", {"ticket_id": "T1"})])
        self.assertEqual(result["usage"]["total_tokens"], 45)
        self.assertTrue(any(m.get("role") == "tool" and "O1" in m.get("content", "") for m in messages_seen))


class M3ExecutionBoundaryTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        db_patch = patch.object(m2_store, "DB_PATH", Path(directory.name) / "m3-test.db")
        db_patch.start()
        self.addCleanup(db_patch.stop)
        m2_store.init_db()

    def test_incomplete_evidence_blocks_bound_replay_and_duplicate_run(self):
        portal = FakePortal()
        ticket_id = "T-bound-incomplete"
        calls = []

        def fake_agent_runner(ticket):
            calls.append(ticket)
            return {
                "diagnosis": {"root_cause": "unknown_result", "evidence_sufficient": False,
                              "needs_user_info": True, "recommended_action": "execute_replay",
                              "replay_recommended": True, "replay_case": "unknown_result_replay"},
                "trace": [{"tool": "get_ticket", "ok": True,
                           "result": {"ok": True, "data": {"ticket_id": ticket, "request_id": "req-bound"}}}],
                "status": "completed",
            }

        args = dict(task_id="task-incomplete", run_id="run-incomplete", portal=portal,
                    agent_runner=fake_agent_runner)
        first = m3_service.run_diagnosis(ticket_id, "agent", **args)
        second = m3_service.run_diagnosis(ticket_id, "agent", **args)
        self.assertEqual(first["status"], "blocked")
        self.assertEqual(second["run_id"], first["run_id"])
        self.assertEqual(calls, [ticket_id])
        self.assertEqual(portal.replays, [])

    def test_agent_replay_recommendation_without_request_id_does_not_call_portal_write(self):
        m2_store.init_db()
        portal = FakePortal()

        def fake_agent_runner(ticket_id):
            return {
                "diagnosis": {
                    "root_cause": "unknown_result",
                    "summary": "模型建议复测，但缺少 request_id。",
                    "evidence": [],
                    "evidence_sufficient": False,
                    "needs_user_info": True,
                    "recommended_action": "execute_replay",
                    "replay_recommended": True,
                    "replay_case": "unknown_result_replay",
                },
                "trace": [{"type": "tool_call", "tool": "get_ticket", "ok": True}],
                "usage": {"total_tokens": 1},
                "model": "fake",
                "status": "blocked",
            }

        run = m3_service.run_diagnosis(
            "T-fuzzy-missing",
            "agent",
            task_id="task-boundary",
            run_id="m3run-boundary-1",
            portal=portal,
            agent_runner=fake_agent_runner,
        )
        self.assertEqual(run["status"], "blocked")
        self.assertEqual(portal.replays, [])
        self.assertEqual(portal.finalized[0][1]["status"], "blocked")
        self.assertTrue(any(item.get("type") == "controlled_replay_skipped" for item in run["tool_trace"]))


if __name__ == "__main__":
    unittest.main()
