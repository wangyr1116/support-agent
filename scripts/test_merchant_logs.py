import logging
import unittest
from unittest.mock import patch
from scripts.demo_timeline import MerchantLogs
from scripts import demo_investigation as demo


class LogTests(unittest.TestCase):
    def test_bound(self):
        logs = MerchantLogs()
        r = logging.LogRecord("api_portal.m5_jobs", 20, "", 1, "private", (), None)
        r.event = "job_claimed"
        logs.collect(r, dict(request_id="a", refund_id="r"))
        self.assertFalse(logs.match("other", "a"))
        self.assertFalse(logs.match("r", "other"))
        self.assertNotIn("private", repr(logs.match("r", "a")))
        self.assertEqual(len(logs.match("r", "a")), 1)

    def test_channel_hidden(self):
        logs = MerchantLogs()
        r = logging.LogRecord("m5-mock-channel.http", 20, "", 1, "", (), None)
        r.event = "http_request"
        logs.collect(r, dict(request_id="a", refund_id="r"))
        self.assertEqual(logs.match("r", "a"), [])

    def test_agent(self):
        now = {
            "evidence": {"status": "unknown", "refund_id": "R"},
            "snapshot": {"job_rows": [], "channel_rows": []},
        }

        def choose(views, options):
            if not views:
                return "logs"
            self.assertNotIn("logs", options)
            self.assertEqual(views["logs"], [("job_finished", "succeeded", None)])
            return "channel" if "channel" in options else "scope"

        with patch.object(
            demo,
            "timeline",
            return_value=[
                dict(
                    logs=[
                        dict(event="job_finished", status="succeeded", job_id="private")
                    ]
                )
            ],
        ) as fetch:
            with patch.object(demo.PortalClient, "_request", return_value={"data": []}):
                result = demo.probe(now, choose, "ticket")
            fetch.assert_called_once_with("ticket", now)
        self.assertEqual(result["trace"], ["logs", "channel", "scope"])
        self.assertNotIn("private", repr(result))
        self.assertNotIn("中断", result["source"])

    def test_empty(self):
        now = {
            "evidence": {"status": "unknown", "refund_id": "R"},
            "snapshot": {"job_rows": [], "channel_rows": []},
        }
        with patch.object(demo, "timeline", return_value=[]):
            with patch.object(demo.PortalClient, "_request", return_value={"data": []}):
                result = demo.probe(now, lambda *_: "logs", "ticket")
        self.assertEqual(result["log_events"], [])
        self.assertEqual(result["trace"], ["logs", "channel", "scope"])
        self.assertIn("中断", result["source"])

    def test_no_answer(self):
        with self.assertRaisesRegex(demo.RouteError, "no_final_answer"):
            demo.decode_route({"results": [{"error": "no_final_answer"}]}, 1)

    def test_recovery(self):
        now = {
            "evidence": {"status": "unknown", "refund_id": "R"},
            "snapshot": {"job_rows": [], "channel_rows": [{"http_status": 504}]},
        }
        from unittest.mock import Mock

        for values, expected in [
            (
                [demo.RouteError("no_final_answer"), "jobs", "scope", "channel"],
                ["model"] * 3,
            ),
            (
                [
                    "jobs",
                    demo.RouteError("no_final_answer"),
                    demo.RouteError("no_final_answer"),
                ],
                ["model", "rule", "rule"],
            ),
            ([demo.RouteError("connection_or_timeout")], ["rule"] * 3),
        ]:
            planner = Mock(side_effect=values)
            with patch.object(demo.PortalClient, "_request", return_value={"data": []}):
                data = demo.probe(now, planner)
            self.assertEqual([r["by"] for r in data["routes"]], expected)
            self.assertLessEqual(planner.call_count, 4)
            self.assertEqual(len(set(data["trace"])), 3)
            self.assertTrue(data["errors"])

    def test_last_answer_empty(self):
        from unittest.mock import Mock

        now = {
            "evidence": {"status": "unknown", "refund_id": "R"},
            "snapshot": {"job_rows": [], "channel_rows": [{"http_status": 504}]},
        }
        with patch.object(
            demo.PortalClient,
            "_request",
            return_value={
                "data": [
                    {
                        "aggregate_type": "refund",
                        "aggregate_id": "R",
                        "status": "pending",
                    }
                ]
            },
        ):
            planner = Mock(
                side_effect=["channel", "scope", demo.RouteError("no_final_answer")]
            )
            d = demo.probe(
                now, planner, "ticket", reserve=False, retry=False, recover=False
            )
            self.assertEqual(d["missing"], ["execution"])
