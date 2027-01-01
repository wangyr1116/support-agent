import unittest
from unittest.mock import patch
from scripts import (
    action_registry as ar,
    case_plans as plans,
    demo_investigation as demo,
)
from scripts.test_case_plans import case


class Registry(unittest.TestCase):
    def setUp(self):
        self.row = case(504)
        self.row["evidence"].update(order_no="O", refund_id="R")
        self.auth = patch.dict("os.environ", LAB_QUERY_TICKET="t")
        self.auth.start()
        self.addCleanup(self.auth.stop)

    def options(self, t="t"):
        return ar.refund_options(t, self.row, plans.refund_plans(self.row))

    def test_sync(self):
        self.assertTrue(ar.permits(self.options(), "sync"))
        self.assertFalse(ar.permits(self.options("other"), "sync"))
        self.row["snapshot"]["channel_rows"] *= 2
        self.assertFalse(ar.permits(self.options(), "sync"))
        self.assertFalse(ar.permits(self.options(), "replay"))

    def test_terminal(self):
        for status in ("succeeded", "failed", "pending"):
            self.row["evidence"]["status"] = status
            self.assertFalse(ar.permits(self.options(), "sync"))
            self.assertFalse(ar.permits(self.options(), "replay"))

    def test_report(self):
        for stage, key in [
            ("ask", "clarify"),
            ("confirm", "confirm"),
            ("manual_handoff", "conflict"),
        ]:
            self.assertEqual(
                [o["id"] for o in ar.refund_options("t", dict(state=stage), {})], [key]
            )

    def test_api(self):
        data = plans.list_api()["data"]
        self.assertEqual(len(data), 7)
        for row in data:
            self.assertEqual(len(row["operations"]), 1)
            self.assertEqual(
                row["operations"][0]["executor"],
                "replay" if row["request_id"] == "req-001" else "draft",
            )

    def test_ranking(self):
        opts = self.options()
        keys = [o["id"] for o in opts]
        data = dict(trace=["channel", "jobs"], attempts=[], jobs=[])
        for sequence in (keys, keys[:-1], keys + ["extra"], keys + [keys[0]], None):
            with (
                patch.object(
                    demo,
                    "report_json",
                    return_value=dict(order=sequence, mode="timeout"),
                ),
                patch.object(demo, "run_chain") as run,
            ):
                self.assertEqual(
                    bool(demo.recommend_replay(self.row, data, opts)), sequence == keys
                )
                run.assert_not_called()

    def test_policy(self):
        self.assertEqual(
            len(ar.RULES), len({(r["business"], r["id"]) for r in ar.RULES})
        )
        for rule in ar.RULES:
            self.assertIn(rule["executor"], ar.ALLOWED[rule["business"]])
            self.assertTrue(rule["when"])
