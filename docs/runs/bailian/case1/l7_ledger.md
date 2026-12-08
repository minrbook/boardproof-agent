# 模型预测台账（L7）

- 层状态：`WARN`
- `openai:deepseek-v4.1-flash`（服务端报告：deepseek-v4.1-flash，接口：{WorkspaceId}.cn-beijing.maas.aliyuncs.com）：相符 15，方向相反 0，不符 0，未答 0
- `openai:kimi-k3.1-pro`（服务端报告：kimi-k3.1-pro，接口：{WorkspaceId}.cn-beijing.maas.aliyuncs.com）：相符 15，方向相反 0，不符 0，未答 0

| 工况 Vin | 量 | 对象 | 仿真值 | openai:deepseek-v4.1-flash | openai:kimi-k3.1-pro | 归类 |
| --- | --- | --- | --- | --- | --- | --- |
| 4.75 | voltage | 3V3 | 3.3 | ✅ 3.3 | ✅ 3.3 | ALL_MATCH |
| 4.75 | voltage | LED_A | 2 | ✅ 2 | ✅ 2 | ALL_MATCH |
| 4.75 | current | D1 | 0.0013 | ✅ 0.0013 | ✅ 0.0013 | ALL_MATCH |
| 4.75 | current | R1 | -0.0013 | ✅ -0.0013 | ✅ -0.0013 | ALL_MATCH |
| 4.75 | current | U1 | 0.0013 | ✅ 0.0013 | ✅ 0.0013 | ALL_MATCH |
| 5.0 | voltage | 3V3 | 3.3 | ✅ 3.3 | ✅ 3.3 | ALL_MATCH |
| 5.0 | voltage | LED_A | 2 | ✅ 2 | ✅ 2 | ALL_MATCH |
| 5.0 | current | D1 | 0.0013 | ✅ 0.0013 | ✅ 0.0013 | ALL_MATCH |
| 5.0 | current | R1 | -0.0013 | ✅ -0.0013 | ✅ -0.0013 | ALL_MATCH |
| 5.0 | current | U1 | 0.0013 | ✅ 0.0013 | ✅ 0.0013 | ALL_MATCH |
| 5.25 | voltage | 3V3 | 3.3 | ✅ 3.3 | ✅ 3.3 | ALL_MATCH |
| 5.25 | voltage | LED_A | 2 | ✅ 2 | ✅ 2 | ALL_MATCH |
| 5.25 | current | D1 | 0.0013 | ✅ 0.0013 | ✅ 0.0013 | ALL_MATCH |
| 5.25 | current | R1 | -0.0013 | ✅ -0.0013 | ✅ -0.0013 | ALL_MATCH |
| 5.25 | current | U1 | 0.0013 | ✅ 0.0013 | ✅ 0.0013 | ALL_MATCH |

## openai:kimi-k3.1-pro 提出的疑点（仿真未裁决）

- IDEAL_LDO 模型不含静态电流、限流、热效应及稳定性特性，因此 U1 电流仅反映 LED 负载，实际器件表现需另行确认。
