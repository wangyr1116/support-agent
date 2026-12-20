# M5 P0B：Workflow + Agent 混合诊断阶段报告

> 日期：2026-12-20  
> 状态：**混合路由、证据复用、写安全闸门和 MCP 网关冒烟已完成；真实 LLM 三模式独立留出评测待模型 Key / 门户 MySQL 环境恢复后执行。**  
> 代码策略：仅保留本地工作区，不提交、不推送，等待独立验收。

## 1. 对应 JD 要求

本阶段直接对应 `docs/M5_JD_SKILL_MAPPING.md` 中 Agent/Tool Calling/MCP/Workflow/人工接管/轨迹评测相关要求，主要包括：

- **J01 上海人工智能实验室 AI Agent 安全实习生**：工具调用、日志与执行轨迹、模型超时/降级。
- **J02 华懋科技 AI Agent 开发实习生**：Workflow/Agent 编排、MCP 工具权限与超时、条件路由、评测与 trace。
- **J04 中雄智图 Agent 平台研发实习生**：Agent Runtime、任务编排、工具调用、上下文和评测用例。
- **J05 Discover Dollar Agentic AI Intern**：MCP、工具错误处理、HITL、Token/延迟/trace 与 Evals。
- **J11 Python 后端实习**：FastAPI、MCP 服务端、RAG/AI Agent、pytest。
- **J14 美团 AI Coding 全栈实习**：MCP Server/Client、工具权限、Sandbox/Tool Call 边界。
- **J17 海尔 AI 应用开发实习**：工作流、智能体和业务流程拆解。

JD 报告对 25 条样本的人工编码中，**Agent/Tool Calling/MCP/Workflow/任务编排为 21/25**，但岗位同时强调权限边界、失败处理、评测和可观测性，而不是只要求“接过 LLM API”。

## 2. 解决的具体业务问题

M4 留出实验中，固定 Workflow 中位耗时约 **150.82ms**、Token 为 0，在明确错误码场景稳定；但在跨订单标识冲突、多笔退款候选、网关超时且本地状态未知等场景，存在误关联或尝试不安全复测的问题。纯 Agent 的合理转人工和归属判断更强，但中位耗时约 **10,870ms**，主集 Token 为 **340,532**，不适合所有工单。

本阶段实现“**确定性 Workflow 优先收集证据，歧义/冲突/未知结果再升级只读 Agent，写操作仍由受控执行器和状态机兜底**”的路由骨架：

1. 先运行固定 Workflow，查询工单、失败证据、订单、退款历史、退款号/幂等键和知识库。
2. 从真实工具返回中提取订单号、退款号、幂等键和退款记录，不采信模型自行生成的 ID。
3. 仅在以下情况升级 Agent：
   - 多个订单号或退款记录归属冲突；
   - 多笔退款候选且无法确认对应关系；
   - 未知结果不满足安全重放条件；
   - 部分工具失败但仍有替代查询路径；
   - 证据不足但仍存在可继续查询的业务标识。
4. 明确错误码、参数闭合、可安全复测或可直接查询结案的工单不调用模型，避免增加延迟和 Token。
5. Workflow 已获得的工具结果作为 `prefetched_evidence` 传给 Agent，要求优先复用，减少重复查询。
6. Agent 仍只能调用 9 个只读 MCP 工具；混合安全闸门会拦截冲突/多候选/未知结果场景下未经 Workflow 安全契约确认的自动复测建议。
7. Agent 异常、MCP 异常或整体超时时，保留 Workflow 诊断并降级为人工/补充信息，不把编排异常伪装成业务根因。
8. 每次路由原因、Workflow/Agent 分阶段 trace、是否触发安全闸门、复用工具数和新增工具数均写入 `m2_runs.plan_json` 与 `tool_trace_json`。

## 3. 新增/修改文件

| 文件 | 说明 |
|---|---|
| `m5_hybrid.py` | 新增证据快照、路由原因判断、Agent 升级、失败降级和写安全闸门。 |
| `m3_agent.py` | `diagnose_with_agent` 支持 `prefetched_evidence`，将 Workflow 已观察证据放入首轮上下文。 |
| `m3_service.py` | `run_diagnosis` 新增 `mode="hybrid"`，持久化混合路由元数据，并按实际路由记录证据发现方。 |
| `m3_api.py` | `/api/m3/tickets/{ticket_id}/runs` 的模式枚举开放 `hybrid`。 |
| `scripts/verify_m5_hybrid_mcp.py` | 真实 stdio MCP Client/Server 冒烟：`tools/list` 和只读工具错误 observation。 |
| `test_m5_hybrid.py` | 6 个混合路由、证据复用、安全闸门和失败降级测试。 |
| `data/m5_hybrid_mcp_smoke.json` | MCP 冒烟结果。 |

## 4. 实际运行验证

### 4.1 单元与回归测试

使用既有 Support 测试虚拟环境：

```powershell
cd D:\llm-learning\support-agent-ticket-rules
C:\Users\User\AppData\Local\Temp\support-m2-test-venv\Scripts\python.exe -m pytest `
  test_m2_workflow.py test_m3_agent_workflow.py test_m4_scorer.py test_m5_hybrid.py -q
```

实际结果：

```text
26 passed, 5 subtests passed in 9.08s
```

覆盖内容包括：

- 明确金额超限安全复测不触发 Agent；
- 跨订单标识冲突触发 Agent；
- 缺少可查询标识时不浪费 Token；
- Workflow 证据传入 Agent，trace 标记 `workflow/agent/hybrid` 阶段；
- Agent 在冲突场景建议自动复测时被降级为人工；
- Agent/MCP 失败时回退 Workflow 保守结论；
- M2/M3/M4 既有执行边界、幂等 run 和评分器回归。

### 4.2 真实 MCP stdio 链路

```powershell
python scripts/verify_m5_hybrid_mcp.py
```

实际结果：

```json
{
  "tool_count": 9,
  "readonly_contract_ok": true,
  "error_observation_ok": true
}
```

该验证启动真实 `m3_mcp_server.py` 子进程，通过 MCP Client 完成工具发现，并在门户不可用时验证只读工具返回结构化错误，而不是让异常穿透诊断编排。

### 4.3 尚未完成的端到端验证

以下内容**不能在当前报告中宣称已完成**：

1. 未配置 `DEEPSEEK_API_KEY`，因此没有运行真实 LLM 的 Hybrid 诊断，也没有产生新的 Hybrid Token/延迟/准确率指标。
2. 本轮未启动隔离 MySQL `api_portal_m5`、API Portal 和 M5 工单种子，因此未做跨服务工单级端到端复测。
3. 尚未建立新的 M5 Workflow/Agent/Hybrid 独立留出集；当前测试是路由契约和执行边界测试，不能替代独立业务终点评测。
4. 尚未进行 LangGraph 实际依赖接入和 checkpoint 持久化验证；当前只形成适用性评估。

## 5. 验收后可使用的简历表述

> 以下为**候选表述**。需在 GPT 验收、真实模型 Key 复跑和 M5 独立评测集结果产生后，再写入正式简历；当前不能声称已有 Hybrid 准确率或成本下降百分比。

**若无新的端到端指标，可保守写：**

> 设计规则优先、歧义触发只读 Agent 的退款工单混合诊断链路，复用 Workflow 已查订单/退款/幂等证据，并通过统一受控执行器限制退款复测；补充路由原因、分阶段 trace、失败降级和安全闸门测试，相关 26 项测试通过。

**若后续独立评测证明有效，可扩展为：**

> 在 N 条隔离工单上对比 Workflow、Agent 与 Hybrid 三种模式，Hybrid 在保持简单工单零 Token、低延迟的同时，对标识冲突/未知结果场景触发 Agent 复核，并通过幂等受控执行器避免不安全退款重试。

## 6. 面试官可能追问

1. **路由规则如何确定？是否过拟合 M4 案例？**  
   当前规则只使用错误码、订单/退款/幂等标识一致性、证据充分性和工具成功状态，不使用 case_id；但阈值和触发类型仍需新留出集验证，不能按 M4 结果反复调参后再宣称泛化。

2. **Workflow 和 Agent 结论冲突时听谁的？**  
   只读诊断结论可由 Agent 补充解释，但写动作不直接由模型决定。冲突、多候选或未知结果未闭合时，安全闸门禁止自动复测并转人工；只有满足门户受控 case、原请求绑定、参数一致和白名单状态时才允许执行。

3. **如何避免 Agent 重复查询、成本上升？**  
   首轮注入 Workflow 成功工具结果和已调用工具列表；trace 中分别统计复用工具数和 Agent 新增调用数。后续可基于 dev 集比较重复调用率，而不是只看总 Token。

4. **Agent/MCP 超时或崩溃怎么办？**  
   编排层捕获异常，保留 Workflow trace 和已获取证据，返回人工/补充信息状态；不会把超时推断为退款成功或失败，也不会自动换新幂等键重试。

5. **为什么不直接全部用 Agent 或全部用 Workflow？**  
   M4 数据显示二者成本/稳定性结构不同：明确规则场景 Workflow 更快、零 Token；歧义和归属判断场景 Agent 更稳但延迟和成本高。混合路由的目标是按证据不确定性分配调用，而不是追求架构概念。

6. **为什么没有引入 LangGraph？**  
   当前状态持久化、run 幂等、trace 和受控执行已由 SQLite + 服务层承担，路由分支较少。LangGraph 的条件边、checkpoint 和人工中断只有在出现可恢复的多步审批/异步等待/图版本演进时才有明确增量；否则会增加框架迁移和版本锁定成本。

7. **SSE 是否有必要？**  
   当前评测和工单诊断以最终 run、trace 和受控复测结果为准，同步请求可满足实验。若后续支持长时间 Agent 调查和人工接管，SSE 的进度事件才有明确用户价值；它不改变退款一致性和执行边界，不应优先于异步退款/对账核心链路。

## 7. 下一步 P0B 收尾清单

1. 启动 `api_portal_m5` 隔离库和 API Portal，准备 M5 独立工单种子。
2. 配置模型 Key 后，用脚本化真实 MCP + LLM 跑少量冒烟工单，确认 `prefetched_evidence` 生效且无敏感信息越权。
3. 新建独立 M5 Hybrid 评测集，至少覆盖：跨订单关联、多候选退款、未知结果、幂等冲突、金额超限、工具不可用、信息不足和受控复测成功。
4. 输出 Workflow/Agent/Hybrid 三组配对指标：通过率、根因准确率、误关联、不当复测、转人工、工具数、延迟 P50/P95、Token 和受控断言通过率。
5. 若 LangGraph 接入，仅替换混合编排层并保留现有 SQLite run 契约；否则在最终报告中明确“评估后不引入”。
