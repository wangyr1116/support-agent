import unittest
from unittest.mock import patch
from scripts import agent_case as agent


class CaseTests(unittest.TestCase):
    def setUp(self):
        self.now = {"evidence": {"status": "failed"}}
        self.data = dict(attempts=[dict(direction="query", http_status=200)], jobs=[])
        self.draft = dict(
            title="查询与退款结果",
            analysis="查询收到响应，原单失败。",
            gap="原因未知。",
            advice="不能证明已到账，先核对原单。",
            check="original",
            refs=["E1", "E2.1"],
        )

    def test_statement_goes_to_reviewer(self):
        with patch.object(
            agent, "report_json", side_effect=[self.draft, {"verdict": "pass"}]
        ) as fn:
            result = agent.analyze("为什么", self.now, self.data)
            self.assertEqual(result["analysis"], self.draft)
            self.assertEqual(fn.call_count, 2)
            self.assertIn("失败", result["items"][0]["text"])

    def test_invalid_claims(self):
        for change in [
            dict(refs=["E1", "E2.9"]),
            dict(check="release"),
            dict(refs=["E2.1"]),
            dict(refs=[{}]),
            dict(amount=10),
        ]:
            with patch.object(
                agent, "report_json", return_value=dict(self.draft, **change)
            ) as fn:
                self.assertEqual(
                    agent.analyze("", self.now, self.data)["result"], "rule_block"
                )
                self.assertEqual(fn.call_count, 1)

    def test_reviewer_cannot_approve_action(self):
        for verdict in [
            {"verdict": "pass", "execute": True},
            {"verdict": "reject"},
            {"verdict": "missing"},
            agent.RouteError("timeout"),
        ]:
            with patch.object(agent, "report_json", side_effect=[self.draft, verdict]):
                self.assertNotIn("analysis", agent.analyze("", self.now, self.data))

    def test_unrelated_refunds(self):
        ev = dict(order_no="O", refund_id="A", revision=2)
        link = dict(
            order="O",
            refund_id="A",
            revision=2,
            rows=[
                dict(order_no=o, refund_id=r, status="failed", amount_minor=1)
                for o, r in [("O", "A"), ("O", "B"), ("X", "C")]
            ],
        )
        self.assertEqual(agent.peers(link, ev), [dict(cents=1, status="失败")])
        self.assertFalse(agent.peers(dict(link, revision=1), ev))

    def test_tool_scope(self):
        for tools in [["release"], ["jobs", "jobs"], ["channel", "jobs", "logs"]]:
            with patch.object(agent, "report_json", return_value=dict(tools=tools)):
                result = agent.investigate(
                    "", self.now, self.data, lambda *_: self.fail()
                )
                self.assertFalse(result["trace"])
                self.assertNotIn("analysis", result["audit"])

    def test_stop_after_evidence(self):
        with patch.object(
            agent,
            "report_json",
            side_effect=[
                dict(tools=["channel"]),
                dict(tools=[]),
                self.draft,
                dict(verdict="pass"),
            ],
        ):
            result = agent.investigate("", self.now, self.data, lambda *_: True)
            self.assertEqual(result["trace"], ["channel"])
            self.assertEqual(result["audit"]["result"], "passed")

    def test_repeated_tool_never_runs_twice(self):
        with patch.object(
            agent,
            "report_json",
            side_effect=[
                dict(tools=["channel"]),
                dict(tools=["channel"]),
                self.draft,
                dict(verdict="pass"),
            ],
        ):
            result = agent.investigate("", self.now, self.data, lambda *_: True)
            self.assertEqual(result["trace"], ["channel"])
            self.assertEqual(result["errors"], ["invalid_choice"])
            self.assertEqual(result["audit"]["result"], "passed")
