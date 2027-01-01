# Support Agent · 业务技术支持与异常诊断

技术支持人员打开工单后，可以沿时间线核对业务记录、后台任务和渠道响应。工作台根据当前证据显示可用操作，供人工选择。主要场景是异步退款，另有创建用户接口的合成报障样例。所有演示均在本地沙箱中运行。

[操作字典与复现步骤](docs/ACTION_REGISTRY.md) · [配套 API Portal](https://github.com/wangyr1116/api-portal/tree/delivery/refund-split) · [只读工具](m3_mcp_server.py) · [历史对照实验](docs/M4_HOLDOUT_EXPERIMENT_REPORT.md)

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

## 历史评测

在 30 条合成留出工单中，固定流程和纯 Agent 各通过 28 条。11 条应当转人工的工单中，固定流程正确转交 9 条，Agent 正确转交 11 条。固定流程的中位耗时为 162 毫秒，Agent 为 10.7 秒。

分库版还用 [7 个故障场景生成的 16 份快照](https://github.com/wangyr1116/api-portal/blob/delivery/refund-split/docs/FAULT_SUITE.md)检查异步工单的分流。全部快照都由固定流程处理。另一次使用真实模型 API 的[四场景实验](https://github.com/wangyr1116/wangyr1116/blob/main/docs/refund-retry-comparison.md)单独比较了固定重试、纯 Agent 和混合模式。
