"""从工单文本中提取用户主动提供的业务标识。

只做只读识别，不根据描述猜测退款金额、幂等键或执行参数。
"""

from __future__ import annotations

import re
from typing import Any

PATTERNS = {
    "order_no": re.compile(r"\bORDER-[A-Z0-9-]+\b", re.IGNORECASE),
    "refund_id": re.compile(r"\bR\d{14,}[A-Fa-f0-9]{6,}\b"),
    "request_id": re.compile(r"\b[a-f0-9]{32}\b", re.IGNORECASE),
    "idempotency_key": re.compile(
        r"(?:幂等键|idempotency[-_ ]?key)\s*[:：]?\s*([A-Za-z0-9][A-Za-z0-9._:-]{5,100})",
        re.IGNORECASE,
    ),
}


def extract_identifiers(text: str | None) -> dict[str, str]:
    text = text or ""
    result: dict[str, str] = {}
    for field, pattern in PATTERNS.items():
        match = pattern.search(text)
        if match:
            value = match.group(1) if match.groups() else match.group(0)
            result[field] = value.strip("`。，,；;")
    return result


def ticket_identifiers(ticket: dict[str, Any]) -> dict[str, str]:
    """合并门户结构化字段和描述中的标识；结构化字段优先。"""
    result = extract_identifiers(ticket.get("description"))
    for field in ("order_no", "refund_id", "idempotency_key", "request_id"):
        value = ticket.get(field)
        if value:
            result[field] = str(value)
    return result
