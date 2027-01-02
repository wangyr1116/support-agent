from unittest import TestCase

from scripts.demo_investigation import assess_runtime


class RecoveryEvidence(TestCase):
    def setUp(self):
        self.obs = dict(job=dict(status="pending", attempts=0, age=10, due=True),
                        alive=False, heartbeat_age_ms=2000, calls=[], delivery=[], others_due=0)

    def test_due_stopped(self):
        self.assertTrue(assess_runtime(self.obs)["recover"])

    def test_worker_state(self):
        for state in (True, None):
            self.assertFalse(assess_runtime(dict(self.obs, alive=state))["recover"])

    def test_missing_or_recent_heartbeat(self):
        for age in (None, 500):
            self.assertFalse(assess_runtime(dict(self.obs, heartbeat_age_ms=age))["recover"])

    def test_scheduling(self):
        for changes in (dict(due=False), dict(attempts=1), dict(status="running")):
            obs = dict(self.obs, job=dict(self.obs["job"], **changes))
            self.assertFalse(assess_runtime(obs)["recover"])

    def test_channel_evidence_overrides_queue(self):
        self.obs["calls"] = [dict(direction="submit", http_status=504)]
        self.assertFalse(assess_runtime(self.obs)["recover"])

    def test_unattempted_and_retried_webhook(self):
        self.obs["calls"] = [dict(direction="submit", http_status=202)]
        for count, expected in ((0, "投递次数为 0"), (1, "等待重试")):
            self.obs["delivery"] = [dict(status="pending", attempts=count)]
            self.assertIn(expected, "".join(assess_runtime(self.obs)["notes"]))

    def test_model_input_is_limited_to_observations(self):
        from unittest.mock import patch
        from scripts import demo_investigation as demo
        self.obs.update(refund_id="private", case="private", notes=["private"])
        self.obs["job"]["job_id"] = "private"
        with patch.object(demo, "report_json", return_value={"point":"uncertain"}) as model:
            self.assertEqual(demo.diagnose_runtime(self.obs), "uncertain")
            self.assertNotIn("private", str(model.call_args.args[1]))
        self.assertEqual(assess_runtime(self.obs)["point"], "worker_stopped")
