import os
import requests
def build_advice_messages(ticket, candidates):
    evidence = "\n\n".join(
        f"[{index}] {item['source']} · 片段 {item['chunk_id']}\n{item['chunk']}"
        for index, item in enumerate(candidates, start=1)
    )
    detail_source = "演示请求日志" if ticket.get("request_evidence") else "用户报错"
    return [
        {
            "role": "system",
            "content": (
                "你是技术支持助手。请根据用户报错和候选资料给出一条可复测的排查建议。"
                "区分报错来源提供的信息和文档支持的结论。引用文档时标出 [编号]。"
                "资料不足时说明还缺什么。故障是否解决由用户复测确认。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"工单标题：{ticket['title']}\n"
                f"报错详情（{detail_source}）：{ticket.get('detail') or '未提供'}\n\n"
                f"最新复测结果：{ticket.get('retest') or '未提供'}\n\n"
                f"候选资料：\n{evidence or '无'}"
            ),
        },
    ]
def generate_advice(ticket, candidates):
    api_key = os.getenv("DEEPSEEK_API_KEY")
    if not api_key:
        return {"ok": False, "data": None, "error": "未配置模型 API Key"}

    try:
        response = requests.post(
            "https://api.deepseek.com/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": "deepseek-flash",
                "thinking": {"type": "disabled"},
                "messages": build_advice_messages(ticket, candidates),
                "max_tokens": 512,
            },
            timeout=30,
        )
        response.raise_for_status()
        answer = response.json()["choices"][0]["message"]["content"]
    except requests.RequestException:
        return {"ok": False, "data": None, "error": "生成建议失败，请重试"}
    except (KeyError, IndexError, TypeError):
        return {"ok": False, "data": None, "error": "模型返回格式无效"}

    if not isinstance(answer, str) or not answer.strip():
        return {"ok": False, "data": None, "error": "模型未返回有效建议"}
    return {"ok": True, "data": {"advice": answer}, "error": None}
