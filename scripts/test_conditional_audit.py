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
