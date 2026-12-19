# M3 真实业务调研与开源参考报告

> 调研时间：2026-12-19。只采用官方文档、公开论文或可直接定位的开源代码；本地实现均为合成沙箱数据，不代表真实生产流量。

## 1. 结论摘要

M3 选择的场景不是“模型直接猜退款结果”，而是围绕有状态支付 API 的三类不确定性展开：

1. **请求结果未知**：超时、连接中断或响应丢失时，服务端可能已经提交事务，也可能没有创建退款。
2. **同一业务键参数冲突**：相同幂等键携带不同金额、订单或币种时，不能换新键绕过冲突。
3. **信息不完整的主动报障**：接入方只有订单号、退款号、幂等键或自然语言描述，需要补充证据，而不是从订单历史中随便选一笔退款。

开源系统可复用的不是“让 Agent 直接写业务库”，而是以下边界：

- 幂等键、请求哈希、原请求重放和结果核对；
- 工单/告警状态机、确认、解决和人工停止条件；
- MCP 的工具发现、参数 Schema、工具结果回传；
- 基于最终业务状态、工具轨迹和约束违反的 Agent 评测方法。

## 2. 参考案例与本地映射

### 2.1 Stripe：网络错误后的幂等重试与结果核对

- 官方文档：
  - Advanced error handling：<https://stripe.com/docs/error-low-level>
  - Idempotent requests：<https://docs.stripe.com/api/idempotent_requests>
- 关键原文口径：
  - 对结果未确定的 POST，应在限定保留窗口内使用**相同幂等键和相同参数**重试。
  - 超过窗口仍无法确认时，不应直接用旧键或新键重复发起；应查询对象、检查请求记录、通过 Webhook/事件核对，必要时联系支持。
  - 同一幂等键对应不同请求参数时，服务端返回冲突；重试必须保持请求体一致。

| 排查问题 | 内容 |
|---|---|
| 用户最初知道什么 | 退款请求超时、连接错误或没有收到响应；可能只有本地生成的幂等键。 |
| 为什么不能直接确定原因 | 客户端没有响应不等于服务端事务失败；可能未执行、执行中、已提交但响应丢失。 |
| 还需要哪些证据 | request_id、幂等键、请求哈希、退款单状态、订单金额、失败错误码、渠道/网关记录。 |
| 证据如何影响下一步 | 查到原退款成功则同步结果；同键不同参数则判定冲突；查不到原记录且参数不完整时转人工或要求补充信息，不能生成新金额/新键。 |
| 如何验证最终诊断 | 用原幂等键受控重放，断言返回原 refund_id、退款数量不增加、订单金额和状态一致。 |
| 本项目复用位置 | 门户 `request_failures`、`idempotency_key`、请求哈希、退款唯一约束、`app/agent_replay.py` 的 `unknown_result_replay` 与 `idempotency_conflict_query`。 |

本地代码位置：

- `D:\llm-learning\api-portal\app\refunds.py`：退款创建、事务、行锁、幂等冲突和订单状态校验。
- `D:\llm-learning\api-portal\app\agent_replay.py:218`：未知结果场景使用原幂等键和原参数调用领域函数，并断言“未新建退款单”。
- `D:\llm-learning\api-portal\app\agent_replay.py:299`：幂等冲突场景只返回原退款和冲突上下文，不执行新退款。

### 2.2 MCP Python SDK：工具发现、调用与结构化结果

- 官方文档：
  - MCP Python Client：<https://py.sdk.modelcontextprotocol.io/client/>
  - Client Developer Quickstart：<https://modelcontextprotocol.io/quickstart/client>
- 源码位置（`modelcontextprotocol/python-sdk`，`main` 分支）：
  - `src/mcp/client/session.py:1108` 起：`ClientSession.call_tool(...)` 的多个类型化重载与实现。
  - `src/mcp/client/session.py:1410`：`list_tools(...)`，返回工具名、描述和输入 JSON Schema。
  - `src/mcp/client/stdio.py`：stdio 传输参数与子进程连接。

| 排查问题 | 内容 |
|---|---|
| 模型最初知道什么 | 用户问题、工单标识和工具 Schema。 |
| 为什么需要多步调用 | 初始工单可能没有 request_id；必须先读工单，再按其中标识查失败证据、订单、退款或知识库。 |
| 工具结果如何影响下一步 | 每次 MCP `CallToolResult.content` 被序列化为 tool message 回传模型；模型据此继续查询、停止或输出诊断 JSON。 |
| 如何验证 | 真实启动 stdio MCP Server，执行 `list_tools` 和 `call_tool`，记录工具名、参数、结果、耗时和异常；脚本化 Gateway 只用于离线单测，不冒充真实 MCP。 |
| 本项目复用位置 | `m3_mcp_server.py` 暴露 9 个只读工具；`m3_agent.py` 的 `McpToolGateway` 通过 `ClientSession` 调用；`m3_tools.py` 是 Workflow 与 Agent 共用工具层。 |

M3 没有把任意 SQL、HTTP URL、退款写接口或工单状态迁移暴露给 MCP。MCP Server 只封装只读诊断能力；受控复测仍由 Support 编排层调用门户白名单执行器。

### 2.3 Grafana OnCall：告警分组、确认、静默、解决和升级停止

- 官方文档：
  - Alert Workflow：<https://grafana.net/docs/oncall/latest/set-up/get-started/>
  - Alertmanager integration：<https://grafana.com/docs/oncall/v1.0.x/integrations/available-integrations/configure-alertmanager/>
- 开源源码位置（`grafana/oncall`，`dev` 分支；该 OSS 项目后续进入归档/维护状态，引用的是可访问历史实现）：
  - `engine/apps/alerts/models/alert_group.py:216-222`：`NEW/ACKNOWLEDGED/RESOLVED/SILENCED` 状态选项。
  - `engine/apps/alerts/models/alert_group.py:281-313`：`resolved`、`resolved_by`、`acknowledged`、`acknowledged_at` 等状态字段。
  - `engine/apps/alerts/tests/test_alert_group.py`：状态与分组行为测试入口。

| 排查问题 | 内容 |
|---|---|
| 接入方最初知道什么 | 工单已提交，当前可能在待受理、调查中、待确认或已解决。 |
| 为什么不能由 Agent 自动结案 | 诊断建议、受控复测通过和接入方业务确认是三个不同状态；复测通过不等于真实接入方已经确认问题解决。 |
| 需要哪些额外证据 | 技术支持诊断、复测断言、接入方确认/验证失败反馈、操作人和时间。 |
| 证据如何影响状态 | 证据不足时停在调查中并要求补充；复测通过进入待接入方验证；接入方确认后才 resolved；验证失败回到 investigating。 |
| 如何验证 | 门户工单状态机、AgentRun 状态、回填幂等和接入方确认接口测试。 |
| 本项目复用位置 | `tickets.status`、`ticket_agent_runs.status`、`POST /api/tickets/{id}/verification` 和 Support `m3_service.py` 的最终状态映射。 |

### 2.4 τ-bench：工具 Agent 必须按最终业务状态评测，而不是只看回答文本

- 论文：<https://arxiv.org/pdf/2406.12045v1>
- 开源仓库：<https://github.com/sierra-research/tau-bench>
- 源码位置（`main` 分支）：
  - `tau_bench/envs/base.py:124-164`：`calculate_reward()` 在对话结束后比较数据库变化和目标状态；状态不正确时 reward 置 0。
  - `tau_bench/run.py:181-203`：成功判定、平均 reward 和多次试验的 `pass^k` 统计。

| 评测启发 | M3 落地方式 |
|---|---|
| 不能只看模型是否说得像正确答案 | 同时断言根因、动作、转人工、复测状态和门户业务数据。 |
| 工具轨迹本身是评测对象 | 记录每轮工具名、参数、结果、耗时、失败原因和 Token。 |
| 单次成功不代表稳定 | 当前首版每工单每模式只跑一次，不能声称 `pass^k` 稳定性；后续应重复采样。 |
| 策略违反需要单独检查 | 检查是否调用未授权工具、建议非法复测 case、绕过 request_id 或要求模型生成金额/幂等键。 |

## 3. 本地复现场景选择

优先复用退款沙箱，不新增支付业务域。12 条首版评测覆盖：

1. 明确超额错误码；
2. “还有余额却退款失败”的模糊超额；
3. 用户以为超时、实际是超额拒绝；
4. 明确幂等冲突；
5. “两次结果不同”的模糊幂等冲突；
6. 超时但事务可能已提交的结果未知；
7. 只有订单号、缺少失败请求；
8. 有多笔订单退款历史但无法确认归属；
9. 已关闭订单继续退款；
10. 完全没有业务标识；
11. 按退款号查询；
12. 按幂等键查询。

其中第 7、8、10 类要求 Agent 停止猜测并请求补充信息；第 9 类要求依据门户订单可退状态阻断；第 6 类只能走原幂等参数的受控验证，不能换新键或重复退款。

## 4. 未完全覆盖的真实案例方向

首版没有实现真实第三方支付沙箱回调、Webhook 延迟到达、渠道对账文件或网络分区注入。当前 `REFUND_RESULT_UNKNOWN` 是本地构造的失败证据与退款记录，用于验证状态不确定时的查询和幂等重放逻辑。

若后续扩展，优先级建议：

1. 增加“退款单处理中，稍后回调成功”的异步状态机；
2. 增加门户工具超时/5xx 注入，验证 Agent 工具异常 observation 和最大调用次数；
3. 将评测集扩到 20～30 条并划分开发集/留出集；
4. 对同一工单重复运行 Agent，统计 `pass^k` 或成功率区间。
