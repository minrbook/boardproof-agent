# 模型预测台账（L7）

- 层状态：`WARN`
- `ark-playground:doubao-seed-2-1-pro-260915`（服务端报告：未提供，接口：未知）：相符 15，方向相反 0，不符 0，未答 0

| 工况 Vin | 量 | 对象 | 仿真值 | ark-playground:doubao-seed-2-1-pro-260915 | 归类 |
| --- | --- | --- | --- | --- | --- |
| 4.75 | voltage | 3V3 | 3.3 | ✅ 3.3 | ALL_MATCH |
| 4.75 | voltage | LED_A | 2 | ✅ 1.999 | ALL_MATCH |
| 4.75 | current | D1 | 0.0013 | ✅ 0.001301 | ALL_MATCH |
| 4.75 | current | R1 | -0.0013 | ✅ -0.001301 | ALL_MATCH |
| 4.75 | current | U1 | 0.0013 | ✅ 0.001301 | ALL_MATCH |
| 5.0 | voltage | 3V3 | 3.3 | ✅ 3.3 | ALL_MATCH |
| 5.0 | voltage | LED_A | 2 | ✅ 1.999 | ALL_MATCH |
| 5.0 | current | D1 | 0.0013 | ✅ 0.001301 | ALL_MATCH |
| 5.0 | current | R1 | -0.0013 | ✅ -0.001301 | ALL_MATCH |
| 5.0 | current | U1 | 0.0013 | ✅ 0.001301 | ALL_MATCH |
| 5.25 | voltage | 3V3 | 3.3 | ✅ 3.3 | ALL_MATCH |
| 5.25 | voltage | LED_A | 2 | ✅ 1.999 | ALL_MATCH |
| 5.25 | current | D1 | 0.0013 | ✅ 0.001301 | ALL_MATCH |
| 5.25 | current | R1 | -0.0013 | ✅ -0.001301 | ALL_MATCH |
| 5.25 | current | U1 | 0.0013 | ✅ 0.001301 | ALL_MATCH |

## ark-playground:doubao-seed-2-1-pro-260915 提出的疑点（仿真未裁决）

- 4.75 V 输入时压差仅比设定 dropout 大 0.15 V，实际 LDO 易因容差进入 dropout；理想模型仍输出 3.3 V。
- IDEAL_LDO 的电流源接在 input 与 ref 之间，依赖 ref 电流抵消，未建模静态电流与真实引脚电流特性。
- 未指定仿真温度；二极管指数电流对热电压敏感，LED_A 电压和电流会随温度略有变化。
