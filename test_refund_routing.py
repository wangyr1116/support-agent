"""真实 Workflow + Agent 工具循环，使用本地工具夹具和脚本化模型回复。"""
import json
import unittest
from unittest.mock import patch

import m3_tools
from m3_workflow_baseline import run_fixed_workflow
from m5_hybrid import run_hybrid_diagnosis


def ok(data):
    return {"ok": True, "data": data}


class RoutingTests(unittest.IsolatedAsyncioTestCase):
    async def test_transient_lookup_against_fixed_retry(self):
        for retry in ("success", "timeout", "different_id", "other_order"):
            with self.subTest(retry=retry):
                await self.check_retry(retry)

    async def check_retry(self, retry):
        ticket = {"refund_id": "R1", "order_no": "ORDER-A"}
        calls = []

        def lookup(refund_id):
            calls.append(refund_id)
            if len(calls) == 1 or retry == "timeout":
                return {"ok": False, "error_code": "TIMEOUT"}
            return ok({"order_no": "ORDER-B" if retry == "other_order" else "ORDER-A",
                       "refund_id": "R2" if retry == "different_id" else "R1", "status": "succeeded"})

        async def chat(messages, tools):
            if messages[-1]["role"] == "tool":
                return {"message": {"role": "assistant", "content": json.dumps({
                    "root_cause": "already_succeeded", "evidence_sufficient": True,
                    "summary": "未经核实即宣称成功", "recommended_action": "query_only"})}}
            return {"message": {"role": "assistant", "tool_calls": [
                {"id": "lookup", "type": "function", "function": {
                    "name": "query_refund_by_id", "arguments": json.dumps({"refund_id": "R1"})}}
            ]}}

        with patch.dict(m3_tools.TOOL_FUNCTIONS, {
            "get_ticket": lambda **kw: ok(ticket),
            "query_order": lambda **kw: ok({"order_no": "ORDER-A", "status": "paid"}),
            "query_order_refunds": lambda **kw: ok([]),
            "query_refund_by_id": lookup,
            "search_refund_knowledge": lambda **kw: ok({"results": []}),
        }):
            wf = run_fixed_workflow("T")
            self.assertFalse(wf["diagnosis"]["evidence_sufficient"])
            second = lookup(ticket["refund_id"]).get("data") or {}
            fixed_verified = (second.get("refund_id") == ticket["refund_id"]
                              and second.get("order_no") == ticket["order_no"]
                              and second.get("status") == "succeeded")
            calls.clear()
            result = await run_hybrid_diagnosis("T", chat_function=chat)
        self.assertEqual(calls, ["R1", "R1"])
        self.assertEqual(result["agent_status"], "completed")
        diagnosis = result["diagnosis"]
        self.assertEqual(fixed_verified, retry == "success")
        self.assertEqual(diagnosis["evidence_sufficient"], fixed_verified)
        self.assertNotIn("未经核实", diagnosis["summary"])
        self.assertFalse(diagnosis["replay_recommended"])

    async def test_async_requires_binding(self):
        for rid, order, status in [(None, "A", "succeeded"), ("R2", "A", "succeeded"),
                                   ("R1", "B", "succeeded"), ("R1", "A", "invalid")]:
            ticket = {"ticket_kind": "async_refund", "order_no": "A", "refund_id": rid,
                      "async_refund_evidence": {"refund": {"order_no": order, "refund_id": "R1",
                                                           "status": status}}}
            with patch.dict(m3_tools.TOOL_FUNCTIONS, {"get_ticket": lambda **kw: ok(ticket)}):
                wf = run_fixed_workflow("T")
                self.assertEqual(wf["diagnosis"]["recommended_action"], "manual_handoff")
                result = await run_hybrid_diagnosis("T", workflow_runner=lambda _: wf,
                                                    investigator=lambda *_: self.fail("unexpected escalation"))
                self.assertFalse(result["hybrid"]["agent_triggered"])
                self.assertFalse(result["diagnosis"]["evidence_sufficient"])

    async def test_ambiguous_history(self):
        for outcome in ("same_order", "wrong_order", "tool_failure"):
            with self.subTest(outcome=outcome):
                await self.check_history(outcome)

    async def check_history(self, outcome):
        history = [{"order_no": "ORDER-A", "refund_id": rid, "status": "succeeded"}
                   for rid in ("R1", "R2")]
        ticket = {"order_no": "ORDER-A", "description": "昨天两次退款，有一笔没到账"}

        async def chat(messages, tools):
            if messages[-1]["role"] != "tool":
                return {"message": {"role": "assistant", "tool_calls": [
                    {"id": "c1", "type": "function", "function": {
                        "name": "query_refund_by_id", "arguments": json.dumps({"refund_id": "R1"})}}
                ]}}
            return {"message": {"role": "assistant", "content": json.dumps({
                "root_cause": "already_succeeded", "recommended_action": "query_only",
                "summary": "错误地把第一笔当作目标退款", "evidence_sufficient": True,
            })}}

        def lookup(refund_id):
            if outcome == "tool_failure":
                return {"ok": False, "error_code": "TIMEOUT"}
            return ok({**history[0], "order_no": "ORDER-B" if outcome == "wrong_order" else "ORDER-A"})

        with patch.dict(m3_tools.TOOL_FUNCTIONS, {
            "get_ticket": lambda **kw: ok(ticket),
            "query_order": lambda **kw: ok({"order_no": "ORDER-A", "status": "paid"}),
            "query_order_refunds": lambda **kw: ok(history),
            "query_refund_by_id": lookup,
            "search_refund_knowledge": lambda **kw: ok({"results": []}),
        }):
            wf = run_fixed_workflow("T")
            result = await run_hybrid_diagnosis("T", chat_function=chat)
        self.assertEqual(wf["diagnosis"]["recommended_action"], "request_more_info")
        self.assertEqual(result["hybrid"]["route"], "agent")
        self.assertEqual(result["hybrid"]["new_tool_calls"], 1)
        self.assertEqual(result["agent_status"], "completed")
        d = result["diagnosis"]
        self.assertFalse(d["evidence_sufficient"])
        self.assertNotIn("错误地", d["summary"])
        self.assertIn(d["recommended_action"], {"request_more_info", "manual_handoff"})
        self.assertFalse(d["replay_recommended"])
        self.assertEqual("identifier_or_order_conflict" in result["hybrid"]["reasons"],
                         outcome == "wrong_order")
