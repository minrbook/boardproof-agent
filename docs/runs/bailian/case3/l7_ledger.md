# 模型预测台账（L7）

- 层状态：`WARN`
- `openai:deepseek-v4.1-flash`：失败，回复中没有 JSON 对象
- `openai:kimi-k3.1-pro`（服务端报告：kimi-k3.1-pro，接口：{WorkspaceId}.cn-beijing.maas.aliyuncs.com）：相符 15，方向相反 0，不符 0，未答 0

| 工况 Vin | 量 | 对象 | 仿真值 | openai:deepseek-v4.1-flash | openai:kimi-k3.1-pro | 归类 |
| --- | --- | --- | --- | --- | --- | --- |
| 4.75 | voltage | LED_A | 1.996 | — | ✅ 1.996 | ALL_MATCH |
| 4.75 | current | D1 | -4.498e-11 | — | ✅ -4.023e-11 | ALL_MATCH |
| 4.75 | current | D2 | 0.002756 | — | ✅ 0.002754 | ALL_MATCH |
| 4.75 | current | K1 | 0.038 | — | ✅ 0.038 | ALL_MATCH |
| 4.75 | current | R1 | 0.002754 | — | ✅ 0.002754 | ALL_MATCH |
| 5.0 | voltage | LED_A | 2 | — | ✅ 2 | ALL_MATCH |
| 5.0 | current | D1 | -4.523e-11 | — | ✅ -4.023e-11 | ALL_MATCH |
| 5.0 | current | D2 | 0.003001 | — | ✅ 0.003 | ALL_MATCH |
| 5.0 | current | K1 | 0.04 | — | ✅ 0.04 | ALL_MATCH |
| 5.0 | current | R1 | 0.003 | — | ✅ 0.003 | ALL_MATCH |
| 5.25 | voltage | LED_A | 2.004 | — | ✅ 2.004 | ALL_MATCH |
| 5.25 | current | D1 | -4.548e-11 | — | ✅ -4.023e-11 | ALL_MATCH |
| 5.25 | current | D2 | 0.003247 | — | ✅ 0.003246 | ALL_MATCH |
| 5.25 | current | K1 | 0.042 | — | ✅ 0.042 | ALL_MATCH |
| 5.25 | current | R1 | 0.003246 | — | ✅ 0.003246 | ALL_MATCH |

## openai:kimi-k3.1-pro 提出的疑点（仿真未裁决）

- K1 在网表中仅体现为 125 Ω 电阻，直流仿真无法确认实际继电器线圈的电感、续流及触点行为；D1 正常供电时反偏，其续流或钳位用途需人工确认。
