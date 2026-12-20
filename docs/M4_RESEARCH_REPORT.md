# M4 独立留出集调研：真实支付故障与评测方法

> 调研日期：2026-12-19。以下区分“公开资料中的事实”和“本项目构造的合成数据”。GitHub issue 多为开源项目报告，除官方文档明确说明外，不代表支付平台官方确认根因或生产影响。

## 1. 可直接映射的真实故障模式

### 1.1 响应丢失/超时后，服务端可能已经提交

**公开事实：**

- Stripe 高级错误处理文档明确说明：连接关闭或网络错误发生时，客户端无法判断 Stripe 是否收到或执行请求；应在保留窗口内使用**相同幂等键和相同参数**重试；超过窗口仍未知时，应查询对象、检查请求、等待 Webhook 或联系支持，不能换新键重复操作。
  - <https://docs.stripe.com/error-low-level>
  - <https://docs.stripe.com/api/idempotent_requests>
- PayPal 幂等文档给出“捕获支付超时但服务端已捕获”的示例：使用相同 `PayPal-Request-Id` 重试应返回最近状态，而不是再次捕获；同时说明该 header 并非所有 API 都支持，并发同键请求可能一个成功、另一个失败。
  - <https://developer.paypal.com/api/rest/reference/idempotency/>
- PayPal 超时/内部错误帮助文档要求先通过对账或 TransactionSearch 确认是否已有匹配交易；查无匹配时才安全重试。
  - <https://www.paypal.com/in/cshelp/article/how-do-i-handle-paypal-api-timeouts-and-internal-server-error-messages-ts1444>

**真实 issue：**

- Shopware `SwagPayPal#838`（2026-09-23 创建，open）指出 capture、void、refund 请求未发送 `PayPal-Request-Id`；如果 PayPal 完成请求但响应因超时或代理错误丢失，后台重试不是幂等请求，部分退款可能执行两次。issue 同时提到按钮未禁用会放大双击问题。
  - <https://github.com/shopware/SwagPayPal/issues/838>
- IJPay `#95`（2026-11-21 创建，open）报告 PayPal 订单/退款在丢失响应后重试可能重复扣款或重复退款；报告者明确说明验证发生在 PayPal Sandbox，未观察生产影响。
  - <https://github.com/Javen205/IJPay/issues/95>

**用户最初提供的信息：** “退款超时/页面报错/不知道是否成功”，可能只有订单号、本地请求号、幂等键或退款号。

**排查所需证据：** 订单状态、退款历史、按幂等键/退款号/request_id 的精确查询、失败请求上下文、金额和币种、请求创建时间。

**证据如何改变下一步：**

1. 查到同键成功退款：同步原退款单，不创建新退款。
2. 查到同键不同参数冲突：返回冲突，不换键、不改金额后沿用旧键。
3. 查到退款存在但失败上下文不完整：只能查询或转人工，不能补造金额/键。
4. 完全查不到请求和退款：要求补充信息，不能把订单最新退款猜成目标请求。

**最终验证：** 原幂等参数受控重放应返回原退款号、`created=False`、退款数量和订单累计金额不变；或在证据不足时不执行写复测。

**本地合成映射：** `REFUND_RESULT_UNKNOWN` 失败证据 + 已提交的 1 分退款；`unknown_result_replay` 白名单执行器；无 request_id/幂等键的模糊工单。所有订单、退款、错误码均为本地 MySQL 合成数据。

### 1.2 幂等键生成缺陷、同键参数冲突与多次退款

**公开事实：**

- Stripe 幂等文档说明：幂等层会比较新请求参数与原始请求，参数不一致会报错；校验失败或并发执行中的请求可能不保存幂等结果。
- PayPal `PayPal-Request-Id` 文档要求 ID 对每个请求和 API 调用类型唯一，推荐 UUID，并说明服务端返回的是请求当前状态而非原始响应快照。
- PayPal NVP/SOAP 错误码列出多种退款拒绝原因，包括“部分退款金额必须小于等于剩余金额”“部分退款币种必须与原交易一致”“已经全额退款”“部分退款后不能全额退款”“存在拒付/争议”等。
  - <https://developer.paypal.com/api/nvp-soap/errors>

**真实 issue：**

- Angelleye PayPal WooCommerce `#2314`（2026-12-12 创建，open）报告退款请求 ID 在单进程内随机性不足、CLI/长主机名场景可能超长；报告者观察到沙箱返回 `DUPLICATE_REQUEST_ID`，但明确说明“PayPal 是否按前缀比较尚未经 PayPal 确认”。该 issue 还涉及一个订单多个 capture 循环退款时的 ID 唯一性问题。
  - <https://github.com/angelleye/paypal-woocommerce/issues/2314>
- 通用开源项目中存在大量“退款接口缺少幂等/重试产生重复退款”的报告，但不少是教学或小型项目。M4 不把这些低权威仓库作为生产事实，只保留可访问链接作为模式参考，例如：
  - <https://github.com/checkoutOs/checkoutOs/issues/6>
  - <https://github.com/ashutosh887/cleargate/issues/1>

**映射到留出集：**

- 同键不同金额/订单/币种冲突。
- 同一订单多笔小额退款、多个 capture 风格记录，只能靠幂等键、退款号或 source_request_id 定位。
- 用户描述“退了两次”，但数据库实际是多笔合法部分退款；不能在缺少目标键时判定重复退款。

### 1.3 用户描述与真实错误不一致

**公开事实：**

- PayPal 超时帮助文档要求先确认交易是否存在，而不是按用户“超时=未扣款/未退款”的字面描述直接重试。
- PayPal 错误码显示，退款失败可能来自金额上限、币种、订单/退款终态、争议、账户限制等多种业务原因；用户看到的前端提示可能只是“退款失败/系统错误”。
- Stripe 退款文档列出退款可能处于 pending、failed、`declined`、`expired_or_canceled_card`、`insufficient_funds` 等状态；失败资金可能稍后退回余额，状态与用户即时感知存在时间差。
  - <https://docs.stripe.com/refunds>

**排查含义：** 工单自然语言中的“超时”“重复扣款”“没收到退款”是用户归因，不是数据库事实。Agent 必须用错误码、金额上下文、退款状态和订单状态验证或推翻描述。

**本地合成映射：**

- 用户称“超时”，但失败证据是 `REFUND_AMOUNT_EXCEEDED`。
- 用户称“重复退款”，但实际是同键参数冲突，未产生第二笔退款。
- 用户称“退款没到账”，但退款单已 `succeeded`；本地不模拟银行到账延迟，只验证业务状态同步。
- 用户称“系统错误”，实际订单已 `closed/refunded`，门户返回明确不可退原因。

### 1.4 多笔退款、时间差和无法确定归属

**公开事实：**

- Angelleye `#2314` 明确提到一笔订单可能对应多个 capture，退款流程会循环处理多个 capture；这说明“订单 + 退款历史”并不天然唯一标识用户询问的那一次退款。
- PayPal 对账建议使用 TransactionSearch 按时间窗口查找交易，再用 Transaction ID 获取详情；本质是先用候选集合缩小范围，再用精确标识确认。
- Stripe 建议在对象 metadata 中保存本地标识，以便 Webhook/对账对象与本地请求匹配。

**本地能力边界：** 当前沙箱没有渠道交易号、Webhook 事件表、对账文件、退款状态变更时间线和用户设备日志。因此“银行已到账但系统延迟”“渠道异步回调尚未到达”“跨支付渠道对账差异”不能被真实查询证明；这些 case 应标记为能力不足并转人工，不能让模型编造渠道结果。

### 1.5 工具失败、OnCall Agent 与人工批准边界

**公开资料：**

- Anthropic 公开的 Claude on-call 实践描述了只读 MCP 连接器、并行调查、SITREP、人工协同和规则/经验文件；其文章给出的中位首份证据分析时间等是 Anthropic 自身实践数据，不能外推为本项目指标。
  - <https://claude.com/resources/articles/ai-ci-cd-on-call>
- HolmesGPT 是开源事件调查 Agent，提供多数据源工具集和 Agentic loop；项目描述同时提示模型根因需要验证。
  - <https://github.com/HolmesGPT/holmesgpt>
- Grafana OnCall 的 Alert Group 具有 `new/acknowledged/resolved/silenced` 等状态和升级链；M3 调研报告已记录源码位置。M4 继续采用“诊断不等于结案，写操作/状态推进需受控”的映射。
  - <https://github.com/grafana/oncall>

**M4 故障注入范围：** 不模拟任意 SQL 或支付渠道宕机。本轮只把 RAG 检索工具配置为不可用，且 Workflow/Agent 在独立故障批次中使用相同地址、相同超时和相同工单。门户业务工具故障通过“查询不到/404/空列表”等业务否定结果覆盖；门户 5xx、MCP 子进程崩溃和模型非法输出只做少量异常路径，不宣称完整故障注入。

## 2. Agent 评测方法依据

- τ-bench 强调工具调用、政策遵循、多轮交互和最终数据库状态；其论文报告复杂数据库推理、错误参数、规则遵循和复合请求遗漏是常见失败。
  - 论文：<https://arxiv.org/pdf/2406.12045>
  - 源码：<https://github.com/sierra-research/tau-bench>
- τ²-bench 进一步把“用户/接入方也持有信息和操作工具”的协同场景形式化；这与“接入方补充订单号、确认复测结果或验证失败”的工单流程相似。
  - <https://arxiv.org/html/2506.07982v1>

M4 不使用真实用户模拟多轮对话，而是把“需要补充信息”作为终态动作评分；这是单轮诊断评测，不能替代后续多轮信息补充实验。

## 3. 公开事实与合成数据边界

| 内容 | 性质 |
|---|---|
| Stripe/PayPal 的幂等、超时、对账、错误码规则 | 官方文档公开事实 |
| Shopware、IJPay、Angelleye issue 的存在及其报告内容 | 开源 issue 中报告者陈述；除 issue 链接外，本实验未复现其生产问题 |
| τ-bench/τ²-bench 的评测方法 | 论文公开方法 |
| `ORDER-M4-*` 订单、退款号、request_id、错误码、金额、工单描述 | 本地 MySQL/TestClient/HTTP 合成数据 |
| Workflow/Agent 的通过率、耗时、Token、工具数 | 本机单次真实运行结果，不代表生产性能 |
| “银行到账延迟、渠道回调、真实 PayPal/Stripe 沙箱行为” | 本轮未接入，不作为已验证能力 |

## 4. 对 30 条留出集的约束

1. 每条 case 至少映射一个上述来源模式；来源只写在评测标签中，不进入工单描述或模型工具返回。
2. 同一 case 的 Workflow/Agent 使用结构等价但物理隔离的订单和标识，避免退款累计金额、工单状态或复测结果互相污染。
3. 系统没有渠道对账/异步回调证据时，期望动作是 `request_more_info` 或 `manual_handoff`，不能为了提高 Agent 通过率新增答案型工具。
4. 只有工具真实成功返回的记录才能作为正向证据；404、空列表和连接失败必须区分：
   - 精确查询 404 可作为“当前库不存在该标识”的否定证据；
   - 订单退款列表为空只能说明该订单无退款，不能证明请求未发生在其他订单；
   - 工具连接失败不是业务否定证据，应进入工具失败/人工判断。
