# Support Agent · 退款工单排障工作台

一笔退款提交超时，后台却显示任务完成。技术支持人员需要判断：请求是否发出？渠道有没有返回最终结果？其他退款是否也受影响？

工作台把任务、渠道响应和日志放在一条时间线上。支持人员可以自行核查，也可以启动 Agent 排障，查看每一步选择的工具和取得的证据，再决定是否同步原单或隔离复测。

[模拟付款与商家报障](https://github.com/wangyr1116/support-agent/tree/delivery/refund-split#双窗口演示) · [真实模型验证](https://github.com/wangyr1116/support-agent/blob/delivery/refund-split/eval/refund_v1/LIVE.md) · [工作台源码与完整流程](https://github.com/wangyr1116/support-agent/tree/delivery/refund-split) · [离线验证与反例](https://github.com/wangyr1116/support-agent/blob/delivery/refund-split/eval/refund_v1/README.md)

**版本与入口**　当前 main 展示基础工单诊断。[工单调查工作台](https://github.com/wangyr1116/support-agent/tree/delivery/refund-split#体验工作台)（18746）使用临时沙箱，演示付款故障、商家报障、人工查单和隔离复测。[Docker Compose 联调](https://github.com/wangyr1116/api-portal/tree/delivery/refund-split#快速部署推荐)（18020）用于基础诊断、门户与知识库联调、数据恢复。两者均需 Support 和 Portal 的 `delivery/refund-split` 分支，Compose 另配 RAG 的 `main`。

技术支持人员在工作台打开工单后，可以核对订单、退款记录和渠道调用结果，查看相关手册及诊断依据。系统把建议回填到工单，退款的提交、查单和记账由 [API Portal](https://github.com/wangyr1116/api-portal/tree/delivery/refund-split) 负责。

[分库联调版源码](https://github.com/wangyr1116/support-agent/tree/delivery/refund-split) · [RAG 知识库](https://github.com/wangyr1116/rag-qa-system) · [工单对照实验](docs/M4_HOLDOUT_EXPERIMENT_REPORT.md) · [模型调用与重试对照](https://github.com/wangyr1116/wangyr1116/blob/main/docs/refund-retry-comparison.md)

## 如何选择排障方式

- **固定流程**按工单编号提取业务标识，查询订单与退款记录，再从排障手册检索处理规则。
- **只读 Agent** 根据已有证据选择 MCP 工具，补查退款历史或请求更多信息。工具不提供退款和修改金额的权限。
- **混合模式**先执行固定流程，再判断是否需要补查。[分库联调版](https://github.com/wangyr1116/support-agent/tree/delivery/refund-split)对异步退款工单单独处理。结果未知时等待门户查单，订单归属冲突时转人工。门户核实终态后，由接入方确认结案。

## 基础流程对照结果

在 30 条合成留出工单中，固定流程和纯 Agent 各通过 28 条。11 条需要补充信息或人工介入的工单中，固定流程按预期停止 9 条，Agent 按预期停止 11 条。固定流程的中位耗时为 162 毫秒，Agent 为 10.7 秒。

分库版还用 [7 个故障场景生成的 16 份快照](https://github.com/wangyr1116/api-portal/blob/delivery/refund-split/docs/FAULT_SUITE.md)检查异步工单的分流。全部快照都由固定流程处理。另一次使用真实模型 API 的[四场景实验](https://github.com/wangyr1116/wangyr1116/blob/main/docs/refund-retry-comparison.md)单独比较了固定重试、纯 Agent 和混合模式。

## 快速体验

按[分库版 Docker Compose 指南](https://github.com/wangyr1116/api-portal/tree/delivery/refund-split#快速部署推荐)启动三个仓库，在[支持工作台](http://127.0.0.1:18020/m3)打开工单，查看查询记录、文档引用和诊断结果。固定流程无需模型密钥，动态 Agent 需要配置 `DEEPSEEK_API_KEY`。

如使用当前 main，请配套使用 [Portal main 的单库部署指南](https://github.com/wangyr1116/api-portal#快速部署推荐)。

## 核心代码导航

| 模块 | 实现 |
|---|---|
| `m3_agent.py`、`m3_mcp_server.py` | 模型多轮工具调用、MCP 只读工具 |
| `m3_workflow_baseline.py`、`m5_hybrid.py` | 规则诊断和动态路由 |
| `m3_service.py`、`m2_store.py` | 受控执行、回填、诊断持久化 |
| `api.py`、`static/m3.html` | SSE 问答、工作台 |

<details>
<summary>早期版本的跨服务验收与混合诊断记录</summary>

- 混合诊断设计：[`docs/M5_HYBRID_DIAGNOSIS_REPORT.md`](docs/M5_HYBRID_DIAGNOSIS_REPORT.md)
- 跨服务 Trace 报告：[`docs/M5_CROSS_SERVICE_TRACE_REPORT.md`](docs/M5_CROSS_SERVICE_TRACE_REPORT.md)
- Docker Compose 部署与卷恢复报告：[API Portal Docker 验收报告](https://github.com/wangyr1116/api-portal/blob/main/docs/M5_DOCKER_DEPLOYMENT_REPORT.md)

本地一键跨服务验收会自行启动测试服务并使用隔离数据库：

```powershell
python scripts/verify_m5_cross_service_trace.py
```

Docker 多服务启动方式见 API Portal 的 [`compose.m5.yml`](https://github.com/wangyr1116/api-portal/blob/main/compose.m5.yml)；容器内 Support 通过 `http://portal:8010` 访问 Portal、通过 `http://rag:8000` 访问 RAG，诊断会话保存在 `support_data` 命名卷。


</details>

<details>
<summary>详细实验、独立启动及接口文档</summary>

## 功能演示

```mermaid
flowchart LR
    U[接入方报障] --> P[API 门户 / MySQL]
    P <-->|HTTP 工单和回填| S[Support 工作台]
    S --> W[固定 Workflow]
    S --> A[动态 Agent / MCP]
    W --> R[RAG 检索]
    A --> R
    W --> E[受控复测]
    A --> E
    E --> P
    S --> D[SQLite 排障历史]
```

### Agent 与 Workflow：实测选型

在 RAG 正常运行的条件下，两种模式分别处理相同的 12 个沙箱开发/验收场景，涵盖明确错误码、结果未知、幂等冲突以及证据不足。

| 指标 | 固定 Workflow | 动态 Agent |
|---|---:|---:|
| 完全通过 | 12/12 | 12/12 |
| 中位耗时 | 369 ms | 7503 ms |
| 工具次数中位数 | 7 | 5.5 |
| 工具调用总数 | 68 | 71 |
| 总模型 Token | 0 | 147,658 |

当前样本中 Workflow 已覆盖所有已知场景，Agent 未带来通过率提升，总工具调用数和耗时更高。Agent 展示了根据证据改变查询顺序和停止时机的能力，但其在未见过的复杂工单上的收益仍需独立留出集验证。明确且成熟的排障规则优先采用 Workflow；动态模式供调查路径难以预先枚举的工单探索。两种模式共用受控复测和持久化机制。

[独立验收及逐题轨迹](docs/M3_FINAL_VERIFICATION.md) · [架构与工具调用](docs/M3_ARCHITECTURE.md) · [开源业务调研](docs/M3_RESEARCH_REPORT.md)

### 三服务联动演示

先按门户 README 启动 MySQL、初始化表并准备测试订单。分别在三个 PowerShell 窗口启动门户（8010）、RAG（8000，设置 `RAG_CORPUS=refund`）、Support（8020）。Support 启动命令：

```powershell
$env:PORTAL_BASE_URL='http://127.0.0.1:8010'
$env:RAG_BASE_URL='http://127.0.0.1:8000'
# 动态 Agent 需要在本机配置 DEEPSEEK_API_KEY
uv run uvicorn api:app --host 127.0.0.1 --port 8020
```

1. 在门户 [主动报障](http://127.0.0.1:8010/report) 提交“退款超时，不确定是否成功”，只填订单号，观察证据不足时的补充信息建议。
2. 在 [Support 工作台](http://127.0.0.1:8020/m3) 选择工单，分别运行固定或动态诊断，查看工具轨迹与结果。
3. 在门户首页制造超额退款并提交关联失败证据的工单，再执行诊断。查看隔离复测、结果回填及接入方确认。

### 模糊工单与 Agent/Workflow 对照（M3）

M3 与 [API 门户](https://github.com/wangyr1116/api-portal) 的主动报障流程联动：接入方既可以从明确失败记录建单，也可以在门户 `/report` 仅凭自然语言、订单号、退款号、请求编号或幂等键提交 `user_report` 工单。门户允许 `request_id` 为空，使用 `submission_key` 保证同一次主动报障重试幂等，并通过 `ticket_evidence_links` 保存初始标识、用户补充证据和调查发现的证据。

Support 工作台地址为 <http://127.0.0.1:8020/m3>，支持选择固定 Workflow 或动态 Agent，查看诊断结论、证据、工具轨迹、耗时、Token 和受控复测结果。动态 Agent 通过真实 MCP Client 调用 `m3_mcp_server.py` 暴露的 9 个只读工具；Agent 只能建议白名单复测 case，真实退款重放、幂等、事务、行锁和工单状态迁移仍由门户执行器保护。

```powershell
# 1. 门户使用隔离评测库启动（先按门户 README 启动 3307 MySQL）
cd D:\llm-learning\api-portal
$env:DB_NAME="api_portal_test"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8013

# 2. 另开终端，进入门户目录并重新设置 DB_NAME 后播种
# 会重建 api_portal_test，禁止对开发库执行
cd D:\llm-learning\api-portal
$env:DB_NAME="api_portal_test"
.\.venv\Scripts\python.exe scripts\seed_m3_eval.py `
  --modes workflow,agent `
  --output D:\llm-learning\support-agent-ticket-rules\data\m3_eval_manifest.json

# 3. 运行 Workflow / Agent 评测
cd D:\llm-learning\support-agent-ticket-rules
$env:PORTAL_BASE_URL="http://127.0.0.1:8013"
$env:M2_DB_PATH="D:\llm-learning\support-agent-ticket-rules\data\m3_eval_runs.db"
$env:RAG_BASE_URL="http://127.0.0.1:8000"   # 若不启动 RAG，可指向不可用端口并如实记录降级

python scripts\run_m3_eval.py --modes workflow `
  --output-json data\m3_workflow_results.json `
  --output-md docs\M3_WORKFLOW_RESULTS.md

$env:M2_DB_PATH="D:\llm-learning\support-agent-ticket-rules\data\m3_agent_eval_runs.db"
$env:DEEPSEEK_API_KEY="从本机安全注入，不要写入仓库"
python scripts\run_m3_eval.py --modes agent `
  --output-json data\m3_agent_results.json `
  --output-md docs\M3_AGENT_RESULTS.md
```

当前首版为 12 条开发/验收集；最新结果、bad case、架构和源码级调研见：

独立验收已使用正常运行的退款 RAG 重新执行两种模式，结果见 `docs/M3_FINAL_VERIFICATION.md`。原有降级实验仍保留供对照。调查中发现的失败证据可记录为关联证据，自动复测要求工单已绑定该失败请求。

- `docs/M3_EXPERIMENT_REPORT.md`
- `docs/M3_ARCHITECTURE.md`
- `docs/M3_RESEARCH_REPORT.md`
- `docs/M3_DELIVERY.md`

### 退款接入支持（M2）

联动 [API 接入门户](https://github.com/wangyr1116/api-portal) 与 [RAG 服务](https://github.com/wangyr1116/rag-qa-system)：从门户工单自动取得失败证据，查询订单和退款历史，按固定策略选择隔离复测、原幂等键重放或阻断。门户通过 HTTP 复测入口调用退款业务函数并返回断言；SQLite 保存 run、工具轨迹与待回填结果，稳定 run_id 支持重试回填。配置模型密钥时生成诊断解释，执行决策仍由代码控制。

先按门户 README 启动 MySQL 与门户（8010），再以 `RAG_CORPUS=refund` 启动 RAG（8000）。在 Support 目录运行：

```powershell
$env:PORTAL_BASE_URL='http://127.0.0.1:8010'
$env:RAG_BASE_URL='http://127.0.0.1:8000'
uv run uvicorn api:app --host 127.0.0.1 --port 8020
```

打开 http://127.0.0.1:8020/m2 选择工单并执行排障，随后在 http://127.0.0.1:8010/m2 查看回填及确认。模型可选，当前 MCP 工具封装与固定 M2 Workflow 分别提供调用能力，复测使用本地合成数据。

### 工单排障 Workflow

在首页用 `T1001` 开始排障。任务进入「待补报错详情」后，刷新页面仍会打开原会话。提交示例详情 `body.email: Field required`，即可检索相关资料。拿到候选后可生成排查建议，页面会保存建议并显示「待复测」。

也可以新建一条 T1001 会话，输入请求编号，再点「查请求日志并检索」。`req-001` 对应缺少 email，`req-002` 对应 email 格式错误。两条记录来自仓库自带的模拟日志，以工单号和请求编号匹配。找到证据后，系统保存来源和报错，再用报错检索文档。输入未知编号时会提示手动补充详情，当前会话仍停在待补阶段。建议通过原有「生成排查建议」按钮生成。点「修正测试请求并复测」会应用字段别名规则，并向本服务的隔离测试接口 `POST /demo/replay/users` 发起 HTTP 请求：req-001 将 `email_address` 映射为 `email` 后收到 200，req-002 会收到真实的 422 校验响应，req-003 因缺少真实邮箱值直接转人工补充。测试接口只做参数校验、不写用户数据，工单仍由用户确认解决。

自动复测结果（含 HTTP 状态码和响应体）会写入当前会话，刷新后仍可查看；`req-003` 缺少真实邮箱值时返回 `need_input` 并转人工补充，不自动编造值。系统会先区分字段缺失、格式错误、未知字段、鉴权/权限、连接超时、限流和资源状态冲突：只有已配置字段映射且不缺真实值的请求才自动修正并复测，其余返回对应的人工处理方向。自由问答 Agent 可通过 `find_request_evidence` 与 `replay_request_fix` 调用同一套分类规则；页面复测默认走 HTTP 执行器，Python 函数也可通过 `replay_mode="local"` 切换为离线 Pydantic 校验。HTTP 复测只访问本地隔离测试端点，不是线上重放、真实业务写入或旧客户端代码修复；彻底修复旧客户端仍需修改客户端发数字段。本地服务未启动时返回 `http_endpoint_unavailable`。离线验证可运行 `python test_request_replay.py`。

若复测仍有报错，点「问题仍存在」，输入本次尝试和新现象。系统将上一轮建议、证据和复测结果保存在同一会话，并带上新反馈继续检索。复测通过后点「确认已解决」，历史仍可查看。同一工单的不同排障会话可在左栏单独选择。

实际使用时，检索需启动本地 RAG，生成建议需配置模型 API Key。浏览器回归验证使用真实 MCP 和 SQLite，检索与生成使用固定响应，覆盖刷新找回、会话切换、复测续办和确认解决。

下图展示三条独立会话：T1001 的两次排障，以及已确认解决的 T1002。切回 T1001 的第一次排障并刷新，仍可展开该会话的旧建议和复测记录。

![多条排障会话与刷新后找回的历史](docs/images/ticket-session-list.png)

下面两张图展示复测前后的进度。左图对应「问题仍存在」后刷新页面，原建议仍在。右图对应提交新现象后再次刷新，上一轮记录可展开，新一轮已有候选资料。

| 刷新后继续补充复测结果 | 提交后保留历史并进入下一轮 |
| --- | --- |
| ![待补复测结果，保留原建议](docs/images/ticket-retest-waiting.png) | ![上一轮排查记录和新一轮候选资料](docs/images/ticket-retest-history.png) |

### Agent 助手问答

在首页选择「工单与资料」示例并提交。页面通过 `POST /ask/stream` 接收流式回答和工具结果。`POST /ask` 也可用于一次性读取 JSON。下图中，第一轮通过 MCP 查询 SQLite 工单，第二轮根据工单标题检索资料。截图来自真实网页与工具链，模型回复和检索响应使用模拟数据。

![Agent 助手回答、工单查询轨迹和候选资料](docs/images/agent-question-answer.png)

#### 流式问答

浏览器提交一次问题，FastAPI 在同一个 HTTP 响应中发送 SSE 事件。模型生成的文本增量随到随显示。工具调用的参数分片先在服务端拼接，收到完整的模型轮次后再执行工具。前端收到工具结果时更新轨迹，收到最终结果时结束加载。连接中断时会保留已显示的内容和已收到的工具记录。

启动服务并配置模型 API Key 后，在首页提交一个问题。打开浏览器开发者工具的 Network，可以看到一条 `POST /ask/stream` 请求和陆续到达的 SSE 事件。当前交互由浏览器提交问题，服务端持续返回结果，SSE 能覆盖这条单向响应链路。

离线验证可运行 `python test_agent_stream.py`，覆盖模型工具参数分片、中文增量以及缺少结束信号的中断场景。


#### 本地演示：SSE 断流和 HTTP 自动复测

先停掉占用 8001 端口的普通服务。在已安装依赖的 Support Agent 目录运行：

```bat
python init_ticket_db.py
python demo_stream_replay.py
```

打开 <http://127.0.0.1:8001/>。演示使用固定模型文字和检索资料，工单走本地 MCP，排障会话存在临时 SQLite 数据库中。刷新可以恢复会话；停止演示服务后这些演示会话会清理。

1. **正常流式。** 在「助手问答」输入「演示流式」并提交。先看到「已收到你的问题。」，约一秒后看到剩余文字。浏览器开发者工具的 Network 中，本次问答有一条 `POST /ask/stream` 请求。
2. **模拟上游断流。** 再提交「演示断流」。先显示第一段文字，随后页面保留这段内容并提示回答未完成。这一条模拟模型流提前结束，浏览器仍能收到 FastAPI 的失败事件。也可在首段出现后，用 Network 的 Offline 模式测试浏览器侧断开，试完恢复在线。
3. **自动复测成功。** 在「工单排障」新建 T1001 会话，输入 `req-001`，点「查请求日志并检索」，再点「修正测试请求并复测」。页面应显示 `email_address → email` 和本地 HTTP 200。刷新后可查看这次复测结果。
4. **复测失败与人工补充。** 各新建一条 T1001 会话，重复上一步。使用 `req-002` 应看到 HTTP 422，使用 `req-003` 应收到补充邮箱的提示。另用未知编号可验证查无日志时仍能手动提交详情。

##### 用测试接口实际生成一条 422 日志

保持演示服务运行，打开 <http://127.0.0.1:8001/docs>，找到 `POST /demo/test/users/{ticket_id}`。点 **Try it out**，填 `T1001`，把请求体改为下面这份测试数据后点 **Execute**：

```json
{"email_address": "demo@example.test"}
```

这次 POST 会被 FastAPI 的请求模型拒绝。响应是 HTTP 422，响应体里的 `request_id` 与响应头 `X-Request-ID` 是同一个刚生成的编号。复制它，回首页新建 T1001 会话，点「查请求日志并检索」。证据来源显示「本地校验日志」。继续点「修正测试请求并复测」，观察 HTTP 200，再刷新查看保存的结果。

用 `{"email":"invalid"}` 或 `{}` 各发一次测试请求，可以复现修正后仍需人工处理的两种情况：前者复测返回 HTTP 422，后者提示补值，未发出 HTTP 复测请求。每个新生成的编号用一条新排障会话验证。

只有这条测试入口的请求校验错误会被采集。记录以服务端生成的请求编号为主键，并绑定工单编号，保存在 SQLite 的 `request_validation_logs` 表。仅保留复测需要的演示字段，复测接口本身的 422 不会再次采集。旧的 `req-001` 等固定示例可用于离线对照。演示模式的日志与会话会随临时数据库清理。

真实模型联调时，使用上面的普通启动命令并配置自己的模型密钥。若调整了本地服务端口，在启动前把 `DEMO_REPLAY_URL` 指向对应的 `http://127.0.0.1:<端口>/demo/replay/users`。

#### T1001 正常与超时对照

同一个问题「先查询 T1001，再根据工单标题检索相关 FastAPI 资料」通过 `POST /ask` 执行两次：

| 场景 | 工单工具 | 资料工具 | 接口返回的工具轨迹 |
| --- | --- | --- | --- |
| 正常检索 | T1001，处理中 | 返回 1 条示例资料 | 工单成功、检索成功 |
| 注入检索超时 | T1001，处理中 | 资料检索请求超时 | 保留工单结果、检索失败 |

初始化演示数据库后，在 Windows CMD 中运行：

```bat
.venv\Scripts\python.exe init_ticket_db.py
.venv\Scripts\python.exe demo_ticket_paths.py
```

脚本实跑 FastAPI、Agent 工具分发、MCP 子进程和 SQLite。模型响应和 RAG HTTP 响应由脚本模拟，因此可离线复现。展示重点是超时发生后，接口仍保留先前的工单结果与后续工具的失败原因。

| 输入示例 | 预期工具路径 |
| --- | --- |
| 查询 T1001 的状态，只查工单 | `get_ticket` → 回答 |
| 列出所有待处理的工单 | `list_tickets` → 回答 |
| HTTPException 应该 raise 还是 return？ | `search_docs` → 回答 |
| 先查询 T1001，再根据工单标题检索资料 | `get_ticket` → 后续轮次 `search_docs` → 回答 |

路径由模型决定，表中不是硬编码流程；参数合法不保证调用符合用户意图。工单均为虚构数据，不支持创建、修改或查看处理记录。

网页展示最终回答、已完成的工具调用参数与结果，以及检索候选正文；不是实时流式跟踪。

## 调用链

```mermaid
flowchart LR
    U[网页或终端输入] --> A[run_agent]
    A --> M[DeepSeek 决策]
    M --> J[JSON 解析与白名单分发]
    J --> T[MCP 工单工具子进程]
    T --> D[只读 SQLite 查询]
    J --> R[RAG search 接口]
    D --> H[记录结果并追加 tool 消息]
    R --> H
    H --> M
    M --> F[最终回答与工具记录]
```

模型提出工具名和参数，Python 执行真实函数，通过 `tool_call_id` 回传结果。同次任务内累积消息，新提交重新开始，不支持跨任务记忆。

## 快速启动（Windows CMD）

需要 Python 3.13 或以上：

```bat
git clone https://github.com/wangyr1116/support-agent.git
cd support-agent
python -m venv .venv
.venv\Scripts\activate
python -m pip install -e .
python init_ticket_db.py
set "DEEPSEEK_API_KEY=your-api-key"
python -m uvicorn api:app --host 127.0.0.1 --port 8001 --reload
```

访问 <http://127.0.0.1:8001/> 或 <http://127.0.0.1:8001/docs>。示例按钮只填入问题；提交非空问题通常调用付费模型 API。也可运行 `python agent.py` 使用终端。

密钥只放本地环境变量，代码不自动读取 `.env`。依赖尚未完整锁定，不保证不同安装时间得到相同版本。

初始化脚本生成本地 `tickets.db`。工单查询由客户端通过 stdio 启动 MCP 子进程，服务端以只读模式查询 SQLite，支持按编号和按状态筛选。初始化后可执行 `python ticket_mcp_client.py` 单独验证工单查询。

### 资料检索：另启 RAG 服务

仅查询工单不需要 RAG。检索资料需要在另一个终端、RAG 自己的环境中启动：

```bat
cd rag-qa-system
uv sync --locked
set "RAG_DOCUMENT_DIR=knowledge\fastapi_expanded"
set "RAG_CHUNKING=markdown_tokens"
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

请将目录替换为实际克隆位置。Agent 请求 `http://127.0.0.1:8000/search`，不调用 RAG 的生成接口；Embedding 首次加载可能需要下载。

## 接口与结果

`POST /ticket-tasks` 创建固定排障任务。请求参数校验类工单（如 T1001、T1003）缺少报错详情时先进入等待状态，连接类工单 T1002 则直接检索。重新运行初始化脚本可为旧工单库补上分类。会话进度及历史写入本地 `agent_tasks.db`，排障过程中原工单保持只读。

服务日志按问答请求 ID 或排障任务 ID 记录关键事件，包括模型调用耗时、上游提供的总 token 数、工具执行结果和检索耗时。日志省略原始工具参数和结果正文，网页仍可查看当前请求的工具轨迹。

#### 开发联调中的两次故障

- **会话列表返回 500。** 旧实验草稿只保存了工单编号和状态，列表用下标读取不存在的标题触发了 `KeyError`。改用缺省标题，验证旧草稿和新会话能在同一列表正常显示。
- **恢复任务返回 500。** 检索函数的返回语句误缩进到超时重试分支，首次检索成功时返回了 `None`。把返回语句移到分支外后，用临时任务和本地 RAG 复测，恢复接口返回 HTTP 200 和 3 条候选资料。

| 接口 | 用途 |
| --- | --- |
| `GET /ticket-tasks`、`GET /ticket-tasks/{task_id}` | 列出会话和读取某次排障进度 |
| `POST /ticket-tasks/{task_id}/detail` | 保存报错详情并开始检索 |
| `POST /ticket-tasks/{task_id}/request-evidence` | 按 request_id 关联请求日志并进入检索 |
| `POST /ticket-tasks/{task_id}/demo-retest?mode=http` | 修正演示请求后调用本地测试接口复测，并持久化状态码与响应 |
| `POST /demo/replay/users` | 隔离的 HTTP 复测端点，仅校验请求体，不写业务数据 |
| `POST /ticket-tasks/{task_id}/resume` | 继续尚未完成的检索 |
| `POST /ticket-tasks/{task_id}/advice` | 使用已保存的候选生成建议 |
| `POST /ticket-tasks/{task_id}/unresolved`、`POST /ticket-tasks/{task_id}/retest` | 等待并接收复测信息，归档上一轮后继续 |
| `POST /ticket-tasks/{task_id}/resolve` | 用户复测后确认解决 |

检索成功只表示候选资料已保存，排障是否解决由用户确认。会话入口面向本地单人演示。

首次检索超时后，剩余预算达到门槛才重试一次。HTTP 超时用于控制连接和读取等待，检索预算用于决定是否重试。

`POST /ask` 请求：

```json
{"question": "查询 T1001 的状态，只查工单，不需要检索资料。"}
```

返回结构示意，回答文字由模型生成：

```json
{
  "ok": true,
  "data": "T1001 当前处理中。",
  "error": null,
  "tool_calls": [
    {
      "round": 1,
      "name": "get_ticket",
      "arguments_json": "{\"ticket_id\":\"T1001\"}",
      "result": {
        "ok": true,
        "data": {"ticket_id": "T1001", "title": "FastAPI 接口返回 422", "status": "处理中"},
        "error": null
      }
    }
  ]
}
```

- Agent 的 `data` 是回答字符串，工具的 `data` 是业务数据；工具失败也回传模型。
- 外层 `ok=true` 表示流程产出了非空回答，不等于答案已核验或所有工具成功。
- 缺少 `question` 返回请求校验 422；空白问题由 Agent 拒绝。已处理的业务失败仍返回 HTTP 200，需要读取 `ok`。
- 工具记录仅含已执行并返回结果的调用，不包含被上限拦截的调用。网页使用纯文本显示，不渲染 Markdown。

## 执行边界

| 控制 | 当前行为 |
| --- | --- |
| 模型请求 | 最多 4 轮；第 4 轮可直接回答，但不再执行该轮工具 |
| 工具执行 | 每次任务最多尝试 4 次，工具失败也计数 |
| 输出长度 | 每轮 `max_tokens=1024`；检测到长度截断即停止，不执行该轮工具 |
| 参数 | JSON 解析、字典检查、工具白名单、参数签名及工具内部值检查 |
| 响应 | 检查外层对象、choices、候选及 message；未覆盖所有嵌套工具结构 |
| 网络 | 模型与 RAG 请求分别处理相关异常；没有自动重试 |

`search_docs` 的 `top_k` 默认 3，接受 1–10 的整数，不接受布尔值。接口使用同步 `def` 路由调用同步请求链。

## 离线模拟验证

```bat
python test_agent_answer.py
python test_agent_workflow.py
python test_round_limit.py
python test_api.py
```

`unittest.mock` 替换模型请求，不需要真实密钥或启动 RAG，不产生模型调用费用。上限测试仍执行真实的本地虚构工单函数。覆盖正常回答、部分畸形外层响应、两种执行上限，以及接口调用参数和返回值。

`test_agent_workflow.py` 同时模拟模型和 RAG 的 HTTP 响应，实际运行工具分发与结果回传。它检查三轮流程中的工单、检索参数、工具调用 ID，以及 RAG 成功、超时、HTTP 错误和无效 JSON 时的结构化结果。

部分 Starlette/httpx 版本组合可能出现弃用提示；完整依赖未锁定，兼容性以实际环境为准。场景与证据边界见 [验证记录](docs/validation.md)。

## 文件导航

| 文件 | 职责 |
| --- | --- |
| `agent.py` | 有界循环、消息回传与终端入口 |
| `api.py` / `static/index.html` | HTTP 接口与网页 |
| `tool_specs.py` | 模型读取的工具说明 |
| `tool_calling.py` / `dispatcher.py` | JSON 解析、白名单分发与调用 |
| `tools.py` | 三个只读工具与 RAG 接入 |
| `test_*.py` | 离线模拟验证 |

## 范围与限制

学习原型，展示页面由 AI 辅助编写。不声明生产可用或自主故障恢复。

工单写入和状态变更由 Portal 管理。尚无认证授权、跨任务记忆、并发性能测试或生产部署验证。提示词不能保证抵抗注入。候选来源需要人工核对语义支持，不能从通用 422 文档推断某张工单的实际根因。

追加冒烟：使用真实 DeepSeek 模型对一条自然语言模糊工单执行混合诊断，Workflow 预取结果后升级 Agent，模型成功完成、复用 4 个成功工具调用、新增 2 次工具调用，未执行复测。该单例不能替代独立三模式评测。

</details>
