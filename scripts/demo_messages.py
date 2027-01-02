"""Merchant/support conversation for the disposable loopback demo."""
import json
import os
import re
from contextlib import closing
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field


class Message(BaseModel):
    version: int = Field(ge=0)
    revision: int = 0
    text: str = Field(min_length=1, max_length=1200)
    kind: Literal["reply", "result", "supplement", "comment"]
    order: str = Field(default="", max_length=64)
    turn: str = Field(default="", max_length=128)


def check(condition, reason="工单有更新，请查看最新消息"):
    if not condition:
        raise HTTPException(409, reason)


def install_portal(app, secret, origin):
    from app.db import connect

    with closing(connect()) as db, db.cursor() as c:
        c.execute("""CREATE TABLE demo_messages (
            id BIGINT PRIMARY KEY AUTO_INCREMENT, ticket VARCHAR(128) NOT NULL,
            kind VARCHAR(16) NOT NULL, body TEXT NOT NULL,
            sent_at DATETIME DEFAULT CURRENT_TIMESTAMP, INDEX(ticket,id)
        ) CHARACTER SET utf8mb4""")
        db.commit()

    @app.middleware("http")
    async def announce(request: Request, call_next):
        response = await call_next(request)
        if request.url.path == "/api/tickets":
            response.headers["X-Demo-Conversation"] = "1"
        return response

    def load(c, ticket, lock=False):
        c.execute("""SELECT status,order_no,ticket_kind,refund_id FROM tickets
                     WHERE ticket_id=%s""" + (" FOR UPDATE" if lock else ""), (ticket,))
        row = c.fetchone()
        if not row or row["ticket_kind"] not in ("async_refund", "user_report", "payment"):
            raise HTTPException(404, "工单不存在")
        c.execute("""SELECT id,kind,body,sent_at FROM demo_messages
                     WHERE ticket=%s ORDER BY id""", (ticket,))
        messages = list(c.fetchall())
        if row["ticket_kind"] == "payment":
            c.execute("""SELECT order_no,amount,incident,state,outcome FROM demo_checkout
                         WHERE ticket_id=%s AND order_no=%s""", (ticket,row["order_no"]))
            row["payment"] = c.fetchone()
            check(row["payment"], "付款记录不匹配")
        if row["ticket_kind"] in ("async_refund","user_report") and (row["order_no"] or "").startswith("PAY-"):
            c.execute("""SELECT w.reserved_amount_minor reserved,w.settled_amount_minor settled,
                  SUM(IF(r.status IN ('pending','processing','unknown'),r.amount_minor,0)) held,
                  SUM(IF(r.status='succeeded',r.amount_minor,0)) paid,
                  MAX(IF(r.refund_id=%s,r.status,NULL)) state
                  FROM m5_wallet_orders w JOIN m5_refund_requests r ON w.order_no=r.order_no
                  WHERE w.order_no=%s GROUP BY w.reserved_amount_minor,w.settled_amount_minor""",
                  (row["refund_id"],row["order_no"]))
            totals = c.fetchone()
            row["refund_status"] = totals["state"] if totals else None
            if row["ticket_kind"] == "user_report":
                c.execute("SELECT revision,active FROM demo_report_links WHERE ticket=%s",(ticket,))
                link = c.fetchone()
                row["binding_revision"] = link["revision"] if link and link["active"] else None
            row["balanced"] = bool(totals and totals["state"] in ("succeeded","failed")
                                   and totals["reserved"] == totals["held"]
                                   and totals["settled"] == totals["paid"])
        return dict(row, messages=messages, supports_comments=True, version=messages[-1]["id"] if messages else 0)

    @app.get("/lab/dialog/{ticket}")
    def read(ticket: str):
        with closing(connect()) as db, db.cursor() as c:
            return load(c, ticket)

    @app.post("/lab/dialog/{ticket}")
    def post(ticket: str, msg: Message, request: Request):
        agent = request.headers.get("x-demo-support") == secret
        if (msg.kind in ("reply","result")) != agent or (
            not agent and request.headers.get("origin") != origin
        ):
            raise HTTPException(403, "操作来源不符")
        text = msg.text.strip()
        check(text, "请填写消息")
        with closing(connect()) as db, db.cursor() as c:
            row = load(c, ticket, True)
            check(row["version"] == msg.version and row["status"] != "resolved")
            if agent:
                check(row["status"] != "pending_user_verification", "请等待商家确认")
            if msg.kind == "comment":
                check(not msg.order, "请通过补充信息提交订单号")
            if not agent and msg.order:
                check(not row["order_no"] and row["ticket_kind"] == "user_report")
                check(re.fullmatch(r"[A-Za-z0-9_-]+", msg.order), "订单号格式不正确")
                table = "m5_wallet_orders" if msg.order.startswith("PAY-") else "sandbox_orders"
                c.execute(f"SELECT order_no FROM {table} WHERE order_no=%s", (msg.order,))
                order = c.fetchone()
                check(order and order["order_no"] == msg.order, "未找到订单，请核对订单号")
                c.execute("UPDATE tickets SET order_no=%s WHERE ticket_id=%s", (msg.order, ticket))
                c.execute("""INSERT IGNORE INTO ticket_evidence_links
                    (ticket_id,evidence_type,evidence_ref,source,discovered_by)
                    VALUES(%s,'order',%s,'user_provided','portal')""", (ticket,msg.order))
                text += "（补充订单号 " + msg.order + "）"
            if row["ticket_kind"]=="user_report" and (row["order_no"] or "").startswith("PAY-"):
                c.execute("SELECT original,revision,active FROM demo_report_links WHERE ticket=%s",(ticket,))
                link = c.fetchone()
                if msg.kind == "supplement" and link and link["active"]:
                    c.execute("UPDATE demo_report_links SET active=0,revision=revision+1 WHERE ticket=%s",(ticket,))
                    c.execute("UPDATE tickets SET refund_id=%s WHERE ticket_id=%s",(link["original"],ticket))
                if msg.kind == "result":
                    check(link and link["active"] and link["revision"] == msg.revision, "请重新确认退款")
            status = row["status"] if msg.kind == "comment" else "investigating"
            if msg.kind == "result" and row["ticket_kind"] == "payment":
                check(row["payment"]["state"] in ("paid","rejected"), "付款结果待确认")
                status = "pending_user_verification"
            elif msg.kind == "result":
                check(row.get("balanced", True), "请核实退款终态、订单预占和已退金额")
                table = "m5_refund_requests" if row["ticket_kind"] == "async_refund" or (row["order_no"] or "").startswith("PAY-") else "refund_requests"
                c.execute(f"SELECT status FROM {table} WHERE order_no=%s AND refund_id=%s",
                          (row["order_no"], msg.turn))
                refund = c.fetchone()
                check((not row["refund_id"] or row["refund_id"] == msg.turn)
                      and refund and refund["status"] in ("succeeded", "failed"),
                      "请先核实原退款结果")
                status = "pending_user_verification"
            c.execute("INSERT INTO demo_messages(ticket,kind,body) VALUES(%s,%s,%s)",
                      (ticket, msg.kind, text))
            c.execute("UPDATE tickets SET status=%s WHERE ticket_id=%s", (status, ticket))
            db.commit()
            return {"sent": True}


def install_support(app):
    import requests
    import m2_store

    def forward(ticket, payload=None):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", ticket):
            raise HTTPException(400, "工单编号无效")
        url = os.environ["PORTAL_BASE_URL"] + "/lab/dialog/" + ticket
        with requests.Session() as client:
            client.trust_env = False
            r = client.request("GET" if payload is None else "POST", url, json=payload,
                               headers={"X-Demo-Support": os.environ["DEMO_DIALOG_TOKEN"]},
                               timeout=4, allow_redirects=False)
        if not r.ok:
            raise HTTPException(r.status_code, r.json().get("detail", "消息发送失败"))
        return r.json()

    @app.get("/api/m3/tickets/{ticket}/dialog")
    def read(ticket: str):
        return forward(ticket)

    @app.post("/api/m3/tickets/{ticket}/dialog")
    def post(ticket: str, msg: Message):
        check(msg.kind in ("reply","result"))
        body = msg.model_dump()
        if msg.kind == "result" and forward(ticket)["ticket_kind"] != "payment":
            with m2_store.db() as db:
                check(db.execute("SELECT 1 FROM sqlite_master WHERE name='refund_followups'").fetchone())
                row = db.execute("""SELECT result FROM refund_followups
                  WHERE ticket=? AND turn=? AND created>unixepoch()-1800
                  AND NOT EXISTS (SELECT 1 FROM refund_followups WHERE parent=?)""",
                  (ticket, msg.turn, msg.turn)).fetchone()
            check(row, "请重新查询这笔退款")
            result = json.loads(row[0])
            evidence = result["evidence"]
            check(result["state"] == "diagnosis" and evidence.get("status") in ("succeeded","failed"),
                  "退款结果待核实")
            body["turn"] = evidence["refund_id"]
            body["revision"] = evidence.get("revision",0)
        return forward(ticket, body)
