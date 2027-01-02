# 退款排障工作台功能与验证索引

[V1.2 诊断与语义复核](AGENT_V12.md) · 下表为 V1.1 基线，真实模型 PAY 退款调查与追问已在 V1.2 调整。

本地 feature/refund-clarification 基于 Support 8416e63，配套 Portal 387449d。下表按工作台实际入口组织。V1.0 已有验收见[发布记录](RELEASE_V1.md)，[V1.1 验收](RELEASE_V11.md)覆盖候选推荐、结构化取证、条件审核和商家结案。

|环节|商家或技术人员能做什么|实现与验证入口|
|---|---|---|
|订单与收银台|建单、模拟支付、核对拒付和超时、查询原付款、部分或全额退款。请求标识由系统填写|Portal static/checkout.js、scripts/check_demo_checkout.py（Support）|
|退款一致性|订单行锁、预占、幂等、退款单和 Outbox 同事务。Worker 租约领取，重试、退避、死信重放。查单、回调、对账通过原单终态保护避免重复结算|Portal app/m5_async_refunds.py、app/m5_jobs.py、scripts/verify_refund_boundary.py|
|故障与进度|按步骤查看入库、领取、提交和结果。区分消费停止、尚未到期、提交超时、通知待发、投递失败，可盲测。调查使用可见运行记录|[场景演示](WORKSPACE_FLOW.md)、[运行信号](../eval/refund_rc/README.md)|
|工单来源|双窗口中付款异常先留单，商家选择提交。退款异常从进度页建单，也能自主报障。常规 M5 服务另有结果未知自动建单|[流程](WORKSPACE_FLOW.md)、[门户说明](https://github.com/wangyr1116/api-portal/tree/refund-v1)|
|多笔归属|补订单、按金额和尾号筛选、候选改选、确认绑定。新分支支持人员输入限定范围的复杂描述后模型推荐，仍需确认。无匹配、歧义、服务异常时保留选择|[路由](../scripts/candidate_router.py)、[续查](../refund_followup.py)、[浏览器回归](../scripts/check_report_ui.cjs)|
|动态调查|按工单读取任务、渠道响应、日志、队列范围，结合请求标识和商家时间线核对。区分规则模式与真实模型模式|[probe、runtime_check](../scripts/demo_investigation.py)、[时间线](../scripts/demo_timeline.py)|
|条件审核|真实模型演示入口开启 LAB_AUDIT。特定未决异常或任务冲突触发首轮复核，有关原因、冲突、风险的追问也可触发。模型选记录编号与核查方向，程序从快照填入事实，同模型另一次请求复核。运行信号分类另走 runtime_check|[触发和判定](../scripts/conditional_audit.py)、[旧版诊断评测](../eval/audit_pair/README.md)|
|追问与上下文|客服与商家对话和技术补查分开。同单沿用调查，定向查证，改选、记录变化时重新核验|[追问](../scripts/review_turn.py)、[对话](../scripts/demo_messages.py)|
|人工处置|核对原单后授权查单同步。达到恢复条件后才能补跑原任务。延迟未到期应等待。更新原单和隔离复测分开|[动作筛选](../scripts/action_registry.py)、[执行](../scripts/demo_investigation.py)|
|接口示例|核对请求、响应、建议和复测条件，支持部分接口隔离复测。付款核对、接口示例不共用退款审核链路|[方案](../scripts/case_plans.py)、[界面](../static/m3.html)|
|结果交接|技术人员回复、提交处理结果，商家确认解决或退回重查|[交接验收](../scripts/check_report_ui.cjs)|

## 哪些数据可以一起看

- [候选表述](../eval/clarification/README.md) 14/16 来自旧独立推荐实验。新版验证了两笔 30 元、补充时间描述、取消改选的浏览器流程，尚未重测整组命中率。
- [动态调查](../eval/investigation/README.md) 10 张工单、[固定信号](../eval/refund_rc/README.md) 16 组、[历史审核](../eval/refund_v1/LIVE.md) 与[旧版同稿审核](../eval/audit_pair/README.md) 检查的是不同环节，不能相加。
- 旧 30 张 Workflow / Agent 对照与当前工作台分开。MCP、知识库检索、Docker Compose 属于另一联调入口。当前双窗口不要求启动 RAG，也没有证据说明每次调查都调用 MCP 或知识库。
