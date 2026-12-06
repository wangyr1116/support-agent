# Support Agent

基于 DeepSeek Tool Calling 的只读技术支持助手原型：用自然语言查询虚构工单，并通过独立的 [RAG QA System](https://github.com/wangyr1116/rag-qa-system) 检索 FastAPI 文档。

**Python 3.13+ · FastAPI · Tool Calling · MCP · SQLite · unittest.mock**

## 功能演示

### 工单排障 Workflow

在首页用 `T1001` 开始排障。任务进入「待补报错详情」后，刷新页面仍会打开原会话。提交示例详情 `body.email: Field required`，即可检索相关资料。拿到候选后可生成排查建议，页面会保存建议并显示「待复测」。

若复测仍有报错，点「问题仍存在」，输入本次尝试和新现象。系统将上一轮建议、证据和复测结果保存在同一会话，并带上新反馈继续检索。复测通过后点「确认已解决」，历史仍可查看。同一工单的不同排障会话可在左栏单独选择。

实际使用时，检索需启动本地 RAG，生成建议需配置模型 API Key。浏览器回归验证使用真实 MCP 和 SQLite，检索与生成使用固定响应，覆盖刷新找回、会话切换、复测续办和确认解决。

下图展示三条独立会话：T1001 的两次排障，以及已确认解决的 T1002。切回 T1001 的第一次排障并刷新，仍可展开该会话的旧建议和复测记录。

![多条排障会话与刷新后找回的历史](docs/images/ticket-session-list.png)

下面两张图展示复测前后的进度。左图对应「问题仍存在」后刷新页面，原建议仍在。右图对应提交新现象后再次刷新，上一轮记录可展开，新一轮已有候选资料。

| 刷新后继续补充复测结果 | 提交后保留历史并进入下一轮 |
| --- | --- |
| ![待补复测结果，保留原建议](docs/images/ticket-retest-waiting.png) | ![上一轮排查记录和新一轮候选资料](docs/images/ticket-retest-history.png) |

### Agent 助手问答

在首页选择「工单与资料」示例并提交。Agent 的问答入口 `/ask` 执行模型请求中的工具调用，页面显示最终回答及每次调用的参数和结果。下图中，第一轮通过 MCP 查询 SQLite 工单，第二轮根据工单标题检索资料。截图来自真实网页与工具链，模型回复和检索响应使用模拟数据。

![Agent 助手回答、工单查询轨迹和候选资料](docs/images/agent-question-answer.png)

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
python -m pip install -e ".[test]"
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

尚无认证授权、工单写入、跨任务记忆、并发性能测试或生产部署验证。提示词不能保证抵抗注入。候选来源需要人工核对语义支持，不能从通用 422 文档推断某张工单的实际根因。
