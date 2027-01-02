"""Read-only suggestions for the synthetic merchant workbench."""
import re
from decimal import Decimal

from refund_followup import candidate_position, report_position

PROMPT = """同一订单的退款按申请时间从新到旧排列，金额单位分。按描述推荐一笔。
明确纠正时以纠正后的描述为准。同金额中先申请指较早，后申请指较晚。
不唯一、冲突或无匹配时返回0。仅返回 JSON {"index":整数}，从1开始。"""
AMOUNT = r"([0-9]{1,7}(?:\.[0-9]{1,2})?)(?:元|块)"
# Only allow refund vocabulary and amounts to leave the demo.
WORDS = re.compile(r"(?:不是|说错了|更正|我指|我要查|请查|帮我查|是|的|那|这|一|两|笔|里|中|"
                   r"退款|申请|提交|发起|先|后|较|早|晚|最|新|最近|之前|后来|点|了|才|"
                   r"隔了一会|过了一阵|还没到账|没收到|[，,。]|"+AMOUNT+r")+")
ASK = (None, "clarify")


def recommend(text, rows, model=None):
    text = re.sub(r"\s+", "", text).rstrip("。！")
    pos = candidate_position(text, len(rows))
    if pos:
        return (pos, "rule") if pos <= len(rows) else ASK
    if re.fullmatch(r"(?:退款)?尾号(?:是|为)?[a-zA-Z0-9]{4,12}|"+AMOUNT, text):
        pos = report_position(text, rows)
        return (pos, "rule") if pos else ASK

    if len(text) > 80 or not WORDS.fullmatch(text):
        return ASK
    parts = re.split("[，,]", text)
    correction = len(parts) == 2 and parts[0].startswith(("不是","说错了","更正"))
    if len(parts) > 1 and not correction:
        return ASK
    focus = parts[-1]
    if "不是" in focus or "之前" in focus:
        return ASK
    amounts = re.findall(AMOUNT, focus)
    if len(amounts) > 1:
        return ASK
    cents = int(Decimal(amounts[0])*100) if amounts else None
    allowed = [i for i, row in enumerate(rows,1)
               if cents is None or row["amount_minor"] == cents]
    if not allowed or ("两笔" in focus and len(allowed) != 2):
        return ASK
    early = re.search("最早|先|早", focus)
    late = re.search("最新|最近|后|晚", focus)
    if early and late:
        return ASK
    relative = re.search(r"(?:隔了一会|过了一阵)才(?:申请|发起|提交)", focus)
    if relative:
        if early or late or len(allowed) != 2:
            return ASK
    elif early or late:
        # Relative order only within an explicitly identified group.
        group = "两笔" in focus and ("里" in focus or "中" in focus)
        if group or cents is None:
            allowed = [allowed[-1] if early else allowed[0]]
        elif "最" in focus:
            allowed = [i for i in allowed if i == (len(rows) if early else 1)]
        else:
            return ASK
    if not relative and (len(allowed) != 1 or not (early or late or amounts)):
        return ASK
    if not relative and not correction and not re.search("先|后|较|晚|申请|提交|发起", focus):
        return allowed[0], "rule"
    if not model:
        return None, "offline"
    data = dict(text=text, amounts_minor=[r["amount_minor"] for r in rows])
    try:
        answer = model(PROMPT, data)
    except Exception:
        return None, "unavailable"
    index = answer.get("index") if type(answer) is dict else None
    if type(index) is not int or index not in allowed or len(answer) != 1:
        return ASK
    return index, "model"
