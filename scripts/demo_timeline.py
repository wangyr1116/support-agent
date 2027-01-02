"""Merchant-side telemetry for the temporary, single-process refund demo only."""

from contextvars import ContextVar
from functools import wraps
from time import perf_counter_ns
from contextlib import closing


import logging
from collections import deque
from datetime import datetime


class MerchantLogs(logging.Handler):
    """Only retain allowlisted fields. Never store log messages or request bodies."""

    def __init__(self):
        super().__init__()
        self.rows = deque(maxlen=500)

    def emit(self, record):
        from app.observability import current_trace_context

        self.collect(record, current_trace_context())

    def collect(self, record, context):
        event = getattr(record, "event", None)
        rid = getattr(record, "refund_id", None) or context.get("refund_id")
        req = getattr(record, "request_id", None) or context.get("request_id")
        if not rid or not req:
            return
        if record.name == "api_portal.m5_jobs" and event in (
            "job_claimed",
            "job_finished",
        ):
            extra = dict(
                job_id=getattr(record, "job_id", None) or context.get("job_id"),
                status=getattr(record, "job_status", None),
                attempt=getattr(record, "attempt", None),
            )
        elif (
            record.name == "api-portal.http"
            and event == "http_request"
            and getattr(record, "path", None) == f"/api/m5/refunds/{rid}/query"
        ):
            extra = dict(http=record.status_code, duration_ms=record.duration_ms)
        else:
            return
        self.rows.append(
            (
                rid,
                req,
                dict(
                    event=event,
                    at=datetime.fromtimestamp(record.created).isoformat(
                        timespec="milliseconds"
                    ),
                    **extra,
                ),
            )
        )

    def match(self, rid, req):
        with self.lock:
            return [
                data
                for refund, request, data in self.rows
                if refund == rid and request == req
            ]


def install(app, m):
    from app.observability import current_trace_context

    logs = MerchantLogs()
    for name in ("api_portal.m5_jobs", "api-portal.http"):
        logging.getLogger(name).addHandler(logs)
    measurement = ContextVar("channel_call", default=None)
    with closing(m.connect()) as db, db.cursor() as c:
        c.execute("""ALTER TABLE m5_refund_attempts
            ADD COLUMN demo_elapsed_us BIGINT,
            ADD COLUMN demo_request_id VARCHAR(256)""")

    def timed(fn, direction):
        @wraps(fn)
        def call(*args, **kwargs):
            measurement.set(None)
            started = perf_counter_ns()
            result = fn(*args, **kwargs)
            measurement.set(
                (
                    direction,
                    (perf_counter_ns() - started) // 1000,
                    current_trace_context().get("request_id"),
                )
            )
            return result

        return call

    original = m._record_attempt

    @wraps(original)
    def record(cursor, refund_id, **kwargs):
        sample = measurement.get()
        measurement.set(None)
        original(cursor, refund_id, **kwargs)
        if sample and sample[0] == kwargs["direction"]:
            cursor.execute(
                """UPDATE m5_refund_attempts SET demo_elapsed_us=%s,demo_request_id=%s
                WHERE attempt_id=%s AND refund_id=%s""",
                (sample[1], sample[2], cursor.lastrowid, refund_id),
            )

    m._post_with_idempotency = timed(m._post_with_idempotency, "submit")
    m._channel_request = timed(m._channel_request, "query")
    m._record_attempt = record

    @app.get("/lab/timeline/{ticket_id}", include_in_schema=False)
    def timeline(ticket_id: str):
        with closing(m.connect()) as db, db.cursor() as c:
            c.execute(
                """SELECT r.refund_id,r.order_no,r.created_at,r.status
               FROM tickets t JOIN m5_refund_requests r ON t.refund_id=r.refund_id AND t.order_no=r.order_no
               WHERE t.ticket_id=%s AND (t.ticket_kind='async_refund' OR EXISTS (SELECT 1 FROM demo_report_links l WHERE l.ticket=t.ticket_id COLLATE utf8mb4_unicode_ci AND l.active=1))""",
                (ticket_id,),
            )
            row = c.fetchone()
            if not row:
                return {"ok": False}
            rid = row["refund_id"]
            events = [dict(kind="created", at=row["created_at"])]
            c.execute(
                """SELECT job_id,job_type,created_at,updated_at,status,attempts,last_error_code,TIMESTAMPDIFF(SECOND,created_at,CURRENT_TIMESTAMP(6)) age_s
               FROM m5_jobs WHERE aggregate_type='refund' AND aggregate_id=%s ORDER BY id DESC LIMIT 40""",
                (rid,),
            )
            for job in c.fetchall():
                common = dict(job_id=job["job_id"], job_type=job["job_type"])
                events.append(dict(kind="queued", at=job["created_at"], current=job["status"], age_s=job["age_s"], **common))
                if job["status"] in ("succeeded", "dead", "retry"):
                    events.append(
                        dict(
                            kind="job",
                            at=job["updated_at"],
                            status=job["status"],
                            attempts=job["attempts"],
                            error=job["last_error_code"],
                            **common,
                        )
                    )
            c.execute(
                """SELECT direction,http_status,created_at AS at,error_code,demo_elapsed_us AS elapsed_us,demo_request_id AS request_id
                FROM m5_refund_attempts WHERE refund_id=%s ORDER BY attempt_id DESC LIMIT 40""",
                (rid,),
            )
            events.extend(dict(kind="call", **a) for a in c.fetchall())
            c.execute(
                """SELECT from_status,to_status,source,created_at AS at FROM m5_refund_state_events
                WHERE refund_id=%s ORDER BY event_id DESC LIMIT 40""",
                (rid,),
            )
            events.extend(dict(kind="state", **e) for e in c.fetchall())
            events.sort(key=lambda e: e["at"])
            from collections import Counter

            counts = Counter(e.get("request_id") for e in events if e["kind"] == "call")
            for event in events:
                if event["kind"] == "call":
                    req = event.get("request_id")
                    event["logs"] = (
                        logs.match(rid, req) if req and counts[req] == 1 else []
                    )

                event["since_ms"] = round(
                    (event["at"] - row["created_at"]).total_seconds() * 1000, 1
                )
            return {"ok": True, "data": dict(**row, events=events)}
