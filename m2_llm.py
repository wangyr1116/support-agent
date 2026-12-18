"""M2 诊断解释层的真实大模型客户端。

安全边界：
- 模型只读取门户已经脱敏的证据、订单摘要、退款统计、RAG 片段和确定性策略结果；
- 模型输出只是自然语言解释，不能指定金额、幂等键、URL、SQL 或最终执行动作；
- 是否执行复测、执行哪个 case、最终 run 状态均由 m2_policy/门户决定；
- 未配置 Key、网络失败或响应非法时，调用方降级为确定性模板，不阻断排障主链路。
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

DEFAULT_MODEL = "deepseek-chat"
ENDPOINT = "https://api.deepseek.com/chat/completions"

SYSTEM_PROMPT = """你是 API 支付故障技术支持助手。
只能根据输入中的失败证据、订单状态、退款统计、检索片段和系统复测结果解释问题。
禁止建议或生成新的退款金额、幂等键、SQL、任意 HTTP 地址；禁止声称可以直接修改数据库。
如果证据不足或系统动作是 blocked，必须明确需要人工确认，不能诱导绕过限制。
输出 JSON：{"diagnosis": "面向支持人员的中文诊断，包含原因、系统已执行的验证、后续建议"}。
不要输出 Markdown 代码块，不要编造输入中不存在的退款单号、金额或测试结果。"""


def _extract_json(text: str) -> dict[str, Any] | None:
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:].strip()
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else None
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            try:
                value = json.loads(text[start:end + 1])
                return value if isinstance(value, dict) else None
            except json.JSONDecodeError:
                return None
    return None


def generate_diagnosis(
    *,
    failure: dict[str, Any],
    plan: dict[str, Any],
    order: dict[str, Any] | None,
    refund_count: int,
    citations: list[dict[str, Any]],
    replay: dict[str, Any] | None,
    timeout: float = 25.0,
) -> dict[str, Any]:
    """返回模型解释；任何失败都返回 ok=False，由 Workflow 使用模板兜底。"""
    api_key = os.getenv("DEEPSEEK_API_KEY")
    if not api_key:
        return {
            "ok": False,
            "disabled": True,
            "summary": None,
            "model": None,
            "error": "未配置 DEEPSEEK_API_KEY",
        }

    safe_input = {
        "error_code": failure.get("error_code"),
        "http_status": failure.get("status_code"),
        "error_summary": failure.get("error_summary"),
        "business_context": failure.get("business_context") or {},
        "current_order": order,
        "refund_count": refund_count,
        "deterministic_plan": {
            "action": plan.get("action"),
            "case_type": plan.get("case_type"),
            "write_allowed": plan.get("write_allowed"),
            "write_boundary": plan.get("write_boundary"),
            "root_cause": plan.get("root_cause"),
        },
        "replay_result": replay,
        "runbook_citations": [
            {
                "source": item.get("source"),
                "chunk_id": item.get("chunk_id"),
                "text": item.get("text"),
            }
            for item in (citations or [])[:4]
        ],
    }

    payload = {
        "model": os.getenv("DEEPSEEK_MODEL") or DEFAULT_MODEL,
        "temperature": 0.2,
        "max_tokens": 700,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(safe_input, ensure_ascii=False)},
        ],
    }
    request = urllib.request.Request(
        ENDPOINT,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        return {"ok": False, "summary": None, "model": payload["model"], "error": f"HTTP {exc.code}: {detail}"}
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return {"ok": False, "summary": None, "model": payload["model"], "error": str(exc)}

    try:
        content = body["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return {"ok": False, "summary": None, "model": payload["model"], "error": "模型响应结构不完整"}

    parsed = _extract_json(content)
    summary = None
    if parsed:
        summary = parsed.get("diagnosis") or parsed.get("summary")
    if not summary and isinstance(content, str):
        # 某些兼容端点可能忽略 response_format；纯文本仍可作为解释，但截断防止超长落库。
        summary = content.strip()
    if not isinstance(summary, str) or not summary.strip():
        return {"ok": False, "summary": None, "model": payload["model"], "error": "模型未返回有效诊断文本"}

    return {
        "ok": True,
        "summary": summary.strip()[:3000],
        "model": body.get("model") or payload["model"],
        "error": None,
        "usage": body.get("usage"),
    }
