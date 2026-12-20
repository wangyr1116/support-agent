# M5 岗位 JD 调研与升级优先级映射

> 调研日期：2026-12-20。样本为公开搜索可访问的 25 条岗位/招聘转载页，其中 20 条为实习、日常实习或 Working Student 岗位，5 条为相关全职岗位，用于补充支付、消息队列和对账等生产级要求。以下频次为人工多标签编码，不是招聘平台全量统计；BOSS/智联等页面可能随登录态、反爬和岗位下线变化，引用时以原始 URL 为准。

## 1. JD 样本

| ID | 岗位 | 公司/来源 | 类型 | 与本项目相关的明确要求 | 链接 |
|---|---|---|---|---|---|
| J01 | AI Agent 安全实习生 | 上海人工智能实验室 | 实习 | Python、Linux/Git、Docker Compose、多服务部署、模型 API/工具调用、日志与执行轨迹、自动化评测 | <https://www.shlab.org.cn/joinus/detail/7707582570679339307?mode=campus&subject=7619221867426433326> |
| J02 | AI Agent 开发实习生（LLM 生产落地） | 华懋科技东阳研究院/猎聘 | 实习 | LangGraph、条件边/检查点/超时熔断降级、MCP 工具权限与超时、RAG 切块/混合检索/rerank/向量库、faithfulness 等评测、trace 回放、Docker/FastAPI | <https://www.liepin.com/lptjob/87352483/> |
| J03 | AI Agent 工程师实习岗 | 上海迅廷/BOSS | 实习 | Python/Java/Go、LangChain、工具调用/流程编排、Redis、Docker、问题排查与性能优化 | <https://m.zhipin.com/job_detail/1621b6ee6df23a2e0nJy3Nu7FVBT.html> |
| J04 | AI Agent 平台研发实习生 | 中雄智图/国聘 | 实习 | Agent Runtime、任务编排、工具调用、上下文/记忆、MCP/Function Calling、评测用例、日志分析、LangChain/LangGraph | <https://www.iguopin.com/job/detail?id=224741911968091715> |
| J05 | AI Engineer Intern, Agentic AI | Discover Dollar/Techstars | 海外实习 | Python 异步/REST、LangGraph/LangChain、MCP、工具重试/错误处理/HITL、checkpoint、OpenTelemetry/Langfuse、Token/延迟/trace、Evals | <https://jobs.techstars.com/companies/discover-dollar/jobs/96407049-ai-engineer-intern> |
| J06 | 大模型算法实习生（RAG） | 捷通华声/BOSS | 实习 | 知识库构建、动态知识更新、多源融合、向量/语义检索、评估指标、智能客服 | <https://m.zhipin.com/job_detail/c9b3f71672e9fcef03F42t29F1ZQ.html> |
| J07 | AI 算法工程师（RAG 方向） | 山河智能/智联 | 全职市场参照 | 混合检索、分块/重排/上下文压缩、命中率/MRR/Faithfulness/Answer Relevance、Milvus/Qdrant/ES、RAG 工程化 | <https://m.zhaopin.com/jobs/CC136362810J40854511010.htm> |
| J08 | Python 后端开发工程师 | 星维互动/BOSS | 全职市场参照 | FastAPI/Flask、RESTful、MySQL/PostgreSQL、SQL 优化、asyncio、Docker | <https://m.zhipin.com/job_detail/3260c55d7e2cb3060nF42Nu0ElJZ.html> |
| J09 | Python 后端实习生 | 东莞宝元智动/智联 | 实习 | Django/FastAPI、MySQL 索引/事务/优化、Redis、RESTful、Git/Linux/日志排查、消息队列/Docker/Nginx 加分 | <https://m.zhaopin.com/jobs/CC832181680J40871288305.htm> |
| J10 | Back-end Python Intern | GPA/VagasFlix | 实习 | FastAPI/Django、REST、PostgreSQL/MySQL、Redis/Mongo、RabbitMQ/Kafka/SQS、Docker/CI/CD、日志指标告警、支付/OMS 集成 | <https://vagasflix.com/vaga/desenvolvedora-back-end-python-belford-roxo-rj-gpa-grupo-pao-de-acucar/> |
| J11 | 后端开发实习生（南京） | 测试数据治理平台/校就业网转载 | 实习 | Python/FastAPI、MySQL/PostgreSQL、ORM/迁移、MCP 服务端、RAG/AI Agent、pytest、Celery、Redis、Docker | <https://gsnfu.njfu.edu.cn/jyw/jyxx/sxsx/20261105/i366351.html> |
| J12 | Python AI 应用实习生 | 恒生聚源/企查查 | 实习 | AI Agent、Task Planning/Tool Use/Memory/ReAct、LLM API、LangChain/AutoGen/CrewAI、FastAPI、MySQL/Redis、Docker/Linux | <https://m.qcc.com/jobdetail/508fde6c3b1b2ae49f0e59669af5d7c3.html> |
| J13 | Working Student Backend/Python | cosinuss° | 学生岗位 | Python、API、数据处理、后台任务、Redis、测试、发布/监控/CI | <https://www.cosinuss.com/wp-content/uploads/2026/02/2026_01_python_student_en.pdf> |
| J14 | AI Coding 全栈工程师实习 | 美团 | 实习 | MCP Server/Client、Skill/工具/权限/版本、Sandbox、Tool Call、Agent 架构、Docker/K8s、Python/后端 | <https://zhaopin.meituan.com/web/position/detail?highlightType=campus&jobUnionId=4302562168> |
| J15 | AI Agent 算法实习生 | 合肥人工智能与大数据研究院 | 实习 | MCP/SKILL、结构化数据库/业务系统对接、RAG、复杂文档解析/清洗/召回、LangChain/LlamaIndex、ReAct/Plan-and-Solve | <http://www.ahbys.com/Job.html?cid=175639&jid=318081> |
| J16 | Agent 开发实习生 | 中硅星云/智联 | 实习 | API 服务、LLM API、MCP、Agent 工具调用/上下文、RAG、Milvus/Pinecone/Embedding、关系数据库、Git | <https://m.zhaopin.com/jobs/CCL1507259470J40868095711.htm> |
| J17 | AI 应用开发实习生 | 海尔/卡奥斯 | 实习 | 工作流、智能体、业务拆解、RAG/Agent 场景设计、提示词与代码节点、SaaS 数据连接 | <https://maker.haier.net/client/practicemobile/jobdetail/id/10001515> |
| J18 | 智能体开发工程师实习 | 广州美太/校就业网 | 实习 | 任务规划、工具调用、记忆、API 对接、性能调优、LangGraph/AutoGPT/MCP | <https://career.smbu.edu.cn/detail/job?id=2743908> |
| J19 | 云搜索 AI 研究实习生 | 字节跳动 | 实习 | 向量索引、Milvus/PGVector/FAISS、Agentic RAG/DeepResearch、评测与对齐、复杂多跳可靠性 | <https://jobs.bytedance.com/campus/m/position/detail/7605086760574044469> |
| J20 | AI 实习生（数据工程方向） | 微众信科/猎聘 | 实习 | 多源 ETL、调度/监控、PDF/非结构化解析、向量库索引调优、Milvus/FAISS、Kafka/Airflow | <https://www.liepin.com/lptjob/84796103/> |
| J21 | Python/Java 后端工程师（跨境支付） | 深圳巨乐惠/国家大学生就业平台 | 全职市场参照 | 支付状态机、Webhook HMAC、防重放、接口幂等、Outbox/Saga、超时兜底、Redis 锁、MQ 死信/消费幂等 | <https://www.gj.ncss.cn/student/jobs/An9yS1UZMNiNboaYJLqgU6/detail.html> |
| J22 | 后端开发（电商支付经验） | 成都迈思/智联 | 全职市场参照 | 订单/退款/对账、OpenAPI、幂等/参数校验、MQ 异步任务/分布式事务/补偿、日志监控、单元/回归测试 | <https://m.zhaopin.com/jobs/CC153170410J41005986702.htm> |
| J23 | 后端工程师（支付体系） | 极佳科技/飞书招聘 | 全职市场参照 | 订单状态机、支付回调/幂等防重、预扣/实扣/冲正、部分退款/补偿、渠道/业务对账、MQ/最终一致性、全链路日志 | <https://gigaai0118.jobs.feishu.cn/index/position/detail/7704205853898049828> |
| J24 | 后端开发实习生-财经业务 | 字节跳动 | 实习 | 支付核心系统、高可用、报警/监控/容灾/降级、领域模型、可扩展系统设计 | <https://jobs.bytedance.com/campus/m/position/detail/7592450051505654021> |
| J25 | 直播钱包支付后台实习 | 字节跳动/牛客 | 实习 | 充值/提现/退款/对账/账户、资金安全、高并发一致性、MySQL/MQ/Redis、分布式架构 | <https://www.nowcoder.com/intern/44440> |

## 2. 高频能力统计（25 条多标签人工编码）

| 能力簇 | 约命中岗位数 | 对当前项目的含义 |
|---|---:|---|
| Python / API / 后端基础 | 25 | 已具备 FastAPI、Pydantic、HTTP/SSE、MySQL/SQLite 基础，需要继续用测试和真实运行证明。 |
| MySQL/PostgreSQL、事务、索引、状态持久化 | 21 | 退款行锁、幂等表、工单/会话表是核心面试素材；M5 应补异步状态机和对账表。 |
| RAG、知识库、混合检索、重排、引用/效果评测 | 20 | 已有 BM25+向量+RRF+Cross-Encoder，但缺动态增删改、文档元数据、持久化一致性和 100 题级评测。 |
| Agent/Tool Calling/MCP/Workflow/任务编排 | 21 | 已有 MCP、固定 Workflow、动态 Agent、受控复测；M5 应补可解释混合路由和成本/质量对照。 |
| 评测、日志、Trace、失败回放、可观测性 | 13 | M4 已有逐题 trace/Token/耗时，但跨门户-Support-RAG 的 request_id 关联和结构化日志仍弱。 |
| 向量库（Milvus/Qdrant/FAISS/pgvector） | 11 | 当前 FAISS 能证明检索原理；只有真实跑通 Qdrant/Milvus 容器、过滤和持久化，才适合写对应关键词。 |
| Redis/缓存/分布式锁 | 12 | 可用于幂等短锁、限流、对账任务锁或队列结果后端；必须有明确业务用途，不能只写“用过 Redis”。 |
| MQ/异步任务/Celery/Kafka/RabbitMQ | 9 | 退款渠道处理、Webhook 重试、对账补偿和知识库索引重建都适合异步化；优先轻量 Redis Queue 或 DB Outbox，不盲目上 Kafka。 |
| Docker/Compose/多服务部署 | 11 | 三服务+MySQL+可选 Redis/Qdrant 的一键启动是简历工程化信号；需健康检查和实际启动记录。 |
| 测试/pytest/自动化回归 | 9 | 已有 Support 23 项、门户测试和 M4 评分器；M5 新增状态机、Webhook、对账、知识库更新测试。 |
| 支付幂等/回调/状态机/对账/补偿 | 7（支付定向样本中高度集中） | 与退款沙箱最匹配，是区别于普通聊天机器人项目的后端差异化亮点。 |

> 统计局限：样本同时包含实习和少量全职 JD，且支付方向使用了定向检索，因此“支付/MQ”比例不能解释为全部实习市场占比；它反映的是“Python 后端 + AI 应用 + 支付交易”复合投递方向的要求。

## 3. 八项升级的优先级、验证与简历表述

### 3.1 动态知识库、文档解析和索引更新

- **对应 JD：** J02、J04、J06、J07、J15、J20。
- **业务问题：** 退款规则、支付平台错误码和内部 SOP 会更新；当前语料主要是静态 Markdown，无法证明新增/修改/删除文档后索引、元数据和引用能一致恢复，也无法按版本、来源、业务域过滤。
- **实现边界：** 文档与 chunk 元数据入库；稳定 `doc_id + content_hash`；文档级替换；FAISS/BM25 派生索引可重建；保留 `source_url/version/domain/source_type/updated_at`；支持 Markdown/TXT 导入，PDF 解析仅在依赖可运行时作为可选导入器。
- **实际验证：** 新增文档后可检索；同内容重复导入不增加 chunk；修改后旧 chunk 被替换；删除后检索不到；重启服务索引和元数据一致；元数据过滤生效；知识库评测集输出 Hit@K/MRR/证据覆盖。
- **验收后简历描述：** “实现退款知识库文档级增量更新与元数据过滤，基于内容哈希、chunk 表和可重建索引保证增删改后的检索一致性，并在 N 题评测集上对比向量、BM25、RRF 与重排策略。”（N 和指标必须使用实跑结果。）
- **面试追问：** 为什么按文档而不是 chunk diff 更新？更新中途失败如何回滚/重建？如何避免旧版本规则被召回？引用如何定位到文档和段落？内容哈希和 chunk_id 如何设计？

### 3.2 Qdrant/Milvus 向量数据库实际应用

- **对应 JD：** J02、J07、J16、J19、J20。
- **优先级判断：** 不把“安装过客户端”当成成果。只有容器或本地服务真实启动、完成 collection 创建、向量写入、元数据过滤、删除更新和重启恢复后，才写入简历。
- **建议选型：** 优先 **Qdrant**：单容器启动成本低于 Milvus 分布式组件，原生 payload filter 和 hybrid 能力与当前规模匹配；保留 FAISS 作为无 Docker 时的测试后端。若 Docker 不可用，则不写 Qdrant，只保留向量检索抽象和 FAISS 结果。
- **实际验证：** 同一评测集分别跑 FAISS 与 Qdrant，比较 Hit@K、P95、启动/重建时间；验证按 `domain/version/source_type` 过滤和删除后立即不可检索。
- **验收后简历描述（仅实跑后）：** “接入 Qdrant 向量库实现 chunk 向量持久化与元数据过滤，对比本地 FAISS 在相同评测集上的检索效果和延迟。”
- **面试追问：** HNSW 参数、过滤下推与后过滤区别、向量维度和距离度量、collection 分片/副本、为什么当前规模不需要 Milvus 集群。

### 3.3 Agent 与 Workflow 混合诊断

- **对应 JD：** J01–J05、J11、J12、J14–J19。
- **业务问题：** M4 已证明固定 Workflow 快且稳定，但在跨订单标识冲突、证据矛盾和信息不足时容易误关联或尝试不适当复测；纯 Agent 成本和延迟高。需要可解释路由，而不是让模型自由决定所有写操作。
- **实现边界：** Workflow 先收集订单、退款、幂等、失败证据；当出现多候选、`order_no` 不一致、状态与证据冲突、否定证据不足、工具失败或低置信度时转 Agent；Agent 仍只读，写操作走门户受控执行器；记录 `route_reason`、复用证据、工具调用、Token 和终态。
- **实际验证：** 新独立留出集或 M4 配对案例上跑 Workflow、Agent、Hybrid 三模式；验证简单明确工单不调用模型，歧义工单进入 Agent，证据不足时停止复测并转人工；路由不能按 case 编号或标准答案。
- **验收后简历描述：** “设计规则优先、歧义触发 Agent 的混合排障路由，复用已查证据并将退款写操作限制在受控执行器；在 N 条隔离工单上对比根因、转人工、误关联、延迟和 Token。”
- **面试追问：** 路由阈值如何确定？如何防止路由规则过拟合评测集？Agent 与 Workflow 结论冲突怎么办？如何避免重复查询？混合模式是否真的降低成本？

### 3.4 退款异步回调、金额预占、结果查询与对账补偿

- **对应 JD：** J21–J25，以及 J10 的支付集成要求。
- **业务问题：** 同步退款请求超时不代表渠道未受理；当前同步沙箱不能完整表达 `processing/unknown`、Webhook 重复/乱序、预占释放和主动对账。
- **实现边界：** 模拟支付渠道；退款创建先预占可退金额；外部调用在数据库事务外；状态机限制非法回退；Webhook 使用 HMAC 签名、`event_id` 唯一约束和乱序保护；定时任务主动查询 `processing/unknown`；明确成功才结算，明确失败释放预占，无法确认保留并转人工。
- **实际验证：** 覆盖超时后成功回调、重复回调、乱序回调、回调签名错误、主动查询成功/失败、对账补偿、预占不超额、重复提交幂等；断言退款数量、订单累计金额、退款状态和事件表。
- **验收后简历描述：** “实现退款预占、异步回调、幂等事件处理和主动对账补偿，通过状态机与条件更新处理超时、重复/乱序通知，保证退款金额和订单累计退款一致。”
- **面试追问：** 预占和实际扣减为何分开？回调和主动查询并发如何更新？UNKNOWN 为什么不能直接失败重试？对账任务重复执行如何幂等？如何避免数据库事务内调用外部 HTTP？

### 3.5 Redis 与异步任务队列

- **对应 JD：** J03、J09–J13、J21–J23、J25。
- **优先级判断：** 必须绑定明确业务负载，不为了关键词空接 Redis。首选两个场景：① 退款状态查询/对账补偿队列与重试退避；② 知识库重建任务队列，避免大文档导入阻塞 HTTP 请求。可使用 Redis + RQ 或 Celery；若本机无法运行 Redis，则用数据库任务表实现 Outbox/调度，并明确“未使用 Redis”。
- **实际验证：** 任务入队、worker 消费、失败重试、重复任务幂等、并发对账锁；记录任务状态和耗时。若使用 Redis，需提供容器启动命令和 `PING`/队列消费证据。
- **验收后简历描述（仅实跑后）：** “使用 Redis 队列异步执行退款状态查询/对账补偿（或知识库索引重建），通过任务幂等键、重试退避和分布式锁避免重复补偿。”
- **面试追问：** 消息重复消费、死信、延迟队列、Redis 锁过期与误删、任务幂等键、为什么不用 Kafka、队列不可用时如何降级。

### 3.6 Docker Compose 多服务部署

- **对应 JD：** J01、J02、J08–J14。
- **业务问题：** 当前依赖本机 Python venv、MySQL 端口、手动启动门户/RAG/Support，验收和换电脑成本高。
- **实现边界：** 稳定后提供 `docker-compose.yml`，至少包含 MySQL、api-portal、rag-service、support-service；Redis/Qdrant 仅在对应功能真实接入后加入；使用健康检查、环境变量、初始化 SQL/播种命令和一键演示说明。
- **实际验证：** 干净卷启动、健康检查通过、三服务互通、核心冒烟脚本通过；记录 `docker compose config`、`ps`、日志和请求结果。
- **验收后简历描述（仅容器实跑后）：** “使用 Docker Compose 编排 MySQL 与三个 Python 服务，配置健康检查、环境变量和初始化脚本，实现一键启动退款排障演示环境。”
- **面试追问：** 容器间服务名、依赖顺序、数据持久化、迁移何时执行、镜像体积、为什么不用 K8s。

### 3.7 结构化日志与跨服务故障追踪

- **对应 JD：** J01、J02、J05、J10、J22–J24。
- **业务问题：** 门户工单、Support run、MCP 工具调用、RAG 检索和退款回调目前靠各自数据关联，缺少统一 `request_id/ticket_id/refund_id/run_id`。
- **实现边界：** JSON 结构化日志；HTTP 中间件生成/透传 `X-Request-ID`；工单和 Agent run 记录关联 ID；不引入重型 ELK 也能按 ID 还原链路。可选 OpenTelemetry，但只有实际导出 trace 才写。
- **实际验证：** 一次工单诊断跨三服务日志可用同一 ID 检索；错误响应不泄漏密钥；M4/M5 trace 与日志字段对应。
- **验收后简历描述：** “为退款工单、Agent 运行和支付回调补充关联 ID 与结构化日志，支持按 request_id/ticket_id/refund_id 回放诊断和补偿链路。”
- **面试追问：** 日志中如何脱敏？trace 和业务事件表的区别？异步任务如何延续 trace？如何定位是模型、工具、RAG 还是支付渠道故障？

### 3.8 LangChain/LangGraph 的实际接入价值

- **对应 JD：** J02、J04、J05、J12、J14–J19。
- **评估结论：** 不建议为了简历关键词把现有 M3/M4 全部重写成 LangGraph。现有 Workflow、MCP Client、SQLite run/trace 和受控复测已经承担状态机职责；全量迁移会引入抽象层和回归风险。
- **可接受接入方式：** 仅在混合路由阶段用 LangGraph 表达“证据收集 → 路由判断 → Workflow/Agent/人工 → 受控复测”的显式图、条件边和 checkpoint；若依赖安装或实际收益不成立，则保留自研轻量状态机，并在面试中说明“评估过但不盲目引入”。
- **实际验证：** 相同工单集上行为不回退，状态可恢复，条件分支可测试；与自研路由比较代码复杂度、延迟和测试稳定性。
- **验收后简历描述（仅真实合入后）：** “使用 LangGraph 条件边/检查点重构混合诊断路由，保留 MCP 只读工具与门户受控写边界。”若未合入，简历只写 Tool Calling/MCP/Workflow，不写 LangGraph。
- **面试追问：** LangGraph 相比手写状态机解决了什么？checkpoint 存在哪？条件边如何测试？框架升级/锁版本风险？为什么不是所有流程都需要 Agent？

## 4. 调整后的实施顺序

1. **M5-P0A：RAG 动态知识库与评测**。先补文档生命周期、元数据、持久化、100 题评测和 Qdrant 可选后端；这是 AI 应用岗最高频且可独立验收的模块。
2. **M5-P0B：Hybrid 诊断**。复用 M4 数据和评分器，增加路由原因、证据复用和三模式对照；不修改 M4 原始结果。
3. **M5-P1A：异步退款、Webhook、预占/对账**。这是后端支付岗最有区分度的业务状态一致性项目。
4. **M5-P1B：Redis/任务队列与结构化关联日志**。只服务于对账重试、索引重建和跨服务排障。
5. **M5-P2：Docker Compose 与演示/教学材料**。功能稳定后再容器化，避免把未验证功能写进部署文件。
6. **LangGraph 作为 P0B 的可选实现实验**，不做无业务收益的整体迁移。

## 5. 简历使用纪律

- 只有测试、真实进程/容器、数据库状态和评测结果均保留后，才加入对应技术关键词。
- 本机单次实验不得写成线上流量、真实支付渠道或生产用户量。
- “了解/调研过”和“实际实现并验证”分开表述；未跑通的 Qdrant、Redis、Docker、LangGraph 不进入技能清单。
- 每条简历描述必须能回答：业务问题、关键表/接口、并发或失败处理、如何验证、指标限制。
