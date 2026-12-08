# 模型预测台账（L7）

- 层状态：`WARN`
- `grok:grok-4.7`（服务端报告：grok-4.7-build，接口：未知）：相符 15，方向相反 0，不符 0，未答 0

| 工况 Vin | 量 | 对象 | 仿真值 | grok:grok-4.7 | 归类 |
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

## grok:grok-4.7 提出的疑点（仿真未裁决）

- D1 阳极接 GND、阴极接 5V，正常供电下始终反偏，电流仅为 -IS 加上 ngspice 默认 gmin=1e-12 的并联漏电，若仿真关闭 gmin 则约为 -4.023e-11 A。
- 线圈 RK1_COIL 直接跨接在 5V 与 GND 上，无开关，上电即持续通电约 38–42 mA。
- D2 的 IS 极小，LED_A 稳定在约 2.00 V，R1 与 D2 电流相等，均由 (vin-Vf)/1k 决定。
