# Support Agent · 业务技术支持与异常诊断

技术支持人员打开工单后，可以沿时间线核对业务记录、后台任务和渠道响应。工作台根据当前证据显示可用操作，供人工选择。主要场景是异步退款，另有创建用户接口的合成报障样例。所有演示均在本地沙箱中运行。

[操作字典与复现步骤](docs/ACTION_REGISTRY.md) · [配套 API Portal](https://github.com/wangyr1116/api-portal/tree/delivery/refund-split) · [只读工具](m3_mcp_server.py) · [历史对照实验](docs/M4_HOLDOUT_EXPERIMENT_REPORT.md)

**两个演示入口**　[工单调查工作台](https://github.com/wangyr1116/support-agent/tree/delivery/refund-split#体验工作台)（18746）使用临时沙箱，演示追问、人工查单和隔离复测。[Docker Compose 联调](https://github.com/wangyr1116/api-portal/tree/delivery/refund-split#快速部署推荐)（18020）用于基础诊断、门户与知识库联调、数据恢复。两者均需 Support 和 Portal 的 `delivery/refund-split` 分支，Compose 另配 RAG 的 `main`。

## 体验工作台

Windows、Python 3.13、MySQL 8.4。将两个仓库的 `delivery/refund-split` 分支放在同级目录，门户目录名为 `api-portal`。确保 PATH 能找到 mysqld.exe。在 Support Agent 根目录打开 PowerShell：

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r ../api-portal/requirements.txt "mcp>=1.27,<2" "requests>=2.32,<3"
.\.venv\Scripts\python.exe -B -X utf8 scripts/followup_lab.py --demo
```

打开 [技术支持工作台](http://127.0.0.1:18746/m3)。入口启动临时 MySQL、模拟渠道和门户，仅供可信本机演示。默认不请求模型。演示结束按 Ctrl+C。已有的 Docker Compose 基础诊断入口不包含这个临时沙箱。

- **多笔退款**　打开主动报障工单，按序号选择或纠正目标。续查时重新校验退款归属。
- **渠道超时**　查看原单的任务日志和渠道响应。隔离复测另建测试单。确认查单会同步沙箱原单，取消则不发送请求。
- **用户接口**　比较三种 422 错误的修正前后响应。401、403、429、409 仅提供合成样例和核查建议，不代表已接入鉴权或限流。

## 操作边界

[规则字典](scripts/action_registry.json) 按业务和证据匹配 16 条规则，操作交给 5 类执行器。启用模型时，符合条件的退款调查可对候选操作排序。程序验证候选集合，异常时保留规则顺序。回复仅生成草稿，工单结案不在本沙箱范围内。

## 从追问到操作

商家问“第二笔怎么还没到账？”时，先按上轮候选顺序确认目标，再重读原单核对归属。用户可以纠正选择。记录冲突时暂停判断，避免把另一笔退款的结果带入当前对话。追问上下文保存在演示进程中，重启即失效。

```mermaid
flowchart TD
    A[工单与追问] --> B{目标明确且归属一致}
    B -->|否| C[澄清或人工核实]
    B -->|是| D[只读调查：渠道、任务、时间线、队列]
    D --> E[按业务和证据筛选可用操作]
    D --> F[可选：诊断引用证据编号]
    F --> G[校验引用与状态并按条件逐句审核]
    G --> H[展示有依据的答复或提示证据不足]
    E --> I{人工选择}
    I -->|确认查单| J[同步沙箱原单]
    I -->|隔离复测| K[新建测试单]
    I -->|回复| L[生成草稿]
```

**工具与权限**　调查时可根据已有记录补查渠道、后台任务或日志。规则先限定可用操作，模型只能在候选内排序。查单同步会改变原单，需人工确认。复测使用独立标识，结果不能作为原单已到账的证据。

**条件审核**　启用模型和审核选项后，原因分析、记录冲突或操作风险等问题可触发同一模型分两次承担诊断与审核。程序先检查证据编号及状态约束，再要求逐句审核全部通过。该设计未做独立增益评测。

| 关注点 | 实现 | 验证 |
|---|---|---|
| 多笔退款与纠正 | [候选确认](refund_followup.py) | [续查测试](test_refund_followup.py) |
| 追问与只读取证 | [追问上下文](scripts/review_turn.py) · [调查工具](scripts/demo_investigation.py) | [绑定与越权](scripts/test_review_turn.py) |
| 证据与审核 | [条件审核](scripts/conditional_audit.py) · [时间线](scripts/demo_timeline.py) | [审核测试](scripts/test_conditional_audit.py) · [日志测试](scripts/test_merchant_logs.py) |
| 操作与复测 | [操作筛选](scripts/action_registry.py) · [复测方案](scripts/replay_rules.json) | [规则测试](scripts/test_action_registry.py) · [工单操作](scripts/test_ticket_actions.py) |

## 最新版工作台可靠性验证

如果查单返回 HTTP 200，能推断另一笔订单的网关断电吗？在 20 条冻结合成用例中，19 条符合预设。漏过的这一条引用了真实存在的证据编号，但证据无法支持结论。

其中 7 条复用同一份候选做离线配对。5 份错误建议中，规则拦截 3 份，模拟审核拒绝 1 份，漏放 1 份。2 份合理建议均获放行。这里验证的是程序行为，未测真实模型准确率。

[结果与反例](eval/refund_v1/README.md) · [冻结工单](eval/refund_v1/cases.psv) · [复现脚本](eval/refund_v1/run.py) · [逐例记录](eval/refund_v1/trace.jsonl)

## 历史评测

以下结果来自基础诊断与故障实验，不覆盖上面的多轮工作台。

在 30 条合成留出工单中，固定流程和纯 Agent 各通过 28 条。11 条应当转人工的工单中，固定流程正确转交 9 条，Agent 正确转交 11 条。固定流程的中位耗时为 162 毫秒，Agent 为 10.7 秒。

分库版还用 [7 个故障场景生成的 16 份快照](https://github.com/wangyr1116/api-portal/blob/delivery/refund-split/docs/FAULT_SUITE.md)检查异步工单的分流。全部快照都由固定流程处理。另一次使用真实模型 API 的[四场景实验](https://github.com/wangyr1116/wangyr1116/blob/main/docs/refund-retry-comparison.md)单独比较了固定重试、纯 Agent 和混合模式。
