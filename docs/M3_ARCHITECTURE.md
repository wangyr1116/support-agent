# M3 改造前后架构与调用流程

## 1. 改造前：只能从明确失败请求建单

```mermaid
flowchart LR
    A[接入方调用退款 API] --> B[门户保存 request_failures]
    B --> C[从失败记录创建 tickets]
    C --> D[Support M2 固定 Workflow]
    D --> E[门户受控复测]
    E --> F[AgentRun 回填]
    F --> G[接入方确认]
```

改造前的核心约束是 `tickets.request_id NOT NULL`，工单必须依附一条失败请求。它适合超额、幂等冲突等明确错误码，但无法表达“只有订单号、退款超时、结果不确定”的主动报障，也缺少后续调查发现的多条证据关联。

## 2. M3 改造后：双来源工单、证据关联和双诊断模式

```mermaid
flowchart TB
    subgraph Portal[API 门户 api-portal]
        P1[类型A：失败记录建单]
        P2[类型B：主动报障 /report]
        DB[(MySQL: tickets / request_failures / refunds / evidence_links / agent_runs)]
        EX[受控复测执行器]
        CONFIRM[接入方确认/验证失败]
        P1 --> DB
        P2 --> DB
        EX --> DB
        CONFIRM --> DB
    end

    subgraph Support[Support Agent]
        UI[M3 工作台 /m3]
        API[m3_api]
        SVC[m3_service 编排、持久化、回填]
        WF[固定 Workflow Baseline]
        AG[动态 Agent Loop]
        MCP[MCP Server：9 个只读工具]
        RAG[RAG 知识库]
        SQLITE[(SQLite runs/checkpoint)]

        UI --> API --> SVC
        SVC --> WF
        SVC --> AG
        WF --> MCP
        AG -->|list_tools/call_tool| MCP
        MCP --> RAG
        SVC --> SQLITE
    end

    MCP -->|HTTP 只读查询| P1
    MCP -->|HTTP 只读查询| P2
    SVC -->|白名单 case + request_id + run_id| EX
    SVC -->|诊断/证据/状态回填| P1
```

## 3. 类型 B 主动报障流程

```mermaid
sequenceDiagram
    participant U as 接入方
    participant R as 门户 /report
    participant T as tickets 表
    participant E as ticket_evidence_links

    U->>R: 自然语言描述 + 订单/退款/请求/幂等标识 + submission_key
    R->>T: 按 submission_key 查重复报障
    alt 相同 submission_key 已存在
        T-->>R: 返回原工单 created=false
    else 新报障
        R->>T: INSERT ticket_kind=user_report, request_id=NULL
        R->>E: 保存用户提供的初始标识
        opt 附带且能查到 request_id
            R->>E: 关联初始失败证据
        end
        T-->>R: 返回新工单 created=true
    end
```

没有 `submission_key` 的普通重复提交不做自然语言去重，会视为新工单；页面使用浏览器生成的 UUID 作为同一次提交重试的幂等键。

## 4. 动态 Agent 诊断循环

```mermaid
sequenceDiagram
    participant S as m3_service
    participant A as m3_agent
    participant L as DeepSeek Tool Calling
    participant C as MCP Client
    participant M as MCP Server
    participant P as 门户只读 API

    S->>A: diagnose_with_agent(ticket_id)
    A->>P: get_ticket（经统一工具层）
    A->>L: 工单、消息、工具 JSON Schema
    L-->>A: tool_call(name, arguments)
    A->>C: session.call_tool
    C->>M: stdio JSON-RPC tools/call
    M->>P: 工单/失败/订单/退款/幂等/RAG 查询
    P-->>M: 结构化业务数据
    M-->>C: CallToolResult
    C-->>A: observation
    A->>L: 追加 tool message
    loop 直到输出 JSON、达到轮数/工具上限、超时或模型异常
        L-->>A: 继续工具调用或最终诊断
    end
    A-->>S: diagnosis + trace + usage + request_id
```

工具轨迹记录：工具名、参数、返回摘要/完整结果、耗时、异常、模型轮次和 Token usage。模型只能选择只读工具；不能指定 SQL、任意 URL、退款金额、新幂等键或直接迁移工单状态。

## 5. Workflow 与 Agent 的公平对照

```mermaid
flowchart LR
    D[同一批门户工单] --> W[固定 Workflow]
    D --> B[动态 Agent]
    W --> T[相同 m3_tools / MCP 能力]
    B --> T
    T --> P[相同门户 HTTP 与 MySQL 数据]
    W --> E[相同诊断 JSON 结构]
    B --> E
    E --> R[相同受控执行器与评测断言]
    R --> O[逐题 JSON/Markdown 报告]
```

固定 Workflow 不是弱基线：它会按工单、失败证据、订单、退款历史、退款号、幂等键和 RAG 做确定性查询。差异只在“查询顺序、停止时机和参数选择由代码还是模型决定”。

## 6. 受控复测与状态边界

```mermaid
stateDiagram-v2
    [*] --> submitted
    submitted --> investigating: Workflow/Agent run 开始
    investigating --> pending_user_verification: 受控复测通过或安全 blocked 结论
    investigating --> investigating: 证据不足/复测失败/接入方验证失败
    pending_user_verification --> resolved: 接入方确认
    pending_user_verification --> investigating: 接入方验证失败
    resolved --> [*]
```

Agent 可以输出 `execute_replay` 建议，但 `m3_service` 只有同时满足以下条件才调用门户：

- `replay_recommended=true`；
- `recommended_action=execute_replay`；
- `replay_case` 属于三个白名单 case；
- 能从工单或真实工具返回中取得 `request_id`；
- 本次运行允许执行复测。

缺 request_id、case 非法或关闭执行开关时，只写入 `controlled_replay_skipped`，不产生退款写操作。幂等冲突 case 的正确终态是安全 `blocked`：查询原退款、不创建新退款、不更换幂等键。

## 7. 证据关联恢复

`ticket_evidence_links` 保存：

- `evidence_type`：`request_failure/refund/order/idempotency_key`；
- `evidence_ref`：对应业务标识；
- `source`：`initial_failure/user_provided/discovered/controlled_replay`；
- `discovered_by`：`portal/workflow/agent/evaluation/system`。

唯一键 `(ticket_id, evidence_type, evidence_ref)` 防止同一证据重复关联；`INSERT IGNORE` 允许 Workflow/Agent 多轮调查幂等回写。只有工具真实返回的标识才会被保存，模型文本中声称但接口未返回的 ID 不落为证据。

## 8. 本地部署拓扑

| 组件 | 默认/本轮端口 | 数据或进程 |
|---|---:|---|
| MySQL | 3307 | `api_portal` 开发库、`api_portal_test` 评测库 |
| API 门户 | 8010；M3 隔离验收使用 8013 | FastAPI + 退款沙箱 + 静态页面 |
| Support | 8020 | FastAPI + M3 API/页面 + SQLite |
| RAG | 8000；本轮最终对照显式指向不可用端口以记录降级 | FAISS/BM25/Reranker |

评测播种脚本强制使用 `api_portal_test`，不会清空开发库。
