# 模型预测台账（L7）

- 层状态：`WARN`
- `openai:deepseek-v4.1-flash`（服务端报告：deepseek-v4.1-flash，接口：{WorkspaceId}.cn-beijing.maas.aliyuncs.com）：相符 15，方向相反 0，不符 0，未答 0

| 工况 Vin | 量 | 对象 | 仿真值 | openai:deepseek-v4.1-flash | 归类 |
| --- | --- | --- | --- | --- | --- |
| 4.75 | voltage | LED_A | 1.996 | ✅ 1.996 | ALL_MATCH |
| 4.75 | current | D1 | -4.498e-11 | ✅ -4.498e-11 | ALL_MATCH |
| 4.75 | current | D2 | 0.002756 | ✅ 0.002754 | ALL_MATCH |
| 4.75 | current | K1 | 0.038 | ✅ 0.038 | ALL_MATCH |
| 4.75 | current | R1 | 0.002754 | ✅ 0.002754 | ALL_MATCH |
| 5.0 | voltage | LED_A | 2 | ✅ 2 | ALL_MATCH |
| 5.0 | current | D1 | -4.523e-11 | ✅ -4.523e-11 | ALL_MATCH |
| 5.0 | current | D2 | 0.003001 | ✅ 0.003 | ALL_MATCH |
| 5.0 | current | K1 | 0.04 | ✅ 0.04 | ALL_MATCH |
| 5.0 | current | R1 | 0.003 | ✅ 0.003 | ALL_MATCH |
| 5.25 | voltage | LED_A | 2.004 | ✅ 2.004 | ALL_MATCH |
| 5.25 | current | D1 | -4.548e-11 | ✅ -4.548e-11 | ALL_MATCH |
| 5.25 | current | D2 | 0.003247 | ✅ 0.003246 | ALL_MATCH |
| 5.25 | current | K1 | 0.042 | ✅ 0.042 | ALL_MATCH |
| 5.25 | current | R1 | 0.003246 | ✅ 0.003246 | ALL_MATCH |

## openai:deepseek-v4.1-flash 提出的疑点（仿真未裁决）

- D1 反偏，仅贡献反向漏电流；若设计依赖其钳位/导通需确认极性和击穿参数。
- D2 模型正向压降约 2 V，需确认是否符合实际 LED 模型。
