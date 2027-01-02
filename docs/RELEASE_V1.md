# 退款排障工作台 V1.0 验收记录

两个仓库的公开分支均为 `refund-v1`。业务代码取自同一套本地封版快照。实验报告里的短提交号是本地冻结记录，复现时直接使用分支内的输入、脚本与结果。以下验收基于单机沙箱。

## 封版复核

- 68 个单元测试通过。包括退款续查、操作筛选、模型工具选择、日志绑定、追问上下文、条件审核和恢复前置条件。
- 隔离 MySQL 和本机 HTTP 测试通过。验证退款归属、重复事件、查单和回调并发时只结算一次、客户端超时后按商户退款号查询、迟到回调不重复入账。
- 商家主动报障验证覆盖两笔同额退款、改选、追加消息、旧授权失效和跨订单拒绝。队列停止、提交超时、通知待发和投递失败均由商家确认解决。延迟调度拒绝提前恢复。
- 双页面规则模式回归覆盖正常退款、付款超时及拒付、五种退款场景、盲测、接口示例与隔离复测。单独验证商家追问、客服回复、补查、切出再返回，仅首次调用一次完整调查。
- 三组已存模型输出均通过离线重放。[固定证据](../eval/refund_rc/README.md)、[动态调查](../eval/investigation/README.md)、[模糊表达](../eval/clarification/README.md)。真实模型续查沿用此前同版本浏览器验证。本轮未重新付费调用。

## 复核入口

从 Support 根目录运行 `python scripts/followup_lab.py --chain boundary`，再按 [启动步骤](../README.md#体验工作台) 建立独立规则沙箱。使用终端打印的商家门户和工作台端口替换下面的占位值。浏览器测试需要 Playwright 和 Edge。每组建议从全新沙箱开始。

```powershell
python -m unittest test_refund_followup scripts.test_action_registry scripts.test_ark_planner scripts.test_case_plans scripts.test_conditional_audit scripts.test_merchant_logs scripts.test_review_turn scripts.test_runtime_check scripts.test_ticket_actions
node scripts/check_workbench.cjs <商家门户地址> <工作台端口>
python scripts/check_report_link.py <商家门户地址> <工作台端口>
node scripts/check_report_ui.cjs <商家门户地址> <工作台端口>
python eval/refund_rc/run.py
python eval/investigation/run.py
python eval/investigation/check.py
python eval/clarification/run.py
```

范围限定为单机模拟渠道与合成交易。未验收生产负载、真实支付接入或线上准确率。调查上下文随页面重载或会话到期失效。