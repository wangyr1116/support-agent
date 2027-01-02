"""Loopback practice UI. Uses synthetic tickets only."""

import os
import sys
from pathlib import Path

import uvicorn
from fastapi.responses import JSONResponse

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))


def main():
    port = int(os.environ.get("DEMO_SUPPORT_PORT", "18746"))
    import m2_store
    from api import app
    import refund_followup
    from demo_report import resolve
    refund_followup.report_resolver = resolve

    from demo_investigation import inspect, check_channel, ticket_actions, release_job

    from case_plans import api_action, list_api, refund_plans

    from action_registry import refund_options

    app.state.business_actions = refund_options
    app.state.ticket_actions = ticket_actions
    app.state.refund_plans = refund_plans
    app.get("/api/m3/examples")(list_api)
    app.post("/api/m3/tickets/{ticket_id}/api-check")(api_action)

    app.post("/api/m3/tickets/{ticket_id}/inspect")(inspect)
    app.post("/api/m3/tickets/{ticket_id}/check-channel")(check_channel)
    app.post("/api/m3/tickets/{ticket_id}/release-job")(release_job)
    from demo_messages import install_support
    install_support(app)
    m2_store.init_db()
    from candidate_router import recommend
    from ark_planner import report_json
    model = report_json if os.getenv("LAB_PLANNER") == "ark" else None
    app.state.report_suggest = lambda text, rows: recommend(text, rows, model)
    app.state.refund_suggest = lambda text, n: None

    @app.middleware("http")
    async def demo_only(request, call_next):
        path = request.url.path
        if request.headers.get("host") != f"127.0.0.1:{port}":
            return JSONResponse({}, 403)
        if request.method == "GET" and (
            path in ("/m3", "/api/m3/tickets", "/api/m3/examples")
            or path.endswith(("/runs", "/dialog"))
        ):
            response = await call_next(request)
            if path == "/api/m3/tickets":
                response.headers["X-Investigation"] = "agent" if os.getenv("LAB_PLANNER") == "ark" else "rules"
            return response
        if (
            request.method == "POST"
            and path.startswith("/api/m3/tickets/")
            and path.endswith(("/followup", "/inspect", "/check-channel", "/release-job", "/api-check", "/dialog"))
            and request.headers.get("origin") == f"http://127.0.0.1:{port}"
        ):
            return await call_next(request)
        return JSONResponse({"error": "沙箱仅开放退款续查"}, 403)

    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
