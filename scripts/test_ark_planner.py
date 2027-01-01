import unittest
from .ark_planner import decode, RouteError


def reply(name="channel", args="{}"):
    return {
        "choices": [
            {
                "finish_reason": "tool_calls",
                "message": {
                    "content": None,
                    "tool_calls": [
                        {
                            "type": "function",
                            "function": {"name": name, "arguments": args},
                        }
                    ],
                },
            }
        ]
    }


class ArkChecks(unittest.TestCase):
    def test_empty_content_valid_call(self):
        self.assertEqual(decode(reply(), ["channel"]), "channel")

    def test_disallowed(self):
        for name in ("refund", "logs", "check_channel"):
            with self.assertRaises(RouteError):
                decode(reply(name), ["channel"])

    def test_no_external_ids(self):
        with self.assertRaises(RouteError):
            decode(reply(args='{"refund_id":"other"}'), ["channel"])

    def test_many(self):
        r = reply()
        r["choices"][0]["message"]["tool_calls"] *= 2
        with self.assertRaises(RouteError):
            decode(r, ["channel"])

    def test_blank(self):
        with self.assertRaisesRegex(RouteError, "no_final_answer"):
            decode({"choices": [{"message": {}}]}, ["channel"])
