# 模型预测台账（L7）

- 层状态：`WARN`
- `agy:gemini-4-hydrogen-medium`（服务端报告：gemini-4-hydrogen-medium，接口：未知）：相符 15，方向相反 0，不符 0，未答 0

| 工况 Vin | 量 | 对象 | 仿真值 | agy:gemini-4-hydrogen-medium | 归类 |
| --- | --- | --- | --- | --- | --- |
| 4.75 | voltage | 3V3 | 3.3 | ✅ 3.3 | ALL_MATCH |
| 4.75 | voltage | LED_A | 2 | ✅ 2 | ALL_MATCH |
| 4.75 | current | D1 | 0.0013 | ✅ 0.0013 | ALL_MATCH |
| 4.75 | current | R1 | -0.0013 | ✅ -0.0013 | ALL_MATCH |
| 4.75 | current | U1 | 0.0013 | ✅ 0.0013 | ALL_MATCH |
| 5.0 | voltage | 3V3 | 3.3 | ✅ 3.3 | ALL_MATCH |
| 5.0 | voltage | LED_A | 2 | ✅ 2 | ALL_MATCH |
| 5.0 | current | D1 | 0.0013 | ✅ 0.0013 | ALL_MATCH |
| 5.0 | current | R1 | -0.0013 | ✅ -0.0013 | ALL_MATCH |
| 5.0 | current | U1 | 0.0013 | ✅ 0.0013 | ALL_MATCH |
| 5.25 | voltage | 3V3 | 3.3 | ✅ 3.3 | ALL_MATCH |
| 5.25 | voltage | LED_A | 2 | ✅ 2 | ALL_MATCH |
| 5.25 | current | D1 | 0.0013 | ✅ 0.0013 | ALL_MATCH |
| 5.25 | current | R1 | -0.0013 | ✅ -0.0013 | ALL_MATCH |
| 5.25 | current | U1 | 0.0013 | ✅ 0.0013 | ALL_MATCH |

## agy:gemini-4-hydrogen-medium 提出的疑点（仿真未裁决）

- U1 使用理想行为模型 IDEAL_LDO（未包含静态电流 Iq、压差随负载/温度变化、限流与热保护），实际输入电流 I(U1) 会略高于仿真值，且需确认实际 LDO 在 4.75V 最低输入下的压差余量。
- D1 模型未包含串联电阻 RS、反向击穿特性及温度/批次离散性，实际 LED 正向压降和约 1.3mA 驱动电流下的发光亮度需结合具体器件手册确认。
- 直流工作点仿真无法验证 C1/C2（10uF）的 ESR、直流偏压降额以及实际 LDO 的环路稳定性与瞬态响应。
