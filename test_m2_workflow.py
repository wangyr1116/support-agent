"""M2 Support Workflow 的离线单元测试：使用 Fake Portal，不访问真实网络/MySQL。"""

from __future__ import annotations

import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

import m2_store  # noqa: E402
from m2_workflow import retry_callback, start_diagnosis  # noqa: E402
from portal_client import PortalUnavailable  # noqa: E402


class FakePortal:
    def __init__(self, *, finalize_error: Exception | None = None):
        self.finalize_error = finalize_error
        self.started = []
        self.finalized = []
        self.cases = []
        self.finalize_calls = 0

    def get_ticket(self, ticket_id):
        return {"ticket_id": ticket_id, "request_id": "req-1", "status": "investigating"}

    def get_failure(self, ticket_id):
        return {
            "request_id": "req-1",
            "error_code": "REFUND_AMOUNT_EXCEEDED",
            "error_summary": "超过可退金额",
            "business_context": {
                "order_no": "ORDER-PARTIAL-001",
                "requested_amount_minor": 8000,
                "available_refund_amount_minor": 7000,
            },
        }

    def get_order(self, order_no):
        return {
            "order_no": order_no,
            "status": "partially_refunded",
            "available_refund_amount_minor": 7000,
        }

    def list_refunds(self, order_no):
        return [{"refund_id": "r1"}]

    def start_run(self, ticket_id, payload):
        self.started.append((ticket_id, payload["run_id"]))
        return {"created": True, "data": {"run_id": payload["run_id"], "status": "running"}}

    def execute_replay_case(self, payload):
        self.cases.append(payload)
        return {
            "status": "replay_passed",
            "message": "隔离订单复测通过",
            "replay_request": {"body": {"amount_minor": 7000}},
            "replay_response": {"status_code": 201},
            "assertions": [{"name": "累计退款正确", "passed": True}],
        }

    def finalize_run(self, run_id, payload):
        self.finalize_calls += 1
        if self.finalize_error and self.finalize_calls == 1:
            raise self.finalize_error
        self.finalized.append((run_id, payload["status"]))
        return {"updated": True, "ticket_status_changed": True, "data": payload}


class BlockedPortal(FakePortal):
    def get_failure(self, ticket_id):
        failure = super().get_failure(ticket_id)
        failure["error_code"] = "IDEMPOTENCY_KEY_CONFLICT"
        return failure

    def execute_replay_case(self, payload):
        self.cases.append(payload)
        return {
            "status": "blocked",
            "message": "只能查询原退款，不能换键。",
            "replay_request": None,
            "replay_response": {"refund_id": "original"},
            "assertions": [],
        }


class DownPortal(FakePortal):
    def get_ticket(self, ticket_id):
        raise PortalUnavailable("connection refused")


class M2WorkflowTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        db_patch = patch.object(m2_store, "DB_PATH", Path(directory.name) / "m2-test.db")
        db_patch.start()
        self.addCleanup(db_patch.stop)
        m2_store.init_db()

    def test_amount_diagnosis_executes_fixed_case_and_syncs(self):
        portal = FakePortal()
        run = start_diagnosis("T1", task_id="task-1", run_id="run-1", portal=portal)

        self.assertEqual(run["status"], "replay_passed")
        self.assertEqual(run["callback_status"], "synced")
        self.assertEqual(portal.cases[0]["case_type"], "amount_exceeded_corrected")
        self.assertEqual(portal.started[0][1], "run-1")
        self.assertEqual(portal.finalized, [("run-1", "replay_passed")])
        tools = [item["tool"] for item in run["tool_trace"]]
        self.assertIn("get_failure_evidence", tools)
        self.assertIn("get_order", tools)
        self.assertIn("execute_configured_case", tools)
        self.assertTrue(all(item["ok"] for item in run["tool_trace"] if item["tool"] != "search_runbook"))

    def test_llm_explanation_is_used_but_cannot_change_status(self):
        portal = FakePortal()
        fake_llm = {
            "ok": True,
            "summary": "模型解释：当前可退余额不足，应在隔离订单验证修正金额。",
            "model": "fake-model",
            "usage": {"total_tokens": 123},
        }
        with patch("m2_workflow.generate_diagnosis", return_value=fake_llm):
            run = start_diagnosis("T1", task_id="task-llm", run_id="run-llm", portal=portal)

        self.assertEqual(run["status"], "replay_passed")
        self.assertIn("模型解释", run["diagnosis"])
        self.assertIn("确定性规则与复测事实", run["diagnosis"])
        llm_trace = [item for item in run["tool_trace"] if item["tool"] == "llm_diagnosis"]
        self.assertEqual(len(llm_trace), 1)
        self.assertTrue(llm_trace[0]["ok"])
        self.assertEqual(portal.cases[0]["case_type"], "amount_exceeded_corrected")

    def test_finalize_failure_is_persisted_and_can_retry(self):
        portal = FakePortal(finalize_error=PortalUnavailable("timeout"))
        run = start_diagnosis("T1", task_id="task-1", run_id="run-retry", portal=portal)

        self.assertEqual(run["callback_status"], "pending")
        self.assertIn("timeout", run["callback_error"])
        self.assertEqual(portal.finalize_calls, 1)

        retried = retry_callback("run-retry", portal=portal)
        self.assertEqual(retried["callback_status"], "synced")
        self.assertEqual(portal.finalize_calls, 2)
        self.assertEqual(portal.finalized[-1], ("run-retry", "replay_passed"))

    def test_conflict_case_is_blocked_without_write_request(self):
        portal = BlockedPortal()
        run = start_diagnosis("T2", task_id="task-2", run_id="run-block", portal=portal)

        self.assertEqual(run["status"], "blocked")
        self.assertEqual(portal.cases[0]["case_type"], "idempotency_conflict_query")
        self.assertIsNone(run["replay"]["replay_request"])
        self.assertEqual(run["finalize_payload"]["status"], "blocked")

    def test_portal_down_creates_local_failed_run_without_write(self):
        portal = DownPortal()
        run = start_diagnosis("T3", task_id="task-3", run_id="run-down", portal=portal)

        self.assertEqual(run["status"], "failed")
        self.assertIsNone(run["request_id"])
        self.assertEqual(run["callback_status"], "pending")
        self.assertIn("connection refused", run["callback_error"])


if __name__ == "__main__":
    unittest.main()
