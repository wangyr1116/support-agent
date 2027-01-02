"""Use only against a private, disposable loopback demo."""
import sys
import time
from uuid import uuid4
from urllib.parse import urlsplit
import requests


def check(portal, port, live=False):
    support = "http://127.0.0.1:"+str(int(port))
    assert urlsplit(portal).hostname=="127.0.0.1"
    client = requests.Session()
    client.trust_env = False

    def call(path, data=None, reject=False):
        host = support if path.startswith("/api/m3/") else portal
        response = client.request("POST" if data is not None else "GET", host+path, json=data,
                                  headers={"Origin":host},timeout=110,allow_redirects=False)
        if reject:
            assert response.status_code in (403,409,429), (path,response.status_code)
            return
        assert response.ok, (path,response.status_code,response.text[:160])
        return response.json()

    def create():
        order = call("/lab/checkout",dict(request=str(uuid4()),amount=15000,integrated=True))["order_no"]
        call("/lab/checkout/"+order,dict(action="pay"))
        return order

    def refund(order, mode, amount=3000):
        call("/lab/settings",dict(target=mode))
        rid = call("/lab/orders/"+order+"/refund",dict(request=str(uuid4()),amount=amount))["refund_id"]
        for _ in range(100):
            row=call("/lab/refunds/"+rid+"/progress")
            if row["attention"] or row["status"]=="succeeded":
                return rid
            time.sleep(.1)
        raise AssertionError("waiting for refund")

    def report(**fields):
        return call("/api/tickets",dict(description="有一笔30元退款，客户说没收到。",
                    submission_key=str(uuid4()),**fields))["data"]["ticket_id"]

    for mode in (["submit_timeout"] if live else ["queue","submit_timeout","delivery_fail","callback","scheduled"]):
        order = create()
        old = refund(order,"off")
        rid = refund(order,mode)
        ticket = report()
        path = "/api/m3/tickets/"+ticket
        dialog = "/lab/dialog/"+ticket

        def follow(previous=None, **reply):
            if previous:
                reply["turn"]=previous["turn"]
            return call(path+"/followup",reply)["data"]

        assert follow()["state"]=="manual_handoff"
        call(path+"/dialog",dict(kind="reply",text="请提供订单号。",version=0))
        call(dialog,dict(kind="supplement",order=order,text="同一笔订单退过两次。",version=call(dialog)["version"]))
        ask = follow()
        assert ask["evidence"]["candidates"]==[rid,old],ask
        call(path+"/inspect",dict(turn=ask["turn"],deep=True),True)
        wrong = follow(ask, text="最早那笔")
        assert wrong["state"]=="confirm" and wrong["suggested_id"]==old
        back = follow(wrong,confirm=False)
        assert back["state"]=="ask"
        first = follow(back,refund_id=old)
        before = follow(first,confirm=True)
        assert before["snapshot"] and before["evidence"]["refund_id"]==old
        again = follow(before,reselect=True)
        call(path+"/inspect",dict(turn=before["turn"],deep=True),True)
        candidate = follow(again,text="最新那笔")
        call(dialog,dict(kind="supplement",text="没错，是最近这笔。",version=call(dialog)["version"]))
        call(path+"/followup",dict(turn=candidate["turn"],confirm=True),True)
        correct = follow(follow(),text="最新那笔")
        match = follow(correct,confirm=True)
        assert match["evidence"]["refund_id"]==rid and match["snapshot"]
        assert follow()["evidence"]==match["evidence"]
        assert call("/lab/refunds/"+rid+"/escalate",{})["ticket_id"]==ticket
        trans = next(t for t in call("/lab/transactions") if t["order_no"]==order)
        assert len(trans["refunds"]) == 2 and trans["refunds"][0]["ticket_id"] == ticket
        if not live:
            call(dialog,dict(kind="comment",text="请再核实一下这笔。",version=call(dialog)["version"]))
            call(path+"/dialog",dict(kind="reply",text="正在核对",version=call(dialog)["version"]))
            assert follow()["evidence"] == match["evidence"]
            assert call(path+"/inspect",dict(turn=match["turn"]))["data"]["timeline"]
            call(dialog,dict(kind="supplement",text="不是这笔，请重新核对。",version=call(dialog)["version"]))
            call(path+"/inspect",dict(turn=match["turn"],deep=True),True)
            ask=follow()
            assert ask["state"]=="ask"
            match=follow(follow(ask,text="尾号"+rid[-6:]),confirm=True)
            assert match["evidence"]["refund_id"]==rid
        turn = match["turn"]
        call(path+"/release-job",dict(turn=turn,confirmed=True),True)
        result = call(path+"/inspect",dict(turn=turn,deep=True))["data"]
        runtime = result["runtime"]
        assert runtime["point"]==dict(queue="worker_stopped",submit_timeout="submit_timeout",
            delivery_fail="retry_notice",callback="unsent_notice",scheduled="not_due")[mode],runtime
        if live:
            print("live",runtime.get("candidate"),result["routes"],flush=True)
            assert runtime.get("candidate") not in (None,"unavailable")
        assert call(path+"/inspect",dict(turn=turn))["data"]["timeline"]
        if mode=="scheduled":
            call(path+"/release-job",dict(turn=turn,confirmed=True),True)
            print(mode,"not released",flush=True)
            continue
        op = path+("/release-job" if mode=="queue" else "/check-channel")
        call(op,dict(turn=turn,confirmed=True))
        call(op,dict(turn=turn,confirmed=True),True)
        final=follow(match,action="refresh")
        assert final["evidence"]["status"]=="succeeded" and call(dialog)["balanced"]
        call(path+"/dialog",dict(kind="result",text="已核对退款成功",turn=final["turn"],version=call(dialog)["version"]))
        if not live:
            call(dialog,dict(kind="comment",text="收到，我核对一下。",version=call(dialog)["version"]))
            assert call(dialog)["status"]=="pending_user_verification"
        call("/api/tickets/"+ticket+"/verification",dict(result="confirmed"))
        state = call(dialog)
        assert state["status"]=="resolved" and len(state["messages"])==(4 if live else 8) and state["ticket_kind"]=="user_report"
        print(mode,"closed",ticket,flush=True)

    other = create()
    conflict = report(order_no=other,refund_id=rid)
    assert call("/api/m3/tickets/"+conflict+"/followup",{})["data"]["state"]=="manual_handoff"
    print("cross order refused")


if __name__ == "__main__":
    check(sys.argv[1],sys.argv[2],"--live" in sys.argv)
