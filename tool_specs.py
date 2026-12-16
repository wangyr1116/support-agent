TOOL_SPECS = [  # 工具规格列表 / 工具描述清单
    {
        "type": "function",
        "function": {
            "name": "get_ticket",
            "description": "按工单编号查询虚构工单的标题和处理状态。只读，不修改工单。",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticket_id": {
                        "type": "string",
                        "description": "工单编号，例如T1001。",
                    },
                },
                "required": ["ticket_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_docs",
            "description": "检索本地FastAPI资料，用于查找接口用法和错误处理说明。",
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "要检索的问题。"},
                    "top_k": {"type": "integer", "minimum": 1, "maximum": 10},
                },
                "required": ["question"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_tickets",
            "description": "按状态筛选本地虚构工单，返回匹配工单列表。无匹配时返回空列表。只读，不修改工单。",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {"type": "string", "description": "要筛选的工单状态。"},
                },
                "required": ["status"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_request_evidence",
            "description": "按请求编号查询本地模拟请求日志，返回状态码、校验详情和请求体；可附加工单号限定范围。只读。",
            "parameters": {
                "type": "object",
                "properties": {
                    "request_id": {"type": "string", "description": "请求编号，例如 req-001。"},
                    "ticket_id": {"type": "string", "description": "可选工单编号，例如 T1001。"},
                },
                "required": ["request_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "replay_request_fix",
            "description": "查询请求日志并分类失败类型；对已支持的字段别名（如 email_address 改为 email）修正当前测试请求并运行本地校验复测，对鉴权、连接、限流、状态冲突、缺值或格式错误返回对应的人工处理方向。不会修改业务客户端代码。",
            "parameters": {
                "type": "object",
                "properties": {
                    "request_id": {"type": "string", "description": "请求编号，例如 req-001。"},
                    "ticket_id": {"type": "string", "description": "可选工单编号，例如 T1001。"},
                },
                "required": ["request_id"],
                "additionalProperties": False,
            },
        },
    },
]


if __name__ == "__main__":
    import json

    print("工具数量：", len(TOOL_SPECS))
    print("第一个工具：", TOOL_SPECS[0]["function"]["name"])
    print("第二个工具必填参数：",
          TOOL_SPECS[1]["function"]["parameters"]["required"])
    print(json.dumps(TOOL_SPECS[0], ensure_ascii=False, indent=2))
