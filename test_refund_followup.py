import tempfile
import unittest
from pathlib import Path
from unittest.mock import call, patch

from fastapi.testclient import TestClient

import m2_store
from api import app


class FollowupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = patch.object(m2_store, "DB_PATH", Path(temp.name) / "turns.db")
        path.start()
        self.addCleanup(path.stop)
        client = patch("m3_tools.PortalClient", autospec=True)
        self.portal = client.start().return_value
        self.addCleanup(client.stop)
        self.ticket = dict(
            ticket_id="T1", ticket_kind="user_report", order_no="ORDER-1"
        )
        self.a = dict(order_no="ORDER-1", refund_id="R1", status="succeeded")
        self.b = dict(order_no="ORDER-1", refund_id="R2", status="processing")
        self.portal.get_ticket.return_value = self.ticket
        self.portal.list_refunds.return_value = [self.a, self.b]
        self.portal.get_refund.return_value = self.b

    def post(self, payload, ticket="T1"):
        with TestClient(app) as client:
            return client.post(f"/api/m3/tickets/{ticket}/followup", json=payload)

    def ask(self):
        result = self.post({}).json()["data"]
        self.assertEqual(result["state"], "ask")
        self.assertEqual(result["evidence"]["candidates"], ["R1", "R2"])
        return dict(turn=result["turn"], refund_id="R2")

    def test_continue_once(self):
        reply = self.ask()
        self.portal.get_refund.return_value = dict(self.b, status="succeeded")
        self.assertEqual(self.post(reply, "T2").status_code, 409)
        out = self.post(reply).json()["data"]
        self.assertEqual(
            out["evidence"],
            dict(order_no="ORDER-1", refund_id="R2", status="succeeded"),
        )
        self.assertFalse(out["execute_replay"])
        self.assertEqual(self.post(reply).status_code, 409)
        self.assertEqual(
            self.portal.method_calls,
            [call.get_ticket("T1"), call.list_refunds("ORDER-1")] * 2
            + [call.get_refund("R2")],
        )

    def test_bad_target(self):
        reply = self.ask()
        reply["refund_id"] = "R3"
        self.assertEqual(self.post(reply).json()["data"]["state"], "manual_handoff")
        self.portal.get_refund.assert_not_called()

    def test_stale(self):
        reply = self.ask()
        self.portal.list_refunds.return_value = [self.a]
        self.assertEqual(self.post(reply).json()["data"]["state"], "manual_handoff")
        self.portal.get_refund.assert_not_called()

    def test_conflict(self):
        reply = self.ask()
        self.portal.get_refund.return_value = dict(self.b, order_no="ORDER-2")
        self.assertEqual(self.post(reply).json()["data"]["state"], "manual_handoff")

    def test_expired(self):
        reply = self.ask()
        with m2_store.db() as db:
            db.execute("UPDATE refund_followups SET created=0")
        self.assertEqual(self.post(reply).status_code, 409)

    def test_error(self):
        reply = self.ask()
        self.portal.get_refund.side_effect = TimeoutError()
        self.assertEqual(self.post(reply).json()["data"]["state"], "manual_handoff")

    def test_async(self):
        self.ticket.update(
            ticket_kind="async_refund",
            refund_id="R2",
            async_refund_evidence=dict(order={"order_no": "ORDER-1"}, refund=self.b),
        )
        self.assertEqual(
            self.post({}).json()["data"]["evidence"]["status"], "processing"
        )
        self.assertEqual(self.portal.method_calls, [call.get_ticket("T1")])

    def test_invalid(self):
        self.assertEqual(self.post({"refund_id": "R1"}).status_code, 422)
        self.assertEqual(self.post({"execute_replay": True}).status_code, 422)
        self.assertFalse(self.portal.method_calls)

    def test_terminal_conflict(self):
        reply = self.ask()
        self.portal.list_refunds.return_value = [self.a, dict(self.b, status="failed")]
        self.portal.get_refund.return_value = dict(self.b, status="succeeded")
        self.assertEqual(self.post(reply).json()["data"]["state"], "manual_handoff")

    def test_only_candidate(self):
        self.portal.list_refunds.return_value = [self.b]
        self.assertEqual(self.post({}).json()["data"]["evidence"]["refund_id"], "R2")

    def test_spoken_reply(self):
        turn = self.ask()["turn"]
        for text in ("记不清了", "不要列表第二项", "列表第3项", "列表第一项还是第二项"):
            out = self.post(dict(turn=turn, text=text)).json()["data"]
            self.assertEqual(out["state"], "ask")
            self.assertEqual(out["turn"], turn)
        self.portal.get_refund.assert_not_called()
        self.portal.list_refunds.return_value = [self.b, self.a]
        out = self.post(dict(turn=turn, text="请帮我查列表里的第二笔")).json()["data"]
        self.assertEqual(out["evidence"]["refund_id"], "R2")

    def test_candidate_confirmation(self):
        with patch.object(app.state, "refund_suggest", return_value=2, create=True):
            turn = self.ask()["turn"]
            suggested = self.post(
                dict(turn=turn, text="从上面数，帮我看看排在后面的那个")
            ).json()["data"]
            self.assertEqual(suggested["state"], "confirm")
            self.assertEqual(suggested["suggested_id"], "R2")
            self.portal.get_refund.assert_not_called()
            self.assertEqual(
                self.post(dict(turn=turn, refund_id="R2")).status_code, 409
            )
            payload = dict(turn=suggested["turn"], confirm=True)
            self.assertEqual(self.post(payload, "T2").status_code, 409)
            self.assertEqual(self.post(dict(payload, refund_id="R1")).status_code, 422)
            self.portal.list_refunds.return_value = [self.b, self.a]
            self.assertEqual(
                self.post(payload).json()["data"]["evidence"]["refund_id"], "R2"
            )
            self.assertEqual(self.post(payload).status_code, 409)
            self.portal.get_refund.assert_called_once_with("R2")

    def test_reject_and_correct(self):
        with patch.object(app.state, "refund_suggest", return_value=1, create=True):
            turn = self.ask()["turn"]
            candidate = self.post(
                dict(turn=turn, text="从上面数，帮我看看排在后面的那个")
            ).json()["data"]
            again = self.post(dict(turn=candidate["turn"], confirm=False)).json()[
                "data"
            ]
            self.assertEqual(again["state"], "ask")
            self.portal.get_refund.assert_not_called()
            self.assertEqual(
                self.post(dict(turn=candidate["turn"], confirm=True)).status_code, 409
            )
            self.assertEqual(
                self.post(dict(turn=again["turn"], refund_id="R2")).json()["data"][
                    "state"
                ],
                "diagnosis",
            )

    def test_model_error(self):
        turn = self.ask()["turn"]
        for value in [0, 3, True, "1", None, TimeoutError()]:
            with patch.object(
                app.state,
                "refund_suggest",
                create=True,
                return_value=value,
                side_effect=value if isinstance(value, Exception) else None,
            ):
                self.assertEqual(
                    self.post(dict(turn=turn, text="那个")).json()["data"]["turn"], turn
                )
        self.portal.get_refund.assert_not_called()

    def test_numeric_confirm(self):
        for text in ("2", "二", "第2个", "帮我查第二笔"):
            reply = self.post(dict(turn=self.ask()["turn"], text=text)).json()["data"]
            self.assertEqual(reply["suggested_id"], "R2")
            self.assertEqual(reply["state"], "confirm")
        self.portal.get_refund.assert_not_called()

    def test_hold_and_simulation(self):
        self.ticket.update(
            ticket_kind="async_refund",
            refund_id="R2",
            async_refund_evidence=dict(
                order=dict(
                    order_no="ORDER-1",
                    reserved_amount_minor=3500,
                    settled_amount_minor=500,
                ),
                refund=dict(
                    self.b, status="unknown", amount_minor=3000, currency="CNY"
                ),
            ),
        )
        result = self.post({}).json()["data"]
        result = self.post(dict(turn=result["turn"], action="hold")).json()["data"]
        self.assertTrue(self.post({}).json()["data"]["hold"])
        for action, balances in (
            ("success", (500, 3500)),
            ("failure", (500, 500)),
            ("timeout", (3500, 500)),
        ):
            result = self.post(dict(turn=result["turn"], action=action)).json()["data"]
            sim = result["simulation"]
            self.assertTrue(sim["passed"])
            self.assertEqual((sim["reserved"], sim["settled"]), balances)
            self.assertTrue(result["hold"])
            self.assertIn("还没有最终结果", result["draft"])
        self.ticket["async_refund_evidence"]["refund"]["status"] = "succeeded"
        refreshed = self.post(dict(turn=result["turn"], action="refresh")).json()[
            "data"
        ]
        self.assertFalse(refreshed["hold"])
        self.assertNotIn("simulation", refreshed)
