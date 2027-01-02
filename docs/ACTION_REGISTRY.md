# 沙箱工作台的业务操作字典

在仓库根目录运行 `python -B -X utf8 scripts/followup_lab.py --demo`，访问 http://127.0.0.1:18746/m3 。仅使用合成工单。

操作的标识由 business 和 id 共同组成。退款归属冲突与创建用户时的 HTTP 409 都叫 conflict，仅在各自业务中匹配。scripts/action_registry.json 定义条件和文案，scripts/action_registry.py 负责提取证据、按业务筛选执行器。when 中的字段必须全部匹配，数组表示允许值。不要在字典里放 URL、SQL、密钥或可执行代码。

| 执行器 | 行为 |
| --- | --- |
| view | 切换本单记录标签 |
| focus | 定位候选退款或回复框 |
| draft | 在工作台填写可编辑草稿，不发送 |
| replay | 由 replay_rules.json 限定方案，工作人员点击后执行隔离测试 |
| sync | 仅限指定的本机沙箱工单，确认后向渠道查单，可能更新门户原单 |

退款首轮调查有足够证据、审核未被拦截且有可用复测时，模型可以排序。返回的操作必须与候选集合完全一致，异常时保留规则顺序。用户接口样例使用规则选项。permission 是沙箱操作说明，不提供通用角色认证。

扩展已有操作时添加匹配规则并测试正例和反例。新业务还要接入证据提取、接口授权和执行器。修改规则后重启沙箱服务。测试入口为 python -m unittest scripts.test_action_registry scripts.test_case_plans 。

## 复现与核验

依赖和目录结构见 [README](../README.md)。在同一 Python 环境下，从仓库根目录运行以下命令。第一条覆盖续查、候选过滤、条件审核、工具选择、记录关联和多轮追问。第二条单独启动临时数据库，检查查单成功后迟到的签名回调不会重复结算。

```powershell
.\.venv\Scripts\python.exe -B -X utf8 -m unittest test_refund_followup scripts.test_action_registry scripts.test_ark_planner scripts.test_case_plans scripts.test_conditional_audit scripts.test_merchant_logs scripts.test_review_turn scripts.test_ticket_actions
.\.venv\Scripts\python.exe -B -X utf8 scripts/followup_lab.py --chain query_success
```

工作台初始有五张退款工单和七张用户接口示例。选择「异步退款异常」，取消同步时可在浏览器网络面板确认没有 check-channel 请求。启动隔离复测，核对独立测试单和原单的编号、状态与预占金额。草稿经人工审核后可提交给商家确认，服务端另校验工单、轮次、状态和允许的操作。

默认离线运行，不加载历史模型输出。若需另行验证模型排序，仅在授权使用合成数据时，向当前进程提供自己的 ARK_API_KEY，启动命令追加 `--run --public-data`。这会向外部模型发送合成证据及问题，可能产生费用。勿输入真实数据。模型的调查与排序由 scripts/demo_investigation.py 编排，多轮追问暂存于进程内，重启后失效。
