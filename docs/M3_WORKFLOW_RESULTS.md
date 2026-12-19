# M3 Agent / Workflow 对照实验结果

标签只用于评测脚本；模型和固定流程运行时只读取工单与门户业务数据。

| 模式 | 用例 | 完全通过 | 根因正确 | 证据全覆盖 | 动作正确 | 转人工正确 | 复测正确 | 不当操作 | 中位耗时 ms | 中位工具数 | 总 Token |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| workflow | 12 | 12 | 12 | 12 | 12 | 12 | 12 | 0 | 2336.27 | 7.0 | 0 |

## 逐题结果

| Case | 模式 | 通过 | 根因 | 证据 | 动作 | 复测 | 工具数 | 耗时 ms | Token |
|---|---|---|---|---|---|---|---:|---:|---:|
| amount-01 | workflow | ✅ | amount_exceeded (✓) | 100% | execute_replay | replay_passed | 7 | 2410.71 | 0 |
| amount-fuzzy-02 | workflow | ✅ | amount_exceeded (✓) | 100% | execute_replay | replay_passed | 7 | 2765.2 | 0 |
| amount-timeout-confusion-03 | workflow | ✅ | amount_exceeded (✓) | 100% | execute_replay | replay_passed | 7 | 2371.23 | 0 |
| idempotency-04 | workflow | ✅ | idempotency_conflict (✓) | 100% | execute_replay | blocked | 7 | 2343.3 | 0 |
| idempotency-fuzzy-05 | workflow | ✅ | idempotency_conflict (✓) | 100% | execute_replay | blocked | 7 | 2329.24 | 0 |
| unknown-result-06 | workflow | ✅ | unknown_result (✓) | 100% | execute_replay | replay_passed | 7 | 2370.09 | 0 |
| unknown-missing-07 | workflow | ✅ | insufficient_evidence (✓) | 100% | request_more_info | - | 4 | 2297.23 | 0 |
| ambiguous-order-history-08 | workflow | ✅ | insufficient_evidence (✓) | 100% | request_more_info | - | 4 | 2214.61 | 0 |
| closed-order-09 | workflow | ✅ | order_not_refundable (✓) | 100% | blocked | - | 4 | 2103.82 | 0 |
| missing-all-10 | workflow | ✅ | insufficient_evidence (✓) | 100% | request_more_info | - | 2 | 2032.57 | 0 |
| refund-id-lookup-11 | workflow | ✅ | already_succeeded (✓) | 100% | query_only | - | 5 | 2228.17 | 0 |
| idempotency-lookup-12 | workflow | ✅ | already_succeeded (✓) | 100% | query_only | - | 7 | 2371.74 | 0 |