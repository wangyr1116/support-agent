"""Direct Ark planner. Only synthetic evidence summaries, never ticket identifiers."""

import json
import os
import urllib.error
import urllib.request

URL = "https://ark.cn-beijing.volces.com/api/v3/chat/completions"
MODEL = "doubao-seed-evolving"
LABELS = {
    "jobs": "Check merchant submit and query job status.",
    "logs": "Check merchant worker execution logs.",
    "scope": "Check pending and retry jobs for other refunds.",
    "channel": "Check HTTP responses to submission and status queries.",
}


class RouteError(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def decode(body, options, labels=LABELS):
    try:
        (choice,) = body["choices"]
        if choice.get("finish_reason") == "length":
            raise RouteError("truncated_response")
        calls = choice["message"].get("tool_calls")
        if not calls:
            raise RouteError("no_final_answer")
        (call,) = calls
        if (
            call["type"] != "function"
            or json.loads(call["function"]["arguments"]) != {}
        ):
            raise RouteError("invalid_choice")
        tool = call["function"]["name"]
        if tool not in labels or tool not in options:
            raise RouteError("invalid_choice")
        return tool
    except (TypeError, ValueError, KeyError, AttributeError) as exc:
        raise RouteError("invalid_json") from exc


def choose_native(views, options, stats=None):
    if (
        not options
        or not set(options) <= LABELS.keys()
        or not set(views) <= LABELS.keys()
    ):
        raise RouteError("invalid_choice")
    prompt = (
        "Synthetic refund progress investigation. Verify channel responses, scope across other refunds, and worker execution (jobs OR logs). "
        "Call exactly one available tool for the next missing fact. Previous observations: "
        + json.dumps(views)
    )
    return call_tool(prompt, options, LABELS, stats)


def call_tool(prompt, options, labels, stats=None):
    key = os.getenv("ARK_API_KEY", "").strip()
    if not key:
        raise RouteError("missing_gateway")
    payload = dict(
        model=MODEL,
        stream=False,
        max_tokens=1536,
        thinking={"type": "disabled"},
        messages=[dict(role="user", content=prompt)],
        tool_choice="required",
        tools=[
            dict(
                type="function",
                function=dict(
                    name=k,
                    description=labels[k],
                    parameters={
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                ),
            )
            for k in options
        ],
    )
    body = exchange(payload, key, stats)
    try:
        return decode(body, options, labels)
    except (ValueError, AttributeError, TypeError, KeyError):
        raise RouteError("invalid_json") from None


def report_json(prompt, data):
    key = os.getenv("ARK_API_KEY", "").strip()
    if not key or key.startswith(("cs-sk-", "ark-code-")):
        raise RouteError("missing_gateway")
    payload = dict(
        model=MODEL,
        temperature=0,
        max_tokens=1536,
        thinking={"type": "disabled"},
        stream=False,
        response_format={"type": "json_object"},
        messages=[
            dict(role="system", content=prompt),
            dict(role="user", content=json.dumps(data, ensure_ascii=False)),
        ],
    )
    body = exchange(payload, key, None)
    try:
        (choice,) = body["choices"]
        if choice["finish_reason"] != "stop":
            raise RouteError("incomplete")
        return json.loads(choice["message"]["content"])
    except (ValueError, TypeError, KeyError):
        raise RouteError("invalid_json") from None


def exchange(payload, key, stats):
    req = urllib.request.Request(
        URL,
        data=json.dumps(payload).encode(),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
    )
    meta = {}
    if stats is not None:
        stats.append(meta)
    try:
        with urllib.request.build_opener(
            urllib.request.ProxyHandler({}), NoRedirect()
        ).open(req, timeout=20) as res:
            raw = res.read(1048577)
        if len(raw) > 1048576:
            raise RouteError("invalid_json")
        body = json.loads(raw)
        usage = body.get("usage") or {}
        for k in ("prompt_tokens", "completion_tokens", "total_tokens"):
            if isinstance(usage.get(k), int):
                meta[k] = usage[k]
        return body
    except urllib.error.HTTPError as exc:
        raise RouteError("http_" + str(exc.code)) from None
    except (OSError, urllib.error.URLError):
        raise RouteError("connection_or_timeout") from None
    except (ValueError, AttributeError, TypeError, KeyError):
        raise RouteError("invalid_json") from None
