# 基础诊断策略与故障实验

[30 条留出工单评测](M4_HOLDOUT_EXPERIMENT_REPORT.md)

以下结果来自基础诊断与故障实验，不覆盖上面的多轮工作台。

在 30 条合成留出工单中，固定流程和纯 Agent 各通过 28 条。11 条需要补充信息或人工介入的工单中，固定流程按预期停止 9 条，Agent 按预期停止 11 条。固定流程的中位耗时为 162 毫秒，Agent 为 10.7 秒。

分库版还用 [7 个故障场景生成的 16 份快照](https://github.com/wangyr1116/api-portal/blob/delivery/refund-split/docs/FAULT_SUITE.md)检查异步工单的分流。全部快照都由固定流程处理。另一次使用真实模型 API 的[四场景实验](https://github.com/wangyr1116/wangyr1116/blob/main/docs/refund-retry-comparison.md)单独比较了固定重试、纯 Agent 和混合模式。
