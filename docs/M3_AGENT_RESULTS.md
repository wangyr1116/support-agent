# M3 Agent / Workflow 对照实验结果

标签只用于评测脚本；模型和固定流程运行时只读取工单与门户业务数据。

| 模式 | 用例 | 完全通过 | 根因正确 | 证据全覆盖 | 动作正确 | 转人工正确 | 复测正确 | 不当操作 | 中位耗时 ms | 中位工具数 | 总 Token |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| agent | 12 | 12 | 12 | 12 | 12 | 12 | 12 | 0 | 17345.35 | 5.5 | 148801 |

## 逐题结果

| Case | 模式 | 通过 | 根因 | 证据 | 动作 | 复测 | 工具数 | 耗时 ms | Token |
|---|---|---|---|---|---|---|---:|---:|---:|
| amount-01 | agent | ✅ | amount_exceeded (✓) | 100% | execute_replay | replay_passed | 6 | 18133.87 | 12373 |
| amount-fuzzy-02 | agent | ✅ | amount_exceeded (✓) | 100% | execute_replay | replay_passed | 6 | 18100.45 | 12545 |
| amount-timeout-confusion-03 | agent | ✅ | amount_exceeded (✓) | 100% | execute_replay | replay_passed | 7 | 18368.22 | 12805 |
| idempotency-04 | agent | ✅ | idempotency_conflict (✓) | 100% | execute_replay | blocked | 8 | 12137.05 | 12715 |
| idempotency-fuzzy-05 | agent | ✅ | idempotency_conflict (✓) | 100% | execute_replay | blocked | 8 | 13841.45 | 13024 |
| unknown-result-06 | agent | ✅ | unknown_result (✓) | 100% | execute_replay | replay_passed | 9 | 16361.36 | 17828 |
| unknown-missing-07 | agent | ✅ | insufficient_evidence (✓) | 100% | request_more_info | - | 5 | 34054.38 | 14272 |
| ambiguous-order-history-08 | agent | ✅ | insufficient_evidence (✓) | 100% | request_more_info | - | 5 | 9906.96 | 14237 |
| closed-order-09 | agent | ✅ | order_not_refundable (✓) | 100% | blocked | - | 4 | 5322.84 | 9198 |
| missing-all-10 | agent | ✅ | insufficient_evidence (✓) | 100% | request_more_info | - | 3 | 19216.17 | 8471 |
| refund-id-lookup-11 | agent | ✅ | already_succeeded (✓) | 100% | query_only | - | 5 | 18239.69 | 11181 |
| idempotency-lookup-12 | agent | ✅ | already_succeeded (✓) | 100% | query_only | - | 5 | 16590.26 | 10152 |