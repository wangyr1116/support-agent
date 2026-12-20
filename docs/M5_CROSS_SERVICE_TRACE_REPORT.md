# M5 跨服务关联 ID 验收报告

> 日期：2026-12-20  
> 范围：Support Agent、RAG 知识库、API Portal 三服务 HTTP 链路，以及 Support → MCP stdio 子进程 → Portal 链路。  
> 结论：真实三进程联调 **6/6 通过**；Support、RAG、Portal 回归分别为 **26 passed + 5 subtests、11 passed、18 tests OK**。

## 1. 对应招聘 JD

本项对应 M5 JD 调研中的：

- **J01**：AI Agent 安全实习，要求日志与执行轨迹、Docker Compose 多服务部署。
- **J02**：AI Agent 生产落地实习，要求 trace 回放、MCP 工具权限与超时、FastAPI。
- **J05**：Agentic AI Intern，要求 Token/延迟/trace、错误处理与 HITL。
- **J10**：Python Back-end Intern，要求日志指标告警、支付/OMS 集成。
- **J22/J23/J24**：电商支付、支付体系和财经后端岗位均要求日志监控、全链路日志、报警/容灾/降级。

在 25 条 JD 人工编码中，“评测、日志、Trace、失败回放、可观测性”出现 **13 次**。本项解决的是跨服务排障时无法按同一请求还原证据链的问题。

## 2. 解决的具体业务问题

排障工单的一次诊断会跨越多个边界：

1. Support API 接收工单创建或诊断请求；
2. Workflow 查询 Portal 工单、失败证据、订单和退款；
3. Workflow 调用 RAG 检索退款处理规则；
4. Agent/Hybrid 通过 MCP Client 启动独立 stdio MCP Server，再访问 Portal；
5. Portal 内部还会记录工单、Agent Run、退款和最终状态。

此前各服务只能依靠 `ticket_id`、`request_id`、`run_id` 等业务字段事后拼接，HTTP 请求头没有统一 trace，MCP 子进程也不能自动继承父进程上下文。出现“RAG 超时、Portal 返回 409、MCP 工具失败、Agent 降级”时，很难判断这些事件是否属于同一次诊断。

本次实现：

- 统一 HTTP Header：`X-Request-ID`；
- 入站 ID 做长度和字符集校验，非法 ID 替换为服务端生成值；
- Support 出站 Portal/RAG 请求自动注入当前 `request_id`；
- RAG 中间件生成/透传 ID、回写响应头，并通过可选 `RAG_TRACE_LOG` 输出 JSONL 访问日志；
- MCP stdio 子进程通过 `M5_REQUEST_ID` 环境变量继承启动时的 trace；
- Portal 继续使用 P1B 的 JSON 结构化日志，可按 `request_id/ticket_id/refund_id/job_id` 检索。

## 3. 修改文件

### Support

- `trace_context.py`：contextvar、ID 规范化、出站 Header、MCP 子进程环境变量和 FastAPI 中间件。
- `api.py`：安装 HTTP trace 中间件。
- `portal_client.py`：所有 Portal HTTP 请求注入 `X-Request-ID`。
- `rag_client.py`：RAG 请求注入 trace；若 RAG 返回 ID，则在检索结果中保留 `_trace` 元数据。
- `m3_agent.py`：MCP 子进程环境继承 `M5_REQUEST_ID`。
- `m3_mcp_server.py`：MCP Server 启动时从环境恢复 trace context。
- `scripts/verify_m5_cross_service_trace.py`：真实三服务 + MCP 联调脚本。

### RAG

- `app/trace_context.py`：入站校验、响应头、可选 JSONL 访问日志。
- `app/main.py`：安装 FastAPI 中间件。

### Portal

本项未修改 Portal 业务代码，复用 P1B 已验收的 `app/observability.py` 中间件和 JSONL 日志。

## 4. 实际运行验证

### 4.1 三服务真实联调

前置：

- MySQL `127.0.0.1:3307` 已启动；
- 使用独立库 `api_portal_m5`；
- Portal、RAG、Support 分别使用本地 venv；
- 联调端口为 `8031/8032/8033`，避免与历史演示端口冲突。

运行：

```powershell
cd D:\llm-learning\support-agent-ticket-rules
C:\Users\User\AppData\Local\Temp\support-m2-test-venv\Scripts\python.exe `
  scripts\verify_m5_cross_service_trace.py
```

结果文件：`data/m5_cross_service_trace.json`。

本次运行 trace：

- HTTP 主链路：`m5-cross-20261220152826`
- MCP 子链路：`m5-mcp-20261220152826`
- 工单：`T202612201528581404882291f6c5`

6 项检查全部通过：

1. 构造超额退款，Portal 返回 `422 REFUND_AMOUNT_EXCEEDED` 并持久化失败证据。
2. Support 创建工单响应头原样返回同一个 `X-Request-ID`。
3. Workflow 诊断接口完成并返回 `run_status=blocked`；受控复测关闭，未执行写操作。
4. Portal JSONL 中同一 trace 覆盖 `/api/tickets`、`/failure`、订单、退款、Agent Run finalize 等路径。
5. RAG JSONL 中同一 trace 命中 `POST /search`，状态码 200，耗时约 18ms。
6. 真实 MCP stdio Server 调用 `get_ticket` 成功，Portal 日志中出现 MCP 子进程 trace 和对应工单路径。

说明：MCP 子进程本次使用独立的 `m5-mcp-*` ID 验证“环境变量继承 + Portal 透传”能力；生产编排中可让子工具共享父诊断 trace，或使用 `parent_request_id/span_id` 表达父子关系。

### 4.2 自动化回归

Support：

```text
26 passed, 5 subtests passed in 9.37s
```

日志：`data/m5_trace_support_regression.log`

RAG：

```text
11 passed in 16.47s
```

日志：`D:\llm-learning\rag-qa-system\data\m5_trace_rag_regression.log`

Portal：

```text
Ran 18 tests in 2.697s

OK
```

日志：`D:\llm-learning\api-portal\data\m5_trace_portal_regression.log`

## 5. 验收后可增加的简历描述

> 为退款工单、RAG 检索、Agent/MCP 工具调用和支付门户补充 `X-Request-ID` 与 JSON 结构化日志，通过真实三服务联调验证可按同一请求 ID 回放工单、退款、知识库检索和 MCP 工具调用链路。

注意：当前只能写“HTTP/MCP 关联 ID 与结构化日志”。**尚未接入 OpenTelemetry、Jaeger、SkyWalking、ELK/Loki 或分布式 Trace 采样，不能写这些组件。**

## 6. 面试官可能追问

1. **为什么不用 OpenTelemetry？**  
   当前服务规模小，先统一 HTTP Header、contextvar、JSON 日志和业务 ID；OTel 适合在需要自动埋点、跨语言传播、采样和 trace 后端时引入。

2. **MCP 是独立子进程，contextvar 为什么不能自动传递？**  
   contextvar 是进程内上下文，不会随 stdio JSON-RPC 自动跨进程；本次在启动子进程时通过环境变量传递初始 ID。更完整的方案是在 MCP 请求元数据中传递 `traceparent` 或自定义 `request_id`，支持一次 Server 生命周期内多次不同请求。

3. **trace_id 和业务 request_id 有什么区别？**  
   trace_id 用于串联一次技术调用链；业务 `request_id` 是退款/失败请求的幂等和证据标识。一次诊断可能查询多个历史退款请求，因此一个 trace 可关联多个业务 ID。

4. **异步任务如何延续 trace？**  
   Portal worker 已能绑定 `job_id/refund_id` 并记录任务事件；但当前 Outbox 任务尚未完整持久化入站 `request_id/trace_id`，因此不能宣称 HTTP 请求到异步补偿任务已经全链路贯通。下一步应在 `m5_jobs` 载荷或独立 trace 字段中保存 trace context，并在 worker 执行时恢复。

5. **日志如何避免泄漏密钥？**  
   Portal 日志中间件只记录方法、路径、状态码、耗时和路径参数中的业务 ID；Webhook 签名、数据库密码、API Key 不写入访问日志。异常日志仍需在后续补充统一脱敏过滤器。

6. **如何定位是模型、RAG、MCP 还是支付渠道故障？**  
   先按 `request_id/ticket_id/run_id` 找到 Support 诊断 trace，再根据工具名和下游服务日志判断：RAG 有请求无命中属于检索问题；MCP 有调用但 Portal 4xx/5xx 属于门户或数据问题；Portal 已提交渠道但状态未知则进入异步查询/对账路径。

## 7. 尚未完成的边界

- 未接入 OpenTelemetry/Jaeger/ELK/Loki。
- 未实现跨异步 Outbox 任务的 trace 持久化与恢复。
- MCP 环境变量继承适用于 Server 启动时的初始上下文；长驻 MCP Server 处理并发请求时，应进一步改为每次 JSON-RPC 请求携带 trace 元数据。
- 未做日志采样、告警、指标聚合和日志保留策略。
- 本次 Workflow 诊断结果为 `blocked` 是安全闸门生效的预期状态：证据不足以自动复测时不执行退款写操作；本验收关注链路可追踪，不代表混合诊断准确率新结果。
