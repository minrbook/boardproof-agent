# 模型预测台账（L7）

- 层状态：`WARN`
- `ark-playground:doubao-seed-2-1-pro-260915`（服务端报告：未提供，接口：未知）：相符 15，方向相反 0，不符 0，未答 0

| 工况 Vin | 量 | 对象 | 仿真值 | ark-playground:doubao-seed-2-1-pro-260915 | 归类 |
| --- | --- | --- | --- | --- | --- |
| 4.75 | voltage | LED_A | 1.996 | ✅ 1.996 | ALL_MATCH |
| 4.75 | current | D1 | -4.498e-11 | ✅ -4.023e-11 | ALL_MATCH |
| 4.75 | current | D2 | 0.002756 | ✅ 0.002754 | ALL_MATCH |
| 4.75 | current | K1 | 0.038 | ✅ 0.038 | ALL_MATCH |
| 4.75 | current | R1 | 0.002754 | ✅ 0.002754 | ALL_MATCH |
| 5.0 | voltage | LED_A | 2 | ✅ 2 | ALL_MATCH |
| 5.0 | current | D1 | -4.523e-11 | ✅ -4.023e-11 | ALL_MATCH |
| 5.0 | current | D2 | 0.003001 | ✅ 0.003 | ALL_MATCH |
| 5.0 | current | K1 | 0.04 | ✅ 0.04 | ALL_MATCH |
| 5.0 | current | R1 | 0.003 | ✅ 0.003 | ALL_MATCH |
| 5.25 | voltage | LED_A | 2.004 | ✅ 2.004 | ALL_MATCH |
| 5.25 | current | D1 | -4.548e-11 | ✅ -4.023e-11 | ALL_MATCH |
| 5.25 | current | D2 | 0.003247 | ✅ 0.003246 | ALL_MATCH |
| 5.25 | current | K1 | 0.042 | ✅ 0.042 | ALL_MATCH |
| 5.25 | current | R1 | 0.003246 | ✅ 0.003246 | ALL_MATCH |

## ark-playground:doubao-seed-2-1-pro-260915 提出的疑点（仿真未裁决）

- 网表中没有独立的 K1 元件，K1 电流按 RK1_COIL（125 Ω 线圈等效电阻）的电流预测。
- 线圈仅以电阻建模，未包含电感；D1 的断电续流和瞬态钳位行为无法由本次直流工作点验证。
- 未指定温度，二极管按默认 27°C 及给定 IS/N 的理想模型计算；实际 LED 压降会受温度和器件容差影响。
