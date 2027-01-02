# Support Agent · 退款工单排障工作台

一笔退款提交超时，后台却显示任务完成。技术支持人员需要判断：请求是否发出？渠道有没有返回最终结果？其他退款是否也受影响？

[工作台实拍](https://github.com/wangyr1116/wangyr1116/blob/main/assets/refund-workbench.png) · 临时沙箱提供 5 张退款工单和 7 个接口案例。可分别核对渠道超时、同额多笔退款、指定退款进度、重试标识冲突和退款归属。启动后，终端会给出同一笔超时退款的商家门户链接。

工作台把任务、渠道响应和日志放在一条时间线上。支持人员可以自行核查，也可以启动 Agent 排障，查看每一步选择的工具和取得的证据，再决定是否同步原单或隔离复测。

**两个演示入口**　[工单调查工作台](https://github.com/wangyr1116/support-agent/tree/delivery/refund-split#体验工作台)（18746）使用临时沙箱，演示付款故障、商家报障、人工查单和隔离复测。[Docker Compose 联调](https://github.com/wangyr1116/api-portal/tree/delivery/refund-split#快速部署推荐)（18020）用于基础诊断、门户与知识库联调、数据恢复。两者均需 Support 和 Portal 的 `delivery/refund-split` 分支，Compose 另配 RAG 的 `main`。

## 从退款申请到人工处置

```mermaid
flowchart TD
    A[商家提交退款] --> B[门户预占额度并写入异步任务]
    B --> C[渠道超时，关联原单建单]
    C --> D[核对订单与退款归属]
    D -->|多笔候选| E[人工选择或纠正]
    E --> D
    D -->|目标明确| F[读取原单和任务快照]
    F --> G[按已有证据选择只读工具]
    G --> H[渠道响应、任务、日志或队列范围]
    H -->|仍有预算且需要补查| G
    H --> I[核对证据并标出缺口]
    I -->|追问| F
    I --> J[规则筛选可用操作]
    J --> K[人工确认后查单同步]
    J --> L[独立测试单复测]
    J --> M[支持人员审核草稿]
    M -->|补充信息| D
    M -->|终态已核实| N[提交处理结果]
    N -->|商家确认| O[已解决]
    N -->|退回重查| D
```

### 多轮混合查证

- **确定目标**　自动工单关联原退款。主动报障缺少退款号时，支持人员可按候选序号选择、纠正。续查会重读记录并校验归属。
- **逐步取证**　程序提供渠道、任务、商家日志和队列范围四类视图。启用模型时，每一步根据已取证据从剩余工具中选择，单次深度调查最多三步。程序为渠道和影响范围预留步数。部分无效选择可重试一次，选路失败时由规则接续。工作台记录每一步由谁选择、哪些证据缺失。
- **追问补证**　追问“那其他单呢”时，系统携带初次调查摘要与最近三轮记录选择只读工具。会话绑定工单、轮次、订单、退款和状态。目标或状态变化后需重新调查。
- **核验与处置**　可选条件审核覆盖原因分析、记录冲突和操作风险等情况。同一模型分两次生成带引用的诊断并逐句复核，中间由程序检查引用和状态。可执行操作由业务规则限定，模型仅能为候选排序。人工确认查单才会同步原单，复测另建测试单。支持人员可以发送追问或进度。核实终态后，由支持人员提交处理结果，商家确认解决或退回重查。

[调查编排](scripts/demo_investigation.py) · [商家时间线](scripts/demo_timeline.py) · [操作字典与测试命令](docs/ACTION_REGISTRY.md)

## 体验工作台

Windows、Python 3.13、MySQL 8.4。将两个仓库的 `delivery/refund-split` 分支放在同级目录，门户目录名为 `api-portal`。确保 PATH 能找到 mysqld.exe。首次下载可在空目录执行下方命令。已有同级仓库时直接进入 Support 目录，从创建虚拟环境开始。

```powershell
git clone --branch delivery/refund-split https://github.com/wangyr1116/api-portal.git
git clone --branch delivery/refund-split https://github.com/wangyr1116/support-agent.git support-agent-ticket-rules
cd support-agent-ticket-rules
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r ../api-portal/requirements.txt "mcp>=1.27,<2" "requests>=2.32,<3"
.\.venv\Scripts\python.exe -B -X utf8 scripts/followup_lab.py --demo
```

打开 [技术支持工作台](http://127.0.0.1:18746/m3)。入口启动临时 MySQL、模拟渠道和门户，仅供可信本机演示。默认不请求模型。演示结束按 Ctrl+C。已有的 Docker Compose 基础诊断入口不包含这个临时沙箱。

默认演示按规则查证。要验证模型选取工具的过程，见[模型演示设置](docs/ACTION_REGISTRY.md)和[真实调用记录](eval/refund_v1/LIVE.md)。模型模式会向外部服务发送演示数据，可能产生费用。

### 双窗口演示

同时打开终端打印的商家门户和上面的技术支持工作台。两边都使用本次启动的临时数据库，停止演示后清空。建议用两个窗口并排操作。

**从模拟付款开始** · [收银台实拍](https://github.com/wangyr1116/wangyr1116/blob/main/assets/checkout.png)

在商家门户展开「订单与付款」，输入金额，选择演示场景，创建订单并模拟付款。

- 正常付款后可申请全额退款。这里使用同步退款沙箱，重复提交返回原退款号。
- 渠道拒绝或响应超时会自动生成故障单。点击「提交技术支持」前，故障单留在商家侧。提交后工作台可以核对订单、金额及首次响应。
- 超时场景模拟渠道已受理但响应丢失。商家点「查询付款结果」后，工作台会显示最新状态，支持人员可以提交处理结果。

[收银台回归脚本](scripts/check_demo_checkout.py)覆盖三种付款结果和并发重复提交。演示运行时，在另一终端执行 `python scripts/check_demo_checkout.py "商家门户地址"`，将地址替换为启动时打印的完整链接。脚本会创建测试订单和两张技术工单。

**从商家主动报障开始**

1. **商家**　点「新建工单」，填写“退款没到账，麻烦查一下”，先不填订单号。
2. **技术支持**　几秒后打开新工单，点「查询退款进度」。缺少订单号时，进入「与商家沟通」，填写追问，点「发送追问或进度」并确认。
3. **商家**　在补充订单号一栏填 `ORDER-FOLLOW`，发送补充信息。
4. **技术支持**　重新查询。订单有两笔同额退款，任选一笔的尾号发给商家核对。商家回复后，支持人员根据回复点选对应退款。
5. **技术支持**　点「填入回复草稿」，核对退款尾号和状态后点「提交处理结果」。系统会核对该工单的查询记录和退款终态。
6. **商家**　可以「确认解决」，也可以「仍有问题，退回重查」。退回后由支持人员再次核对、回复，商家再确认。

[查看双窗口实测中的消息记录](docs/merchant-dialog.png) · [消息和提交校验](scripts/demo_messages.py)

此例由支持人员审核发送，默认无需模型。下面的异步超时工单用于体验日志调查和授权查单。

- **多笔退款**　打开主动报障工单，按序号选择或纠正目标。续查时重新校验退款归属。
- **渠道超时**　查看原单的任务日志和渠道响应。隔离复测另建测试单。确认查单会同步沙箱原单，取消则不发送请求。
- **用户接口**　比较三种 422 错误的修正前后响应。401、403、429、409 仅提供合成样例和核查建议，不代表已接入鉴权或限流。

## 源码与测试

| 关注点 | 实现 | 验证 |
|---|---|---|
| 多笔退款与纠正 | [候选确认](refund_followup.py) | [续查测试](test_refund_followup.py) |
| 追问与只读取证 | [追问上下文](scripts/review_turn.py) · [调查工具](scripts/demo_investigation.py) | [绑定与越权](scripts/test_review_turn.py) |
| 证据与审核 | [条件审核](scripts/conditional_audit.py) · [时间线](scripts/demo_timeline.py) | [审核测试](scripts/test_conditional_audit.py) · [日志测试](scripts/test_merchant_logs.py) |
| 操作与复测 | [操作筛选](scripts/action_registry.py) · [复测方案](scripts/replay_rules.json) | [规则测试](scripts/test_action_registry.py) · [工单操作](scripts/test_ticket_actions.py) |

## 工作台可靠性验证

一次查单 HTTP 200，能证明另一笔订单的网关断电吗？在固定候选实验中，引用编号校验放过了这句话，真实模型审核将它拒绝。换成自由生成时，程序也误拦了包含“暂勿强制释放预占”的安全提示。

[真实模型调用与失败分析](eval/refund_v1/LIVE.md) · [离线机制验证](eval/refund_v1/README.md) · [冻结工单](eval/refund_v1/cases.psv) · [基础流程对照](docs/baseline-evidence.md)
