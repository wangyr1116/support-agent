# M5 开源调研与设计映射

> 调研日期：2026-12-20。目的不是复制开源项目代码，而是核实文档与源码中的状态管理、增量索引、工具权限、Webhook 幂等和对账机制，再映射到本项目的小规模 Python/MySQL/SQLite 实现。开源组件许可证以各仓库 LICENSE 为准；本项目只借鉴架构与状态设计，不引入大规模外部服务。

## 1. RAG 文档管理、增量更新与检索

### 1.1 LlamaIndex：doc_id → document_hash 与 upsert/delete

- 仓库：<https://github.com/run-llama/llama_index>
- 已核实源码：`llama-index-core/llama_index/core/ingestion/pipeline.py`
- 官方文档：<https://developers.llamaindex.ai/python/framework/module_guides/loading/ingestion_pipeline/>

源码中的 `DocstoreStrategy` 明确区分：

- `UPSERTS`：按文档 ID 与 hash 判断新增、变更或跳过；
- `DUPLICATES_ONLY`：只做输入去重；
- `UPSERTS_AND_DELETE`：同步删除本轮文档集合中已不存在的旧文档。

`_handle_upserts()` 的关键行为是：

1. 新 `ref_doc_id`：加入待处理节点；
2. 已存在但 hash 变化：先从 docstore/vector store 删除旧文档，再重新切块和嵌入；
3. hash 未变化：直接跳过，避免重复 embedding；
4. `UPSERTS_AND_DELETE` 会计算旧文档 ID 与本轮 ID 集合的差集并删除。

**映射到本项目：** 知识库以稳定 `doc_id` 和 `content_hash` 为幂等键；同一文档内容未变化时不重建 chunk/embedding，内容变化时在一个 SQLite 事务中替换 chunks，再受控重建 FAISS/BM25。当前语料规模小，不引入 Redis/MongoDB/Qdrant。

### 1.2 Haystack：文档存储、元数据过滤与 BM25

- 仓库：<https://github.com/deepset-ai/haystack>
- 已核实源码：`haystack/document_stores/in_memory/document_store.py`
- 官方 API：<https://docs.haystack.deepset.ai/reference/next/document-stores-api>

`InMemoryDocumentStore` 将文档正文、元数据和 BM25 统计保存在同一存储对象中：

- `write_documents(..., policy=DuplicatePolicy.OVERWRITE)` 在覆盖前删除旧文档及其 BM25 统计；
- `filter_documents(filters)` 支持按元数据过滤；
- `bm25_retrieval(query, filters, top_k)` 将过滤条件下推到检索；
- `save_to_disk()` 先序列化完整 JSON 再写文件，`load_from_disk()` 先解析文档再替换内存索引，避免半写入快照直接污染运行态。

**映射到本项目：** chunk 元数据至少包含 `document_id`、`domain`、`source_type`、`source_url`、`version`、`title`、`updated_at`；检索过滤在向量/BM25 候选层统一执行。索引文件采用临时文件 + 原子替换，SQLite 是元数据事实源，FAISS/BM25 是可重建派生索引。

### 1.3 RAGFlow：异步解析、chunk 生命周期与来源追踪

- 仓库：<https://github.com/infiniflow/ragflow>
- 官方 Python API：<https://ragflow.io/docs/python_api_reference>
- 机制说明：<https://doc.holiday/library/ragflow/anatomy-of-ingestion/>

RAGFlow 将上传、文档记录、解析任务、chunk 增强、embedding 和文档引擎写入拆成异步数据面；chunk 具有 `document_id`、`dataset_id`、`content`、重要关键词、问题和可用状态。其完整架构依赖对象存储、任务队列和多种文档解析器，不适合当前单机实习项目直接复制。

**可借鉴边界：**

- 文档与 chunk 是两层实体，删除/更新文档时必须处理其全部 chunks；
- 每个 chunk 保留来源文档、标题和切块序号；
- 文档导入状态与索引状态应可观察；
- PDF/复杂版面解析不是当前 P0 重点，现有 Markdown/文本语料不引入重型解析栈。

## 2. Agent/Workflow 混合诊断、权限与停止条件

### 2.1 LangGraph：显式状态图、条件边、checkpoint 与人在环

- 仓库：<https://github.com/langchain-ai/langgraph>
- 官方文档：<https://python.langchain.com/docs/langgraph>

LangGraph 的核心是 `StateGraph`：Agent 节点决定是否调用工具，工具节点执行后回到 Agent，条件边决定继续循环还是结束；checkpointer 可持久化状态并支持恢复、中断和人工审批。

**映射到本项目：** 不强制引入 LangGraph 依赖。现有 Support 服务已经有 Workflow、Agent、SQLite run/trace 和受控执行器；M5 只增加一个确定性路由层和显式路由原因，避免为图框架重写全部 M1–M4 功能。

### 2.2 τ-bench / τ²-bench：真实业务状态与工具任务评测

- τ-bench：<https://github.com/sierra-research/tau-bench>
- τ²-bench：<https://github.com/sierra-research/tau2-bench>
- 论文：<https://arxiv.org/pdf/2406.12045>

这类评测把 Agent 放入可变更的业务数据库和工具集合中，按最终业务状态、策略符合度和对话完成情况评分，而不是只判断文本相似度。τ²-bench 进一步强调双 Agent、电信/航空等真实业务规则和环境状态。

**映射到本项目：** M5 混合模式评测继续使用隔离 MySQL/SQLite 和可复现播种数据；评分检查退款数量、退款状态、幂等记录、工单状态、复测副作用、转人工和证据覆盖，不能只看最终回答。

### 2.3 确定性流程与动态 Agent 的组合边界

公开工程资料和近期 Agent 状态控制研究共同指向同一模式：固定状态机/规则负责已知 SOP、工具权限和写操作门禁；模型负责信息不完整时的查询选择、歧义比较和补充信息生成。可参考：

- LangGraph 持久化与人在环：<https://python.langchain.com/docs/langgraph>
- 可执行 FSM 对工具调用、状态迁移和停止条件的门禁讨论：<https://arxiv.org/html/2611.10884v1>

M4 本机实验也给出相同方向的证据：Workflow 延迟和成本低，但在跨订单归属冲突、查无退款的超时场景中更容易误关联或尝试不适合的复测；Agent 更谨慎，但所有简单工单都调用模型会产生 10 秒级延迟和数十万 Token。

**M5 路由设计约束：**

- 不按 case 编号、标准答案或固定测试数据路由；
- 路由输入只能是工单字段、已查询证据、错误码、候选数量、标识一致性和工具/模型可用性；
- Workflow 已取得的证据传给 Agent，避免重复只读调用；
- Agent 仍只能调用 MCP 只读工具；
- 退款创建、金额修正、幂等重放和状态推进继续经过门户受控执行器；
- 模型超时、工具失败、RAG 不可用和证据不足均有显式终态。

## 3. 退款状态机、Webhook、幂等与对账

### 3.1 Hyperswitch：退款生命周期、签名 Webhook、重复与乱序

- 仓库：<https://github.com/juspay/hyperswitch>
- 已核实源码路径：
  - `crates/router/src/core/refunds.rs`
  - `crates/diesel_models/src/refund.rs`
  - `crates/api_models/src/refunds.rs`
- 退款文档：<https://docs.hyperswitch.io/integration-guide/payment-suite/refunds>
- Webhook 文档：<https://docs.hyperswitch.io/integration-guide/webhooks>

官方文档明确：

- 退款线网状态包含 `pending`、`succeeded`、`failed`、`review`；
- 每次 Webhook 带有 `event_id`，重试可能重复投递，处理方必须幂等；
- 投递顺序不保证等于事件发生顺序，应比较资源更新时间或状态迁移合法性；
- 回调使用原始请求体和共享密钥计算 HMAC-SHA512，并以恒定时间比较签名；
- 退款可部分退款，但累计金额不能超过可退金额。

**映射到本项目：** 模拟支付平台回调使用 HMAC-SHA256；本地建立 `payment_webhook_events(event_id UNIQUE)`，退款状态更新使用合法迁移和条件更新；回调金额结算与订单累计退款金额放在同一 MySQL 事务。乱序事件不能把 `succeeded` 回退为 `processing/pending`。

### 3.2 Kill Bill：UNKNOWN/PENDING 与 Janitor 主动查询

- 仓库：<https://github.com/killbill/killbill>
- 已核实源码路径：
  - `payment/src/main/java/org/killbill/billing/payment/core/sm/payments/RefundOperation.java`
  - `payment/src/main/java/org/killbill/billing/payment/core/sm/payments/RefundInitiated.java`
  - `payment/src/main/java/org/killbill/billing/payment/core/sm/payments/RefundCompleted.java`
- 支付状态与 Janitor 文档：<https://docs.killbill.io/latest/userguide_payment>

Kill Bill 将支付交易状态与支付聚合状态分开。插件超时、`UNDEFINED` 或异常时交易可能进入 `UNKNOWN`，因为外部操作可能已经成功；PENDING/UNKNOWN 不是终态。Janitor 会通过插件查询接口主动核对，并按退避计划重试；无法确认时保留未知状态并由人工处理。

**映射到本项目：** 退款单增加 `pending/processing/unknown/succeeded/failed` 状态和 `reserved_amount_minor`；外部 HTTP 调用在数据库事务外执行。后台对账任务扫描长期 `processing/unknown` 记录，调用模拟支付查询接口；成功才结算已退金额，明确失败才释放预占，无法确认则保留预占并转人工。

### 3.3 Stripe/PayPal：幂等重试、超时对账和退款状态

- Stripe 低级错误处理：<https://docs.stripe.com/error-low-level>
- Stripe 幂等键：<https://docs.stripe.com/api/idempotent_requests>
- Stripe 退款状态：<https://docs.stripe.com/refunds>
- PayPal 幂等：<https://developer.paypal.com/api/rest/reference/idempotency/>
- PayPal 超时处理：<https://www.paypal.com/in/cshelp/article/how-do-i-handle-paypal-api-timeouts-and-internal-server-error-messages-ts1444>

关键事实：网络超时或 5xx 后不能假设外部请求未发生；应使用相同幂等键安全重试，并通过查询/对账确认最终状态。幂等键相同但请求参数不同应被拒绝，不能复用同一键执行不同退款。

## 4. 本项目不引入的组件

- 不因为“开源系统都有”就引入 Kafka、Redis、Kubernetes、Elasticsearch 或微服务拆分；当前数据量和单机评测用 SQLite/MySQL、FAISS、BM25 与后台轮询即可证明状态设计。
- 不复制 RAGFlow/Hyperswitch/Kill Bill 源码；只参考状态、约束和接口语义。
- 不把模拟支付平台称为真实渠道接入；所有订单、退款、回调和签名密钥均为本地合成测试数据。
- M5 实验标准答案不得写入工单描述、模型 Prompt 或工具返回；评测标签仅存在于评测集和评分器。
