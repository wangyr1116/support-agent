# V1.1 · 从商家报障到退款核查

Support 本地标签 refund-workbench-v1.1.0，搭配 Portal 387449d。使用独立 MySQL 沙箱、模拟渠道和真实模型。基线 refund-workflow-baseline-fe2fabb 固定在 fe2fabb。未修改门户资金逻辑、Workflow 规则分支或远端版本。

## 业务验收

商家创建订单、模拟付款、申请两笔 30 元退款，第一笔正常，第二笔提交超时。商家先描述问题再补订单号。技术人员改选退款，只说金额时保留两笔，补充“后申请的那笔”后模型推荐第一项。测试拒绝推荐并重新选定最新记录，确认后启动调查。

首次调查读取原退款状态和提交 HTTP 504，原因分析复核通过。商家继续询问，客服回复后定向查询其他退款，切换工单再返回，完整调查请求共一次。技术人员授权查单同步、提交结果，商家确认解决。双页浏览器脚本通过。此案例检验业务流程，未计算模型总体正确率。

## 诊断如何形成

1. [调查工具](../scripts/demo_investigation.py)保留提交与查单方向。Agent 在渠道、范围、任务、日志中选路，预留渠道和范围。任务重试、死信或缺少执行记录时，允许多读一次互补视图。总计最多四个不同工具，额外读取由程序约束。没有新增资金操作。
2. 工作台主标题仍来自运行信号判定，模型给出候选故障点。匹配时显示核对通过。提交超时与退款失败分别表达。
3. [条件复核](../scripts/conditional_audit.py)触发时，模型选择本单证据编号及核查方向。程序固定带上 E1 原单，按 E2.n 读取第 n 条渠道响应，按 E3.n 读取第 n 条任务。编号只在这次快照有效。建议限定为核对原单、核对日志、人工核实。模型不能通过附加文字修改事实，非法编号和越权建议被拒绝。另一轮请求复核相关性，未通过时展示人工核对提示。
4. 语义表达仍影响候选路由和加审触发。资金操作由独立的权限和状态校验控制。此次没有将旧的自由文本审核评分移植到结构化版本。

## 验收方法

在 Support 根目录按 [启动说明](../README.md#体验工作台) 建立全新演示沙箱。真实模型模式需要本机已有的模型配置，只使用模拟工单。浏览器验收会在临时库创建订单与工单。

- 单元测试共 74 项通过，包括错引、未知编号、越权建议、原单失败与查单任务成功并存、定向补查上限。
- [双页浏览器脚本](../scripts/check_report_ui.cjs) 使用 Edge 与 Playwright，参数为门户地址、工作台端口和 --live。
- [历史同稿结果](../eval/audit_pair/README.md) 和 [第一轮修复记录](../eval/audit_release/README.md) 均可从含完整历史的本地 Git 仓库离线重放。

```powershell
python -m unittest scripts.test_action_registry scripts.test_case_plans scripts.test_merchant_logs scripts.test_runtime_check scripts.test_ark_planner test_refund_followup scripts.test_ticket_actions scripts.test_candidate_router scripts.test_review_turn scripts.test_conditional_audit
node scripts/check_report_ui.cjs $portal $supportPort --live
python eval/audit_pair/check.py
python eval/audit_release/run.py
```
