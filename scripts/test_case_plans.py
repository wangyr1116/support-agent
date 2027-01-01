import unittest
from unittest.mock import patch
from fastapi import HTTPException
from scripts import case_plans as plans, demo_investigation as demo


def case(code, status="unknown"):
    return dict(
        state="diagnosis",
        evidence=dict(status=status),
        snapshot=dict(channel_rows=[dict(direction="submit", http_status=code)]),
    )


class Plans(unittest.TestCase):
    def test_refund(self):
        self.assertEqual(
            set(plans.refund_plans(case(504))), {"timeout", "query_success"}
        )
        self.assertEqual(set(plans.refund_plans(case(202, "processing"))), {"control"})
        self.assertFalse(plans.refund_plans(case(504, "succeeded")))
        self.assertFalse(plans.refund_plans(case(500)))
        self.assertFalse(plans.refund_plans({}))

    def test_ambiguous(self):
        result = case(504)
        result["snapshot"]["channel_rows"] *= 2
        self.assertFalse(plans.refund_plans(result))

    def test_merchant_guard(self):
        with (
            patch.object(demo, "bound", return_value=case(504)),
            patch.object(demo, "run_chain") as runner,
            self.assertRaises(HTTPException),
        ):
            demo.inspect("ticket", demo.Inspect(turn="a" * 32, scenario="control"))
        runner.assert_not_called()

    def test_user_guard(self):
        for ticket, mode in [
            ("API-req-001", "success"),
            ("API-req-003", "rename_email"),
        ]:
            with self.assertRaises(HTTPException) as caught:
                plans.api_action(ticket, plans.RequestAction(scenario=mode))
            self.assertEqual(caught.exception.status_code, 409)

    def test_user_contract(self):
        result = plans.api_action(
            "API-req-001", plans.RequestAction(scenario="rename_email")
        )
        self.assertTrue(result["ok"])

    def test_query_evidence(self):
        row = case(504, "processing")
        query = dict(direction="query", http_status=200)
        row["snapshot"]["channel_rows"].append(query)
        self.assertEqual(set(plans.refund_plans(row)), {"success", "failure"})
        query["http_status"] = 503
        self.assertFalse(plans.refund_plans(row))

    def test_block_unrelated_or_duplicate_rules(self):
        for duplicate in [
            plans.RULES[0],
            dict(plans.RULES[0], checks={"rename_email": "other"}),
        ]:
            rules = (
                plans.RULES + [duplicate]
                if duplicate is plans.RULES[0]
                else [duplicate]
            )
            with patch.object(plans, "RULES", rules):
                self.assertFalse(plans.refund_plans(case(504)))

    def test_dead_job(self):
        row = case(504)
        row["snapshot"]["job_rows"] = [dict(status="dead")]
        self.assertFalse(plans.refund_plans(row))


class Recommendation(unittest.TestCase):
    def setUp(self):
        self.record = case(504)
        self.data = dict(
            trace=["channel", "jobs"],
            jobs=[],
            attempts=self.record["snapshot"]["channel_rows"],
            audit={"result": "passed"},
        )

    def test_approved_only(self):
        with (
            patch.object(demo, "report_json", return_value={"mode": "timeout"}),
            patch.object(demo, "run_chain") as run,
        ):
            self.assertEqual(
                demo.recommend_replay(self.record, self.data),
                dict(mode="timeout", by="model"),
            )
            run.assert_not_called()

    def test_unsafe_response(self):
        for value in [
            {"mode": "control"},
            {"mode": "timeout", "do": True},
            None,
            {"mode": []},
            {"mode": None},
        ]:
            with patch.object(demo, "report_json", return_value=value):
                self.assertIsNone(demo.recommend_replay(self.record, self.data))

    def test_blocked(self):
        with patch.object(demo, "report_json") as call:
            for override in [
                dict(trace=["jobs"]),
                dict(missing=["channel"]),
                dict(audit={"result": "rejected"}),
            ]:
                self.assertIsNone(
                    demo.recommend_replay(self.record, dict(self.data, **override))
                )
            call.assert_not_called()

    def test_degraded(self):
        with patch.object(demo, "report_json", side_effect=demo.RouteError("timeout")):
            self.assertIsNone(demo.recommend_replay(self.record, self.data))

    def test_single(self):
        with patch.object(demo, "report_json") as call:
            self.assertEqual(
                demo.recommend_replay(case(202, "processing"), self.data)["by"], "rule"
            )
            call.assert_not_called()
