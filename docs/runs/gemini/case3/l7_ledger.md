# 模型预测台账（L7）

- 层状态：`WARN`
- `agy:gemini-4-hydrogen-medium`（服务端报告：gemini-4-hydrogen-medium，接口：未知）：相符 15，方向相反 0，不符 0，未答 0

| 工况 Vin | 量 | 对象 | 仿真值 | agy:gemini-4-hydrogen-medium | 归类 |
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

## agy:gemini-4-hydrogen-medium 提出的疑点（仿真未裁决）

- 继电器线圈 RK1_COIL（125 Ω，5V 下约 40 mA / 200 mW）与续流二极管 D1 直接跨接在 5V 供电网络与 GND 之间，未见开关驱动管或控制信号；若 5V 为常供电轨，继电器将持续吸合发热，且无法通过低边/高边开关控制通断。
- 续流二极管 D1 使用了 LED 模型（DLED_D1，N=2，IS=4.023e-11），而非常规硅开关/整流或肖特基续流二极管（如 1N4148、1N4007、SS14），在真实电路中其反向耐压、浪涌电流能力及正向压降可能不满足继电器感性关断泄放要求，需确认是否选型或模型映射有误。
- 指示灯支路在 5V 下电流约 3 mA（4.75V–5.25V 范围为 2.75–3.25 mA），需结合实际 LED 发光效率与环境亮度确认 3 mA 是否满足指示亮度要求。
- 网表中 5V 电源轨未见去耦电容，实际 PCB 上需确认电源去耦与继电器动作瞬间引起的压降/瞬态干扰。
