"""Only import inside the temporary Portal/MySQL sandbox."""

import sys
import uuid
from pathlib import Path


def exercise(mode, portal):
    from app import m5_async_refunds as m
    from app.m5_jobs import process_one

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "api-portal/scripts"))
    from verify_channel_delivery import configure, deliver_one, serve, sql

    if not __debug__:
        raise RuntimeError("checks disabled")
    order = "TEST-" + uuid.uuid4().hex[:12]
    key = uuid.uuid4().hex
    with serve(m.channel_app) as channel:
        m.CHANNEL_BASE_URL = channel
        if mode == "boundary":
            from verify_refund_boundary import check
            return check(m, portal, sql)
        configure(
            key,
            outcome={"failure": "failure", "timeout": "hold", "waiting": "hold"}.get(
                mode, "success"
            ),
            response="504" if mode != "control" else "normal",
        )
        m.seed_order(order, 10000)
        refund, _ = m.create_refund(
            order_no=order, amount_minor=3000, currency="CNY", idempotency_key=key
        )
        rid = refund["refund_id"]
        job = process_one(worker_id="isolated-submit")
        assert job["status"] == "succeeded" and job["aggregate_id"] == rid
        initial = m.get_refund(rid)["status"]
        code = sql(
            "SELECT http_status FROM m5_refund_attempts WHERE refund_id=%s AND direction='submit'",
            (rid,),
        )["http_status"]
        assert (code, initial) == (
            (202, "processing") if mode == "control" else (504, "unknown")
        )
        steps = [
            "Worker 领取并提交测试退款",
            f"渠道返回 HTTP {code}，"
            + ("门户等待处理结果" if code == 202 else "门户暂时无法确认结果"),
        ]
        if mode in ("original", "waiting"):
            return rid
        count = m.settle_channel_batch(0)
        if mode == "timeout":
            assert count == 0
            final = m.query_refund_with_channel(rid)["status"]
            assert final in ("processing", "unknown")
            assert not sql("SELECT 1 FROM m5_channel_outbox WHERE refund_id=%s", (rid,))
            steps.append("主动查单仍无终态，未产生终态回调")
        else:
            assert count == 1
            if mode == "query_success":
                assert m.query_refund_with_channel(rid)["status"] == "succeeded"
                before = m.get_order(order)
                assert (
                    before["reserved_amount_minor"],
                    before["settled_amount_minor"],
                ) == (0, 3000)
                steps.append("主动查单确认成功，30 元预占已转为已退款")
            assert deliver_one(portal + "/api/m5/webhooks/payment", m.WEBHOOK_SECRET)
            final = "failed" if mode == "failure" else "succeeded"
            assert m.get_refund(rid)["status"] == final
            assert (
                sql(
                    "SELECT COUNT(*) AS n FROM m5_webhook_events WHERE refund_id=%s",
                    (rid,),
                )["n"]
                == 1
            )
            assert (
                sql("SELECT status FROM m5_channel_outbox WHERE refund_id=%s", (rid,))[
                    "status"
                ]
                == "sent"
            )
            steps.append("渠道结算并投递签名 Webhook，门户已记录一次回调")
        if mode == "query_success":
            steps.append("迟到回调已处理，累计退款仍为 30 元")
        wallet = m.get_order(order)
        reserved, settled = (
            wallet["reserved_amount_minor"],
            wallet["settled_amount_minor"],
        )
        assert (reserved, settled) == {
            "control": (0, 3000),
            "query_success": (0, 3000),
            "success": (0, 3000),
            "failure": (0, 0),
            "timeout": (3000, 0),
        }[mode]
        return dict(
            mode=mode,
            order=order,
            steps=steps,
            final=final,
            reserved=reserved,
            settled=settled,
        )
