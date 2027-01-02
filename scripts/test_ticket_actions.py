import os
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from scripts import demo_investigation as demo, conditional_audit as audit


class TicketActions(unittest.TestCase):
    def setUp(self):
        self.now = dict(
            state="diagnosis",
            snapshot=dict(
                job_rows=[], channel_rows=[dict(direction="submit", http_status=504)]
            ),
            evidence=dict(status="unknown", order_no="O", refund_id="R"),
        )
        self.data = dict(attempts=[dict(direction="submit", http_status=504)], jobs=[])

    @patch.dict(os.environ, LAB_QUERY_TICKET="a")
    def test_permissions(self):
        self.assertIn("sync", demo.ticket_actions("a", self.now))
        self.assertNotIn("sync", demo.ticket_actions("other", self.now))
        self.assertNotIn("hold", demo.ticket_actions("a", dict(self.now, hold=True)))
        self.now["evidence"]["status"] = "failed"
        self.assertEqual(
            demo.ticket_actions("a", self.now),
            ["copy_ticket", "refresh", "copy_handoff"],
        )

    def test_report(self):
        for state in ["ask", "confirm"]:
            self.assertEqual(
                demo.ticket_actions("a", dict(state=state)), ["copy_ticket", "restart"]
            )

    def test_no_risk(self):
        with patch.object(audit, "assess") as assess:
            demo.first_review("a", None, self.now, dict(attempts=[], jobs=[]))
            self.now["evidence"]["status"] = "succeeded"
            demo.first_review("a", None, self.now, self.data)
            assess.assert_not_called()

    def test_review(self):
        for verdict in ["pass", "reject"]:
            with (
                patch.object(demo, "bound", return_value=self.now),
                patch.object(
                    audit,
                    "report_json",
                    side_effect=[
                        dict(refs=["E2.1"], check="original"),
                        {"1": verdict, "2": "pass", "3": "pass"},
                    ],
                ),
            ):
                demo.first_review("a", None, self.now, self.data)
                self.assertEqual("items" in self.data["audit"], verdict == "pass")

    def test_changed(self):
        with (
            patch.object(
                demo,
                "bound",
                return_value=dict(snapshot=dict(job_rows=[{}], channel_rows=[])),
            ),
            patch.object(audit, "assess", return_value=({}, None)),
            self.assertRaises(HTTPException) as err,
        ):
            demo.first_review("a", None, self.now, self.data)
        self.assertEqual(err.exception.status_code, 409)
