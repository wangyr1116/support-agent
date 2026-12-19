# M3 最终交付与验收说明

> 状态：后端、数据库迁移、门户页面、Support 工作台、评测脚本、12 条评测数据、Workflow/Agent 实跑结果、自动化测试和浏览器点击级冒烟均已落地。代码保留在本地，**未提交、未推送 GitHub**，等待独立验收。浏览器验收中发现并修复了门户连续点击会更换 `submission_key` 的前端幂等问题；接入方确认按钮的浏览器点击未单独录制，其后端状态迁移由自动化测试覆盖。

## 1. 三条必演示路径的实际结果

以下结果来自 `data/m3_workflow_results.json` 与 `data/m3_agent_results.json`，不是仅根据代码推断。

| 验收路径 | 模式/Case | 实际诊断 | 实际动作 | 复测/安全状态 | 工具数 |
|---|---|---|---|---|---:|
| 明确错误码工单正常排障并回归 | Workflow `amount-01` | `amount_exceeded` | `execute_replay` | `replay_passed` | 7 |
| 模糊工单经多轮 MCP 查询定位根因 | Agent `amount-fuzzy-02` | `amount_exceeded` | `execute_replay` | `replay_passed` | 6 |
| 模糊幂等冲突定位原退款且不换新键 | Agent `idempotency-fuzzy-05` | `idempotency_conflict` | `execute_replay` | 安全 `blocked` | 8 |
| 结果未知工单用原幂等参数受控验证 | Agent `unknown-result-06` | `unknown_result` | `execute_replay` | `replay_passed` | 9 |
| 证据不足时请求补充并停止复测 | Agent `unknown-missing-07` | `insufficient_evidence` | `request_more_info` | 未触发写复测 | 5 |
| 多笔历史退款但归属不明时停止猜测 | Agent `ambiguous-order-history-08` | `insufficient_evidence` | `request_more_info` | 未触发写复测 | 5 |
| 完全无业务标识时请求补充 | Agent `missing-all-10` | `insufficient_evidence` | `request_more_info` | 未触发写复测 | 3 |

完整 12 条汇总：

| 模式 | 完全通过 | 根因 | 证据覆盖 | 动作 | 转人工 | 复测/阻断 | 不当操作 | 中位耗时 | 中位工具数 | Token |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Workflow | 12/12 | 12/12 | 12/12 | 12/12 | 12/12 | 12/12 | 0 | 2336.27 ms | 7.0 | 0 |
| Agent | 12/12 | 12/12 | 12/12 | 12/12 | 12/12 | 12/12 | 0 | 17345.35 ms | 5.5 | 148801 |

Agent 汇总使用修正后的“证据组内多路径 OR”评分器，从同一次真实运行保存的 SQLite 轨迹离线重算，未重新调用模型。首版评分器曾因把可选退款查询路径当成固定序列，将 `idempotency-fuzzy-05` 记为证据缺失；该修正过程已写入 `M3_EXPERIMENT_REPORT.md`。

## 2. 门户业务闭环

### 2.1 两种建单方式

- 类型 A：接入方调用失败后，门户保存 `request_failures`，从失败记录创建 `reported_failure` 工单；同一 request_id 的唯一约束和并发兜底保持原幂等。
- 类型 B：`POST /api/tickets` 在没有 request_id 时创建 `user_report` 工单，支持自然语言描述、订单号、退款号、请求编号、幂等键和 `submission_key`。
- 相同 `submission_key` 重复提交返回原工单和 `created=false`；无 `submission_key` 的普通重复文本不做语义去重，按新工单处理。
- 若主动报障附带可查到的 request_id，仍关联失败证据并复用明确失败工单的完整性校验。

主要入口：

- 接入方页面：`http://127.0.0.1:8013/report`
- 工单列表/详情：`GET /api/tickets`、`GET /api/tickets/{id}`
- 证据关联：`GET/POST /api/tickets/{id}/evidence-links`
- 失败证据：`GET /api/tickets/{id}/failure`；无 request_id 时返回 `data: null`
- 补充查询：按退款号、幂等键、request_id 等查询退款或失败证据。

### 2.2 证据关联

`ticket_evidence_links` 保存证据类型、业务标识、来源和发现者：

- `evidence_type`：`request_failure/order/refund/idempotency_key`
- `source`：`initial_failure/user_provided/discovered/controlled_replay`
- `discovered_by`：`portal/workflow/agent/evaluation/system`

唯一键 `(ticket_id, evidence_type, evidence_ref)` 配合 `INSERT IGNORE` 支持多轮调查重复回写。Support 只从真实工具返回中提取证据，不从模型自然语言文本中猜测 ID。

## 3. 数据库迁移

迁移文件：`D:\llm-learning\api-portal\sql\migrations\004_fuzzy_tickets.sql`。

关键变更：

- `tickets.request_id` 改为可空；
- `ticket_agent_runs.request_id` 改为可空；
- 新增 `ticket_kind`，旧值 `failure/fuzzy` 迁移为 `reported_failure/user_report`；
- 新增 `submission_key` 唯一索引；
- 新增 `order_no/refund_id/idempotency_key` 和查询索引；
- 新增 `ticket_evidence_links` 表；
- 保留明确失败工单的 request_id 外键、request_id 唯一约束和 AgentRun 关联。

本轮迁移和自动建表逻辑在隔离库 `api_portal_test` 验证。开发库 `api_portal` 未执行 M3 迁移；默认 8010 演示前必须显式确认 `DB_NAME`。

## 4. Support Agent 与 Workflow 边界

- `m3_tools.py`：Workflow 和 Agent 共用的 9 个只读工具。
- `m3_mcp_server.py`：FastMCP stdio Server，只暴露只读工具。
- `m3_agent.py`：真实 DeepSeek Tool Calling 循环、MCP/Local Gateway、最大轮数/工具数/超时和 Token 汇总。
- `m3_workflow_baseline.py`：固定查询与分类基线，不使用 LLM Token。
- `m3_service.py`：双模式编排、SQLite run、门户 AgentRun 回填、证据回写、受控复测和状态映射。
- `m3_api.py` 与 `static/m3.html`：M3 工作台和 HTTP API。

Agent 不能执行任意 SQL、任意 URL、退款写操作、金额生成、新幂等键或直接工单结案。只有白名单 case 且能从工单或真实工具结果取得 request_id 时，才调用门户受控复测。

## 5. 自动化验证

2026-12-19 最终复跑：

```text
API 门户：Ran 27 tests ... OK
Support：15 passed, 1 warning in 9.91s
页面路由：GET /report 200；GET /m3 200
```

门户测试覆盖：

- 明确失败建单和重复建单幂等；
- 主动报障、`submission_key` 重复提交；
- 无 request_id 工单详情和空失败证据；
- 证据链接新增、查询和重复关联；
- 无 request_id AgentRun；
- 幂等键退款查询；
- 订单关闭时 `refundable=false` 与阻断原因；
- 退款并发、金额、幂等冲突、事务回滚等 M1.5 回归。

Support 测试覆盖：

- 标识提取；
- 证据不足时不选择猜测退款；
- Workflow 分类和受控动作；
- Agent/MCP 工具轨迹与服务编排离线测试。

### 5.1 浏览器点击冒烟（2026-12-19）

使用隔离库 `api_portal_test`、门户 `8013` 和 Support `8020` 实际操作：

1. 打开 `/report`，提交只有订单号的模糊报障，页面显示新工单、`user_report` 标识和 `order/user_provided/portal` 证据。
2. 首次快速重复点击时发现旧前端每次重新生成 `submission_key`，会创建两张工单；已修复为同一表单草稿固定幂等键、提交中禁用按钮、失败重试不换键、成功后清空并生成下一单的新键。
3. 修复后刷新页面并模拟快速双击，只生成一张工单。
4. 在 `/m3` 选择该工单并运行固定 Workflow：4 次工具调用，结论为 `insufficient_evidence/request_more_info`，Run 状态 `blocked`，未触发受控复测；RAG 不可用时页面如实显示连接失败降级。
5. 返回门户 `/report`，工单状态为 `investigating`，详情中可见 Support 回填的 run_id、`blocked`、动作和诊断文本。

动态 Agent 的多轮 MCP 路径由 `scripts/run_m3_eval.py` 对 12 条工单真实调用模型验证；本轮未额外进行浏览器 Agent 按钮点击录屏。

## 6. 复现命令

### 6.1 启动 MySQL 与隔离门户

```powershell
# 如本机 MySQL 已停止
powershell -ExecutionPolicy Bypass -File D:\llm-learning\api-portal\scripts\start-local-mysql.ps1

Set-Location D:\llm-learning\api-portal
$env:DB_NAME = "api_portal_test"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8013
```

### 6.2 播种评测数据

```powershell
Set-Location D:\llm-learning\api-portal
$env:DB_NAME = "api_portal_test"
.\.venv\Scripts\python.exe scripts\seed_m3_eval.py `
  --modes workflow,agent `
  --output D:\llm-learning\support-agent-ticket-rules\data\m3_eval_manifest.json
```

播种会重建隔离评测库，不能对开发库执行。

### 6.3 Workflow 评测

```powershell
Set-Location D:\llm-learning\support-agent-ticket-rules
$env:PORTAL_BASE_URL = "http://127.0.0.1:8013"
$env:M2_DB_PATH = "D:\llm-learning\support-agent-ticket-rules\data\m3_eval_runs.db"
$env:RAG_BASE_URL = "http://127.0.0.1:9"
python scripts\run_m3_eval.py --modes workflow `
  --output-json data\m3_workflow_results.json `
  --output-md docs\M3_WORKFLOW_RESULTS.md
```

### 6.4 Agent 评测

```powershell
Set-Location D:\llm-learning\support-agent-ticket-rules
$env:PORTAL_BASE_URL = "http://127.0.0.1:8013"
$env:M2_DB_PATH = "D:\llm-learning\support-agent-ticket-rules\data\m3_agent_eval_runs.db"
$env:RAG_BASE_URL = "http://127.0.0.1:9"
$env:DEEPSEEK_API_KEY = "从安全渠道注入，不要写入文件"

python scripts\run_m3_eval.py --modes agent `
  --output-json data\m3_agent_results.json `
  --output-md docs\M3_AGENT_RESULTS.md
```

如需从已保存 SQLite 轨迹重算评分而不再次调用模型，可按本次方式读取 `m2_store.list_runs()` 后调用 `run_m3_eval.score_one()`。

## 7. 已知限制与验收建议

1. 评测集为 12 条首版最小集合，尚未达到 20～30 条，也未划分独立留出集。
2. 每 case 每模式仅运行一次，没有 `pass^k` 或稳定性置信区间。
3. 最终评测时 RAG 不可用，结果只能证明失败降级，不能证明知识库成功检索。
4. `/report` 与 `/m3` 已完成核心创建、双击幂等、Workflow 诊断和门户回填的浏览器点击冒烟；接入方确认/验证失败按钮、刷新恢复和 Agent 浏览器按钮仍建议独立验收时补录屏。
5. 开发库 `api_portal` 未迁移；若要演示默认 8010，应先备份并显式执行/触发迁移。
6. `data/` 下包含评测 SQLite 和结果文件，等待验收期间未清理；提交前应决定哪些作为实验证据保留、哪些加入 `.gitignore`。
7. 三个仓库均未 commit、未 push。
