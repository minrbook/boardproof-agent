# 模型预测台账（L7）

- 层状态：`WARN`
- `claude:claude-sonnet-5-5`（服务端报告：claude-sonnet-5-5，接口：api.aigocode.app）：相符 15，方向相反 0，不符 0，未答 0

| 工况 Vin | 量 | 对象 | 仿真值 | claude:claude-sonnet-5-5 | 归类 |
| --- | --- | --- | --- | --- | --- |
| 4.75 | voltage | LED_A | 1.996 | ✅ 1.995 | ALL_MATCH |
| 4.75 | current | D1 | -4.498e-11 | ✅ -4e-11 | ALL_MATCH |
| 4.75 | current | D2 | 0.002756 | ✅ 0.002755 | ALL_MATCH |
| 4.75 | current | K1 | 0.038 | ✅ 0.038 | ALL_MATCH |
| 4.75 | current | R1 | 0.002754 | ✅ 0.002755 | ALL_MATCH |
| 5.0 | voltage | LED_A | 2 | ✅ 1.999 | ALL_MATCH |
| 5.0 | current | D1 | -4.523e-11 | ✅ -4e-11 | ALL_MATCH |
| 5.0 | current | D2 | 0.003001 | ✅ 0.003001 | ALL_MATCH |
| 5.0 | current | K1 | 0.04 | ✅ 0.04 | ALL_MATCH |
| 5.0 | current | R1 | 0.003 | ✅ 0.003001 | ALL_MATCH |
| 5.25 | voltage | LED_A | 2.004 | ✅ 2.003 | ALL_MATCH |
| 5.25 | current | D1 | -4.548e-11 | ✅ -4e-11 | ALL_MATCH |
| 5.25 | current | D2 | 0.003247 | ✅ 0.003247 | ALL_MATCH |
| 5.25 | current | K1 | 0.042 | ✅ 0.042 | ALL_MATCH |
| 5.25 | current | R1 | 0.003246 | ✅ 0.003247 | ALL_MATCH |

## claude:claude-sonnet-5-5 提出的疑点（仿真未裁决）

- 网表中没有名为 K1 的元件，只有 RK1_COIL。我把 K1 的电流按线圈电阻 RK1_COIL 处理，方向为 n_5v 到 0，即 Vin/125。若仿真器按名字找不到 K1，这几项可能无法评判。
- D1 是线圈的续流二极管，阴极接 5V，直流下反偏，电流只有约 -IS（-4e-11 A）。仿真中的 gmin 或反向漏电模型可能让实际值略有偏差。
- D2 的 IS=4.86e-20、N=2，使 LED 压降约 2.0V，对应的 IS 数值需要人工确认是否合理。
- 线圈电流约 38 到 42 mA，由 5V 电源直接供电。需确认电源和驱动能力足够，并且线圈额定电压与 4.75 到 5.25V 的范围匹配。
