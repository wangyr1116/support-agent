"""Run against a disposable demo. Pass the printed merchant URL as argument."""
import sys
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit
from uuid import uuid4

import requests


def exercise(merchant_url):
    host = urlsplit(merchant_url)
    if host.hostname != "127.0.0.1" or host.scheme != "http" or not host.port:
        raise ValueError("Use the temporary loopback demo URL")
    base = f"http://127.0.0.1:{host.port}"

    def call(path, body=None, expected=200):
        with requests.Session() as client:
            client.trust_env = False
            res = client.request("GET" if body is None else "POST", base+path,
                                 headers={"Origin":base}, json=body, timeout=5,
                                 allow_redirects=False)
        assert res.status_code == expected, (path, res.status_code)
        return res.json()

    def duplicate(path, action):
        with ThreadPoolExecutor(2) as pool:
            first, second = pool.map(lambda _: call(path, {"action":action}), range(2))
        assert first == second
        return first

    for outcome in ("paid", "timeout", "rejected"):
        payload = {"amount":3000, "request":str(uuid4()), "outcome":outcome}
        order = call("/lab/checkout", payload)["order_no"]
        assert order == call("/lab/checkout", payload)["order_no"]
        call("/lab/checkout", dict(payload, amount=100), 409)
        path = "/lab/checkout/" + order
        row = duplicate(path, "pay")
        assert row["state"] == outcome
        if outcome == "paid":
            assert not row["incident"]
            call(path, {"action":"escalate"}, 409)
        else:
            assert row["incident"] and not row["ticket_id"]
            assert not any(t["order_no"] == order for t in call("/api/tickets")["data"])
            ticket = duplicate(path, "escalate")["ticket_id"]
            assert ticket and [t["ticket_id"] for t in call("/api/tickets")["data"]
                               if t["order_no"] == order] == [ticket]
            if outcome == "timeout":
                assert duplicate(path, "check")["state"] == "paid"
        if outcome != "rejected":
            assert call("/api/sandbox/orders/"+order)["data"]["total_amount_minor"] == 3000
        print(outcome, "OK")


if __name__ == "__main__":
    exercise(sys.argv[1])
