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
        self.good = {"refs": ["E2.1"], "check": "original"}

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
            with patch.object(
                c,
                "report_json",
                side_effect=[
                    self.good,
                    dict(v, **{"2": "pass", "3": "pass"})
                    if isinstance(v, dict) and "1" in v
                    else v,
                ],
            ) as model:
                status, answer = c.assess("为什么", "原因分析", self.now, self.data)
                self.assertEqual(bool(answer), v == {"1": "pass"})
                self.assertEqual("items" in status, bool(answer))
                self.assertEqual(model.call_count, 2)

    def test_untrusted_content(self):
        for draft in [
            {"refs": ["E3.1"], "check": "logs"},
            {"refs": [], "check": "original"},
            {"refs": ["E1"], "check": "resubmit"},
            dict(self.good, text="退款已成功"),
            {"refs": ["E2.1", "E2.1"], "check": "manual"},
            {"refs": [{}], "check": "logs"},
        ]:
            with patch.object(c, "report_json", return_value=draft) as model:
                state, answer = c.assess("为什么", "原因分析", self.now, self.data)
                self.assertIsNone(answer)
                self.assertEqual(model.call_count, 1)

    def test_conflicting_layers(self):
        self.now["evidence"]["status"] = "failed"
        self.data["attempts"] = [dict(direction="query", http_status=200)]
        self.data["jobs"] = [dict(job_type="query_refund", status="succeeded")]
        with patch.object(
            c,
            "report_json",
            side_effect=[
                dict(refs=["E2.1", "E3.1"], check="manual"),
                dict.fromkeys("1234", "pass"),
            ],
        ):
            result, answer = c.assess("矛盾吗", "记录冲突", self.now, self.data)
            self.assertIn("商家原单状态为失败", answer)
            self.assertIn("查单请求返回 HTTP 200", answer)
            self.assertIn("查单任务状态为成功", answer)
            self.assertIn("人工核实", answer)
            self.assertEqual(result["check"], "manual")

    def test_safety_note(self):
        with patch.object(
            c, "report_json", side_effect=[self.good, dict.fromkeys("123", "pass")]
        ):
            _, answer = c.assess("再退吗", "操作风险", self.now, self.data)
            self.assertIn("暂勿变更原单", answer)

    def test_directed_retry(self):
        from scripts import demo_investigation as demo

        now = dict(
            evidence=dict(refund_id="r", status="unknown"),
            snapshot=dict(
                job_rows=[dict(job_type="query_refund", status="retry")],
                channel_rows=[dict(direction="query", http_status=504)],
            ),
        )

        def planner(views, options):
            if "channel" in views:
                self.assertEqual(views["channel"], [("query", 504)])
            return next(k for k in ("channel", "jobs", "scope", "logs") if k in options)

        with (
            patch.object(demo, "choose_native", planner),
            patch.object(demo.PortalClient, "_request", return_value={"data": []}),
            patch.object(demo, "timeline", return_value=[]),
        ):
            result = demo.probe(now, planner, "ticket")
            self.assertEqual(result["trace"], ["channel", "jobs", "scope", "logs"])
            self.assertIn("logs", result["missing"])
