from unittest import TestCase
from unittest.mock import patch
from scripts import conditional_audit as c


class AuditCases(TestCase):
    def setUp(self):
        self.now = {"evidence": {"status": "unknown"}, "snapshot": {"job_rows": []}}
        self.data = {
            "jobs": [],
            "attempts": [dict(direction="submit", http_status=504)],
        }
        self.good = {"items": [{"text": "渠道返回504。", "refs": ["E2"]}]}

    def test_routes(self):
        for q, reason in [
            ("渠道怎么回复的", None),
            ("为什么超时", "原因分析"),
            ("记录矛盾吗", "记录冲突"),
            ("可以重新提交吗", "操作风险"),
        ]:
            self.assertEqual(c.trigger(q, self.now), reason)

    def test_verdict(self):
        for v in [
            {"1": "reject"},
            {"1": "missing"},
            {"2": "pass"},
            {},
            c.RouteError("timeout"),
            {"1": "pass"},
        ]:
            with patch.object(c, "report_json", side_effect=[self.good, v]) as model:
                status, answer = c.assess("为什么", "原因分析", self.now, self.data)
                self.assertEqual(bool(answer), v == {"1": "pass"})
                self.assertEqual("items" in status, bool(answer))
                self.assertEqual(model.call_count, 2)

    def test_bad_report(self):
        for text, refs in [
            ("重发", ["E1"]),
            ("退款已成功", ["E1"]),
            ("超时", ["E9"]),
            ("超时", []),
        ]:
            with patch.object(
                c, "report_json", return_value={"items": [dict(text=text, refs=refs)]}
            ) as model:
                self.assertEqual(
                    c.assess("为什么", "原因分析", self.now, self.data)[0]["result"],
                    "rule_block",
                )
                self.assertEqual(model.call_count, 1)

    def test_negation_scope(self):
        for text in ["暂勿重试退款", "无法确认能否再退。", "不能证明退款已到账。",
                     "避免重复退款风险。", "暂勿强制释放预占。"]:
            self.assertFalse(c.unsupported(text, ["E1"], "unknown", [], []), text)
        for text in ["暂勿重试退款，建议重新提交", "不能证明已到账，但可直接退款",
                     "不是不要重试退款", "暂勿重发；强制释放预占", "已经到账"]:
            self.assertTrue(c.unsupported(text, ["E1"], "unknown", [], []), text)

    def test_evidence_scope(self):
        def blocked(text, refs):
            return c.unsupported(text,refs,"succeeded",[("query",200)],[("query_refund","succeeded")])
        for text, refs in [("查单和后台任务均显示succeeded", ["E2","E3"]),
                           ("原单成功", ["E2"]), ("查单结果为成功", ["E2"]),
                           ("HTTP 200证明退款成功", ["E1","E2"]),
                           ("查单返回504", ["E2"]), ("任务成功", ["E1"])]:
            self.assertTrue(blocked(text,refs),text)
        self.assertFalse(blocked("原单成功，查单返回200，任务成功", ["E1","E2","E3"]))
