# 模型预测台账（L7）

- 层状态：`WARN`
- `openai:deepseek-v4.1-flash`（服务端报告：deepseek-v4.1-flash，接口：{WorkspaceId}.cn-beijing.maas.aliyuncs.com）：相符 4，方向相反 0，不符 11，未答 0
- `openai:kimi-k3.1-pro`（服务端报告：kimi-k3.1-pro，接口：{WorkspaceId}.cn-beijing.maas.aliyuncs.com）：相符 3，方向相反 0，不符 12，未答 0

| 工况 Vin | 量 | 对象 | 仿真值 | openai:deepseek-v4.1-flash | openai:kimi-k3.1-pro | 归类 |
| --- | --- | --- | --- | --- | --- | --- |
| 4.75 | voltage | 3V3 | 3.3 | ✅ 3.45 | ✅ 3.3 | ALL_MATCH |
| 4.75 | voltage | LED_A | 2 | ✅ 1.815 | ❌ 0.6931 | SPLIT |
| 4.75 | current | D1 | 0.0013 | ❌ 0.001815 | ❌ 0.002607 | ALL_WRONG |
| 4.75 | current | R1 | -0.0013 | ❌ 0.001815 | ❌ 0.002607 | ALL_WRONG |
| 4.75 | current | U1 | 0.0013 | ❌ -0.001815 | ❌ 0.002607 | ALL_WRONG |
| 5.0 | voltage | 3V3 | 3.3 | ✅ 3.3 | ✅ 3.3 | ALL_MATCH |
| 5.0 | voltage | LED_A | 2 | ❌ 1.68 | ❌ 0.6931 | ALL_WRONG |
| 5.0 | current | D1 | 0.0013 | ❌ 0.00168 | ❌ 0.002607 | ALL_WRONG |
| 5.0 | current | R1 | -0.0013 | ❌ 0.00168 | ❌ 0.002607 | ALL_WRONG |
| 5.0 | current | U1 | 0.0013 | ❌ -0.00168 | ❌ 0.002607 | ALL_WRONG |
| 5.25 | voltage | 3V3 | 3.3 | ✅ 3.3 | ✅ 3.3 | ALL_MATCH |
| 5.25 | voltage | LED_A | 2 | ❌ 1.68 | ❌ 0.6931 | ALL_WRONG |
| 5.25 | current | D1 | 0.0013 | ❌ 0.00168 | ❌ 0.002607 | ALL_WRONG |
| 5.25 | current | R1 | -0.0013 | ❌ 0.00168 | ❌ 0.002607 | ALL_WRONG |
| 5.25 | current | U1 | 0.0013 | ❌ -0.00168 | ❌ 0.002607 | ALL_WRONG |

## openai:deepseek-v4.1-flash 提出的疑点（仿真未裁决）

- 理想 LDO 子电路用 V(in,ref)-vdrop 与 vset 取 min 来设定输出，4.75V 输入时输出约为 3.45V，高于 3.3V 标称值；这依赖理想行为模型，实际 LDO 在压差不足时可能无法稳压。
- LED 支路电流由 3.3V/3.45V 经 1k 与二极管压降决定；二极管模型 N=2、IS 极小，正向压降对电流对数值敏感，预测的 LED_A 电压与电流有不确定性。
- U1 的电流方向按子电路第一个节点(in=n_5v)到第二个节点(out=n_3v3)报告，仿真中 B 源电流与 Vsense 电流的符号约定需与问题定义核对。
- 网表中 LDO 的 ref 接 0，输出设定相对地为 vset，这使 3V3 在输入足够时被钳在 3.3V，但 4.75V 输入下压差为 1.3V 时输出为 3.45V，存在模式切换，需确认 ngspice 对 min() 的收敛与分段行为。

## openai:kimi-k3.1-pro 提出的疑点（仿真未裁决）

- IDEAL_LDO 的 Bin 以 I(Vsense) 为受控电流源表达式，输入电流符号及功率守恒关系需人工确认；本预测按输出负载电流幅值给出 U1 电流。
- LED 模型 IS=2.104157e-20、N=2 对应约 0.693147 V 正向压降，预测基于该模型而非实际器件。
