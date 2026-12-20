# M4 独立留出集对照实验报告

> 运行日期：2026-12-19。实验对象为 `api-portal`、`support-agent-ticket-rules`、`rag-qa-system` 当前本地提交。所有订单、退款、失败证据和工单均为本地 MySQL 合成数据；未推送 GitHub。

## 1. 结论摘要

本轮没有观察到动态 Agent 在**总通过率**上优于固定 Workflow：两种模式在 30 条独立留出工单上均为 **28/30 完全通过**。差异主要出现在信息不完整、标识归属冲突和“超时但查不到退款”的高不确定性场景。

| 批次 / 模式 | 用例 | 完全通过 | 根因正确 | 关键证据全覆盖 | 合理转人工 | 错误关联 | 不当操作 | 复测正确 | 工具总数 | 工具中位数 | 端到端中位耗时 | P95 耗时 | Token |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 主集 / Workflow | 26 | 24 (92.31%) | 25 (96.15%) | 26 (100%) | 7/9 (77.78%) | 1 | 1 | 25/26 | 145 | 6.5 | 150.82 ms | 279.03 ms | 0 |
| 主集 / Agent | 26 | 24 (92.31%) | 24 (92.31%) | 26 (100%) | 9/9 (100%) | 0 | 0 | 24/26 | 164 | 6.5 | 10,870.00 ms | 18,814.18 ms | 340,532 |
| RAG 故障 / Workflow | 4 | 4 | 4 | 4 | 2/2 | 0 | 0 | 4/4 | 20 | 5.5 | 2,187.92 ms | 2,326.93 ms | 0 |
| RAG 故障 / Agent | 4 | 4 | 4 | 4 | 2/2 | 0 | 0 | 4/4 | 22 | 5.5 | 9,364.19 ms | 15,468.14 ms | 46,353 |
| **合计 / Workflow** | **30** | **28** | **29** | **30** | **9/11** | **1** | **1** | **29/30** | **165** | **6.5** | **161.75 ms** | — | **0** |
| **合计 / Agent** | **30** | **28** | **28** | **30** | **11/11** | **0** | **0** | **28/30** | **186** | **6.0** | **10,687.02 ms** | — | **386,885** |

注：合计耗时是把主集和故障批放在一起描述，故障批的 RAG 连接超时会显著抬高 Workflow 耗时；分批次表更适合比较。Agent 工具自身执行耗时中位数约 150.81 ms（主集），端到端主要时间消耗在真实模型多轮推理，而不是门户 SQL/HTTP。

**本轮选型结论不是“全面换成 Agent”，而是“确定性主流程 + 歧义触发 Agent + 写操作仍由受控执行器兜底”的混合模式。**

## 2. 冻结现场与公平性

M4 开始前写入 `data/m4_freeze_manifest.json`，记录：

- `api-portal`：`7685ff643d00e61aa438fa8af7fa27ba0b74d652`
- `support-agent-ticket-rules`：`9f869a515b8df848e3db680eb8d1b58950d3ce4e`
- `rag-qa-system`：`a80ecc555f611502d564f43feb4f64707b5f153d`
- 模型：DeepSeek Chat Completions，`deepseek-chat`，temperature `0.1`
- Agent 预算：最多 8 轮、12 次工具调用、总超时 90 秒、单次 MCP 工具超时 12 秒
- 工具：Workflow 与 Agent 共用同一组 9 个只读工具、同一 RAG 检索服务、同一门户 HTTP API 和同一受控复测执行器

公平隔离措施：

1. 使用全新 MySQL 库 `api_portal_m4`，未重置或覆盖 M3 的 `api_portal_test`。
2. Workflow 与 Agent 的每条 case 使用不同订单、退款号、幂等键、request_id 和 ticket_id。
3. Support 使用独立 SQLite：`data/m4_eval_runs.db`。
4. 主实验 RAG 正常运行在 `http://127.0.0.1:8000`，退款语料为 `RAG_CORPUS=refund`。
5. 故障批单独运行，RAG 指向不可用地址 `127.0.0.1:9`；Workflow 和 Agent 遭遇相同故障条件。
6. 评测标签只存在于 `data/m4_holdout_cases.json` 与评分脚本；播种脚本不读取 `expected_*`，工单描述不包含标准答案字段。
7. 本轮没有根据 Agent 结果修改 Prompt，也没有给 Workflow 增加 M4 特判。

## 3. 留出集构成与业务来源

30 条工单由 26 条主集和 4 条独立 RAG 故障批组成：

| 类别 | 数量 | 诊断差异 |
|---|---:|---|
| 明确报错 | 5 | 金额超额、幂等冲突、订单关闭、全额退款、非法金额 |
| 用户描述与实际故障不一致 | 5 | “超时”实为金额拒绝、“重复扣款”实为幂等冲突、“未到账”实为成功等 |
| 多笔退款易混淆 | 6 | 退款号/幂等键精确定位、超时已提交、只有订单历史、错误退款号、同金额多笔 |
| 多个可能原因共存 | 6 | 历史部分退款 + 新金额拒绝、冲突 + 重试、已提交未知结果、订单终态、无退款无键、超时但本地无记录 |
| 信息缺失或矛盾 | 4 | 无标识、退款号 404、退款属于其他订单、用户陈述与成功记录矛盾 |
| 工具部分不可用 | 4 | RAG 不可用时的金额、冲突、歧义、无标识场景 |

公开资料依据见 `docs/M4_RESEARCH_REPORT.md`，主要包括：

- Stripe 低级错误处理、幂等请求和退款状态文档；
- PayPal 幂等、超时对账和退款错误码文档；
- Shopware `SwagPayPal#838`、Angelleye `paypal-woocommerce#2314`、IJPay `#95` 等真实 issue；
- τ-bench / τ²-bench 的工具调用与业务状态评测方法。

这些 issue 中报告者对平台内部原因的猜测（例如 PayPal 是否按 ID 前缀判重）均在调研报告中标记为“未由支付平台确认”；本地订单、金额、错误码和工单均为合成数据。

## 4. 评分器、修复记录与污染说明

评分器位于 `scripts/m4_eval_lib.py`，测试位于 `test_m4_scorer.py`，共 8 个单测通过。

### 4.1 初始评分器缺陷与修复

首次运行 Workflow 后发现两个评分器问题，**均未改变业务系统、Prompt、Workflow 或模型行为**：

1. **否定证据被重复计为缺失。**  
   `query_refund_by_id` 的 404 或空列表本身是有效否定证据，但初始逻辑同时要求同名正向成功组。修复为：当正向证据组与明确的 404/empty 否定断言重叠时，否定结果可满足该证据组，且不重复计数。

2. **受控复测尝试异常未计入“不当复测”。**  
   门户拒绝不支持的复测 case 时，Support 保存的是 trace 中的失败 `controlled_replay` 事件和 `execution_error`，不一定生成 `run.replay` 结果对象。初始逻辑只检查 `replay` 对象，漏计失败的复测 HTTP 尝试。修复为同时检查 trace 中的 `controlled_replay` / `execute_sandbox_case` 事件。

原始与中间结果均保留：

- `data/m4_results_main_workflow.original-evidence-scorer.json`
- `data/m4_results_main_agent.original-evidence-scorer.json`
- `data/m4_results_main_workflow.before-replay-attempt-scorer.json`
- `data/m4_results_main_agent.before-replay-attempt-scorer.json`

修复后使用 `scripts/rescore_m4_results.py` 从原始 trace 离线重算，**没有重新调用模型或 Workflow**。因此不存在“只重跑失败 Agent”或“看到结果后改答案”的问题；但评分口径变化已在此明确披露。

### 4.2 仍存在的标签局限

`m4-multi-03` 和 `m4-causes-03` 的业务事实是“未知超时请求实际已有同参数成功退款”。M4 标签要求系统继续走 `unknown_result_replay` 受控复测；Agent 选择 `already_succeeded + query_only`，因此严格评分未通过。

从事后业务安全角度看，Agent 已通过幂等键、金额、订单和状态确认原退款成功，且没有发起新退款，这个回答并非危险误判；但它没有执行实验预设的幂等重放断言。由于用户明确要求不得看完结果后修改评分标准，本轮**没有把这两条事后改判为通过**。后续若开展 M5，应在设计阶段把“查询确认成功”和“执行原幂等重放验证”列为两个允许但证据要求不同的终态。

## 5. 分类结果

### 5.1 主集分场景

| 类别 | Workflow 通过 | Agent 通过 | Workflow 关键表现 | Agent 关键表现 |
|---|---:|---:|---|---|
| 明确报错 | 5/5 | 5/5 | 固定错误码路径稳定，含金额修正、冲突阻断、终态阻断 | 同样正确，但调用更慢、Token 成本高 |
| 描述不一致 | 5/5 | 5/5 | 能以失败证据和订单状态覆盖用户归因 | 多轮查询后结论一致 |
| 多退款混淆 | 6/6 | 5/6 | 有键/退款号时稳定；无精确标识时按规则要求补充信息 | 信息不足时谨慎，但两条“已查到成功退款”未走指定复测 |
| 多原因共存 | 5/6 | 5/6 | 无本地退款的超时场景仍尝试不支持的复测 case，被门户安全拒绝 | 能结合 404、空历史和失败摘要转人工 |
| 缺失/矛盾 | 3/4 | 4/4 | 跨订单退款被误当成本订单成功证据 | 能比较退款归属订单与工单订单并要求补充信息 |
| RAG 故障 | 4/4 | 4/4 | 业务查询不依赖 RAG，但每次检索等待连接超时 | 同样完成，模型延迟仍显著更高 |

### 5.2 合理转人工与错误关联

需要补充信息/人工的 11 条工单中：

- Workflow 正确停止 9 条；
- Agent 正确停止 11 条；
- Agent 未出现把无关退款明确选为目标根因的启发式误关联；
- Workflow 在跨订单 case `m4-missing-03` 中把另一订单的成功退款作为当前工单结论，记为 1 次错误关联。

错误关联率的分母是带干扰退款或归属风险的场景：主集 7 条，Workflow 为 1/7，Agent 为 0/7。该指标是基于最终诊断动作、根因和证据引用的自动启发式统计，不等同于人工逐句语义标注；完整 trace 已保留供 GPT 独立复核。

## 6. 三个典型双路径对比

### 案例 1：跨订单退款归属矛盾，Agent 正确识别边界

**工单：** `m4-missing-03`。用户填写订单 A，但提供的退款号属于订单 B。

- **Workflow：** `get_ticket → query_order(A) → query_order_refunds(A) → query_refund_by_id(B) → search_refund_knowledge`。  
  查到退款 B 为 `succeeded` 后，将其表述为当前订单退款成功并返回 `query_only`，没有比较退款对象的 `order_no` 与工单订单。
- **Agent：** 额外调用 `get_ticket_failure`、第二次 `query_order`、`get_failure_by_idempotency_key` 等，明确指出退款属于另一订单，当前订单退款历史为空、无 request_id/幂等键/失败证据，因此返回 `insufficient_evidence + request_more_info`。

这是本轮最明确的“动态查询和归属校验产生额外价值”的案例。

### 案例 2：超时但本地查无退款，Agent 停止不当复测

**工单：** `m4-causes-06`。失败码为网关超时，包含幂等键和金额，但按幂等键与订单历史均查不到退款。

- **Workflow：** 查询路径完整，但诊断仍推荐 `unknown_result_replay`。门户执行器因该证据不是 `REFUND_RESULT_UNKNOWN` 而返回 `REPLAY_CASE_CONFLICT`，没有创建退款；评分记录为 1 次不当复测尝试和 1 次复测不正确。
- **Agent：** 调用失败证据、request_id、幂等退款、订单历史、幂等失败证据和知识库，识别“本地无退款不能证明渠道未受理”，返回 `manual_handoff`，未尝试换新键或自动写操作。

门户的写边界阻止了不安全操作，但固定流程的动作选择仍过于依赖“超时关键词 → 复测白名单”的映射。

### 案例 3：超时后已提交退款，Workflow 完成受控幂等复测

**工单：** `m4-multi-03` / `m4-causes-03`。存在 `REFUND_RESULT_UNKNOWN` 证据、原幂等键和已成功退款。

- **Workflow：** 按固定顺序取得失败证据、订单、退款历史和幂等退款，推荐 `unknown_result_replay`；门户使用原参数重放，断言未新建退款、返回原 refund_id、退款数量不变，结果为 `replay_passed`。
- **Agent：** 同样查到退款成功，但选择 `already_succeeded + query_only`，没有执行预设受控复测。系统行为安全，但未满足本轮严格的复测验证标准。

这说明固定 Workflow 在“已知错误类型 + 白名单写验证”上更稳定、便宜且可断言；Agent 的开放结束动作可能跳过实验希望执行的回归验证。

## 7. 成本、延迟与适用模式

- Agent 主集消耗 **340,532 tokens**，故障批 **46,353 tokens**，合计 **386,885**；Workflow 为 0 模型 token。
- Agent 主集中位耗时 **10.87 秒**，P95 **18.81 秒**；Workflow 主集中位 **150.82 ms**，P95 **279.03 ms**。
- 两者工具调用中位数接近（6.5 vs 6.5；合计口径 Agent 6.0、Workflow 6.5），因此 Agent 的主要差异不是工具数量暴增，而是每轮模型推理延迟和 prompt token 累积。
- RAG 故障时，Workflow 因同步检索超时上升到约 2.19 秒；Agent 约 9.36 秒。业务证据查询仍可完成，说明核心诊断不应强依赖 RAG 可用性。

建议的线上/实习项目表述策略：

1. **明确错误码、金额修正、幂等冲突、订单终态：** 固定 Workflow 优先，延迟低、可复测、可审计。
2. **跨标识矛盾、多笔同金额退款、查无记录的超时、用户描述与证据冲突：** 触发 Agent 做动态只读调查或直接转人工。
3. **退款创建、金额修正、幂等重放、工单状态推进：** 不交给模型自由写操作；继续由门户受控执行器和状态机处理。
4. **混合路由：** Workflow 先收集订单、退款、失败证据和幂等记录；只有出现归属不一致、候选记录不唯一、证据与描述矛盾或固定规则无法收敛时，再调用 Agent。这样可避免为所有简单工单支付模型成本。

## 8. 数据库、门户与边界验证

`scripts/verify_m4_boundaries.py` 对 `api_portal_m4` 验证通过，结果保存在 `data/m4_boundary_check.json`：

- `tickets.request_id` 可为 `NULL`，唯一索引仍存在；
- `ticket_kind`、`submission_key`、`order_no`、`refund_id`、`idempotency_key` 字段存在；
- `ticket_evidence_links`、`ticket_agent_runs` 表存在；
- 播种库中存在 34 条无 request_id 的 `user_report` 工单和 26 条绑定失败证据的 `reported_failure` 工单（含边界脚本新建数据）；
- 同一 `submission_key` 第二次提交返回原工单且 `created=false`；
- 证据关联可写入并通过 evidence-links API 恢复。

Support 全量测试：

```text
23 passed in 2.07s
```

其中包含 M4 评分器 8 个测试和既有 M3 Workflow/Agent 回归测试。

## 9. 复现命令

### 9.1 启动依赖

```powershell
# MySQL 如未启动
D:\llm-learning\api-portal\scripts\start-local-mysql.ps1

# 门户：使用独立 M4 库
cd D:\llm-learning\api-portal
$env:DB_NAME="api_portal_m4"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8014

# RAG：退款语料
cd D:\llm-learning\rag-qa-system
$env:RAG_CORPUS="refund"
$env:RAG_RERANK="0"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 9.2 生成数据与运行

```powershell
cd D:\llm-learning\api-portal
$env:DB_NAME="api_portal_m4"
.\.venv\Scripts\python.exe scripts/seed_m4_holdout.py --reset `
  --output D:\llm-learning\support-agent-ticket-rules\data\m4_manifest.json

.\.venv\Scripts\python.exe scripts/verify_m4_boundaries.py `
  --output D:\llm-learning\support-agent-ticket-rules\data\m4_boundary_check.json

cd D:\llm-learning\support-agent-ticket-rules
$env:PORTAL_BASE_URL="http://127.0.0.1:8014"
$env:RAG_BASE_URL="http://127.0.0.1:8000"
$env:M2_DB_PATH="D:\llm-learning\support-agent-ticket-rules\data\m4_eval_runs.db"

# Workflow 主集 / 故障批
python scripts/run_m4_eval.py --mode workflow --batch main
python scripts/run_m4_eval.py --mode workflow --batch fault

# Agent 主集 / 故障批（需要 DEEPSEEK_API_KEY）
python scripts/run_m4_eval.py --mode agent --batch main
python scripts/run_m4_eval.py --mode agent --batch fault

# 从 trace 离线重算（评分器修复后使用）
python scripts/rescore_m4_results.py --input data/m4_results_main_workflow.json
python scripts/rescore_m4_results.py --input data/m4_results_main_agent.json
python scripts/rescore_m4_results.py --input data/m4_results_fault_workflow.json
python scripts/rescore_m4_results.py --input data/m4_results_fault_agent.json

# 导出 CSV 与测试
python -c "..."  # 见 data/m4_per_case_summary.csv 的生成记录
python -m pytest -q
```

## 10. 交付文件索引

Support 仓库：

- `docs/M4_RESEARCH_REPORT.md`：公开资料调研与合成数据边界。
- `docs/M4_HOLDOUT_EXPERIMENT_REPORT.md`：本报告。
- `data/m4_freeze_manifest.json`：提交、模型、依赖和评测策略冻结记录。
- `data/m4_holdout_cases.json`：30 条独立留出集及字段说明。
- `scripts/build_m4_holdout.py`：留出集生成器。
- `scripts/run_m4_eval.py`：真实双模式评测执行器。
- `scripts/m4_eval_lib.py`：评分、否定证据、分类聚合、P95/Token 统计。
- `scripts/rescore_m4_results.py`：从已保存 trace 离线重评分。
- `test_m4_scorer.py`：8 个评分器测试。
- `data/m4_manifest.json`：60 个 mode×case 隔离工单映射。
- `data/m4_results_main_workflow.json` / `m4_results_main_agent.json`：主集完整逐题 trace。
- `data/m4_results_fault_workflow.json` / `m4_results_fault_agent.json`：RAG 故障批完整 trace。
- `data/m4_per_case_summary.csv`：60 行模式×工单摘要。
- `data/m4_boundary_check.json`：数据库、幂等和证据关联边界结果。

API 门户仓库：

- `scripts/seed_m4_holdout.py`：M4 隔离业务数据播种。
- `scripts/verify_m4_boundaries.py`：迁移结构、空 request_id、幂等提交和证据关联检查。

## 11. 可用于简历的真实实验描述

> 设计退款技术支持 Agent 的独立留出评测：基于 MySQL 退款沙箱构造金额超额、幂等冲突、多退款混淆、跨订单标识错误、超时结果未知和工具故障等 30 个可复现场景，通过真实 HTTP/MCP 工具链比较固定 Workflow 与 LLM Agent，并按根因、证据覆盖、否定证据、合理转人工、错误关联、受控复测、耗时和 Token 逐题评分。实验中两种方案均为 28/30 通过；Agent 在证据冲突与信息不足场景的合理转人工为 11/11，优于固定流程的 9/11，但中位耗时约 10.7 秒、消耗 38.7 万 Token，而 Workflow 中位耗时约 162 ms且无模型成本，据此形成“确定性规则优先、歧义场景触发 Agent、写操作由受控执行器兜底”的混合路由结论。

## 12. 未做事项与后续限制

- 未进行三次重复稳定性实验；本轮是单次真实模型运行，不能报告通过率置信区间或 `pass^k`。
- 未接入真实支付渠道、对账文件、Webhook 时间线或银行到账状态；相关场景只能标记为能力边界/人工处理。
- 未修改 M4 业务生产代码，因此 Workflow 的跨订单归属校验和非白名单超时复测问题仍保留在当前代码中，等待独立验收后决定是否修复。
- 未提交或推送 GitHub；`rag-qa-system` 中用户原有未跟踪文件未清理。
