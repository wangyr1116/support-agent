"""Exercise a fresh local sandbox with no active plans or real model calls."""
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit
from uuid import uuid4

import requests


def exercise(merchant_url, support_port=18746):
    loc = urlsplit(merchant_url)
    if loc.hostname != "127.0.0.1" or loc.scheme != "http" or not loc.port:
        raise ValueError("Expected local merchant URL")
    portal = f"http://127.0.0.1:{loc.port}"
    support = f"http://127.0.0.1:{int(support_port)}"

    def call(path, data=None, host=portal):
        with requests.Session() as session:
            session.trust_env = False
            res = session.request("GET" if data is None else "POST", host+path,
                                  headers={"Origin": host}, json=data,
                                  timeout=15, allow_redirects=False)
            assert res.status_code in (200,201), (path, res.status_code)
            if path == "/api/m3/tickets":
                assert res.headers.get("X-Investigation") == "rules", "Use rules mode"
            return res.json()

    def rejected(path, body):
        with requests.Session() as client:
            client.trust_env = False
            res = client.post(support+path, json=body, headers={"Origin":support}, timeout=15)
            assert res.status_code in (403,409,429), (path,res.status_code)

    def twice(path, body):
        with ThreadPoolExecutor(2) as pool:
            a, b = pool.map(lambda _: call(path, body), range(2))
        assert a == b
        return a

    def new_order():
        return call("/lab/checkout", dict(amount=10000, request=str(uuid4()),
                                          integrated=True))["order_no"]

    def arm(target):
        assert call("/lab/settings", dict(target=target))["target"] == target

    call("/api/m3/tickets", host=support)
    assert call("/lab/settings")["target"] == "off"
    order = new_order()
    arm("pay_timeout")
    path = "/lab/checkout/"+order
    assert twice(path, {"action":"pay"})["state"] == "timeout"
    assert call("/lab/settings")["target"] == "off"
    assert call(path, {"action":"check"})["state"] == "paid"
    arm("pay_reject")
    assert call(path, {"action":"pay"})["state"] == "paid"
    assert call("/lab/settings")["target"] == "pay_reject"
    arm("off")
    print("payment, one-shot, replay and cancellation OK")

    for mode, expected in (("off","succeeded"), ("queue","pending"),
                           ("callback","processing"), ("submit_timeout","unknown")):
        order = new_order()
        assert call("/lab/checkout/"+order, {"action":"pay"})["state"] == "paid"
        body = dict(amount=3000, request=str(uuid4()))
        path = "/lab/orders/"+order+"/refund"
        arm(mode)
        rid = twice(path, body)["refund_id"]
        assert call("/lab/settings")["target"] == "off"
        progress = "/lab/refunds/"+rid+"/progress"
        for _ in range(60):
            state = call(progress)
            assert not state["ticket_id"]
            if state["attention"] or state["status"] == "succeeded":
                break
            time.sleep(.15)
        assert state["attention"] == (mode != "off")
        row = next(t for t in call("/lab/transactions") if t["order_no"] == order)
        assert len(row["refunds"]) == 1 and row["reserved"] + row["settled"] == 3000
        refund = row["refunds"][0]
        assert refund["status"] == expected and refund["refund_id"] == rid
        tid = refund["ticket_id"]
        if mode == "off":
            assert not tid and row["settled"] == 3000
            data = call("/api/tickets",dict(order_no=order,description="请核对退款进度",
                                             submission_key=str(uuid4())))["data"]
            result = call("/api/m3/tickets/"+data["ticket_id"]+"/followup",{},support)["data"]
            assert result["state"] == "ask" and result["evidence"]["candidates"] == [rid]
            url = "/api/m3/tickets/"+data["ticket_id"]+"/followup"
            candidate = call(url, dict(turn=result["turn"],refund_id=rid), support)["data"]
            assert candidate["state"] == "confirm"
            result = call(url, dict(turn=candidate["turn"],confirm=True),support)["data"]
            assert result["evidence"]["refund_id"] == rid and result["snapshot"]
        else:
            assert row["reserved"] == 3000
            assert not tid
            tid = twice("/lab/refunds/"+rid+"/escalate", {})["ticket_id"]
            path = "/api/m3/tickets/"+tid
            current = call(path+"/followup", {}, support)["data"]
            if mode=="queue":
                rejected(path+"/release-job",dict(turn=current["turn"],confirmed=True))
            result = call(path+"/inspect", dict(deep=True, turn=current["turn"]),support)["data"]
            assert result["runtime"]["recover"] == (mode=="queue"), result["runtime"]
            print(mode,result["runtime"]["notes"])
            assert mode not in result["answer"]
            if mode == "queue":
                assert "jobs" in result["trace"] and not result["attempts"]
            else:
                code = 504 if mode=="submit_timeout" else 202
                assert any(a["http_status"] == code for a in result["attempts"])
            turn = current["turn"]
            action = path+("/release-job" if mode == "queue" else "/check-channel")
            rejected(action, dict(turn=turn,confirmed=False))
            rejected(path+"/dialog",dict(version=0,kind="result",text="已处理",turn=turn))
            rejected(path+("/check-channel" if mode == "queue" else "/release-job"),
                     dict(turn=turn,confirmed=True))
            call(action,dict(turn=turn,confirmed=True),support)
            rejected(action,dict(turn=turn,confirmed=True))
            fresh = call(path+"/followup",dict(turn=turn,action="refresh"),support)["data"]
            assert fresh["evidence"]["status"] == "succeeded"
            assert call(path+"/dialog",host=support)["balanced"]
            assert sum(a["direction"]=="submit" for a in fresh["snapshot"]["channel_rows"]) == 1
            call(path+"/dialog",dict(version=0,kind="result",text="退款已核实",turn=fresh["turn"]),support)
            assert call("/lab/dialog/"+tid)["status"] == "pending_user_verification"
            call("/api/tickets/"+tid+"/verification",dict(result="confirmed"))
            assert call("/lab/dialog/"+tid)["status"] == "resolved"
            row = next(t for t in call("/lab/transactions") if t["order_no"] == order)
            assert row["settled"] == 3000 and not row["reserved"]
            assert rid not in call("/lab/settings")["paused"]
            assert call("/api/m5/refunds/"+rid)["data"]["status"] == "succeeded"
        print(mode, "OK")


if __name__ == "__main__":
    exercise(*sys.argv[1:])
