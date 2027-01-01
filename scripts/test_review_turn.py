from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from fastapi import HTTPException
from scripts import review_turn as r


class Reviews(TestCase):
    def setUp(self):
        self.now = dict(
            evidence=dict(
                order_no="private-order", refund_id="private-id", status="unknown"
            )
        )
        rid = r.remember("a", "turn", self.now, dict(trace=["jobs"], missing=[]))
        self.body = SimpleNamespace(review_id=rid, turn="turn", question="check")

    def run_case(self, tool, ticket="a"):
        with patch.object(r, "call_tool", return_value=tool) as model:
            out = r.investigate_turn(
                ticket,
                self.body,
                self.now,
                lambda *_: self.now,
                lambda *_: [],
                lambda *_: dict(jobs=[], attempts=[], scope=None),
            )
            self.assertNotIn("private", model.call_args.args[0])
            return out

    def test_binding(self):
        with self.assertRaises(HTTPException):
            self.run_case("jobs", "b")
        self.now["evidence"]["status"] = "succeeded"
        with self.assertRaises(HTTPException):
            self.run_case("jobs")

    def test_missing(self):
        for k in r.TOOLS.keys() - {"clarify"}:
            self.assertEqual(self.run_case(k)["review"], "insufficient")
        self.assertEqual(len(r.sessions[self.body.review_id][-1]), 3)

    def test_wrong_evidence(self):
        only_submit = dict(
            timeline=[dict(kind="call", direction="submit", at="2027-01-01T09:00:00")]
        )
        self.assertIsNone(r.verify("logs", only_submit, "unknown", "几点查单的？"))
        self.assertTrue(r.verify("logs", only_submit, "unknown", "几点提交的？"))
        timeout = dict(attempts=[dict(direction="submit", http_status=504)])
        for q in ["CPU是不是过高？", "其他退款呢？", "是否收到回调？", "几点提交的？"]:
            self.assertIsNone(r.verify("channel", timeout, "unknown", q))

    def test_no_write(self):
        self.assertEqual(self.run_case("cancel"), {"review": "clarify"})

    def test_success(self):
        self.assertTrue(
            r.verify(
                "jobs",
                dict(
                    jobs=[
                        dict(job_type="submit_refund", status="succeeded", attempts=1)
                    ]
                ),
                "unknown",
                "",
            )
        )


class ReviewEndpoint(TestCase):
    def test_conversation(self):
        import os, json
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from scripts import demo_investigation as demo

        app = FastAPI()
        app.post("/api/m3/tickets/{ticket_id}/inspect")(demo.inspect)
        client = TestClient(app)
        url = "/api/m3/tickets/a/inspect"
        now = dict(
            evidence=dict(
                order_no="order-secret", refund_id="refund-secret", status="succeeded"
            ),
            snapshot=dict(
                job_rows=[], channel_rows=[dict(direction="submit", http_status=504)]
            ),
        )
        turn = "a" * 32
        with (
            patch.dict(os.environ, LAB_QUERY_TICKET="a", LAB_PLANNER="ark"),
            patch.object(demo, "bound", return_value=now),
            patch.object(
                demo, "probe", return_value=dict(trace=["channel"], missing=[])
            ),
            patch.object(
                r, "call_tool", side_effect=["channel", "logs", "clarify"]
            ) as model,
            patch.object(demo, "timeline", return_value=[]),
        ):
            first = client.post(url, json=dict(turn=turn, deep=True)).json()["data"]

            def ask(q):
                return client.post(
                    url, json=dict(turn=turn, question=q, review_id=first["review_id"])
                )

            self.assertEqual(ask("为什么超时").json()["data"]["review"], "verified")
            self.assertEqual(ask("那是几点").json()["data"]["review"], "insufficient")
            context = json.loads(model.call_args.args[0].split("数据。")[1])
            self.assertEqual(context[1][0]["question"], "为什么超时")
            self.assertNotIn("secret", repr(context))
            self.assertEqual(ask("那个呢").json()["data"]["review"], "clarify")
            self.assertEqual(ask("取消退款").status_code, 400)
            self.assertEqual(model.call_count, 3)
