# BoardProof（板证）

[![CI](https://github.com/minrbook/boardproof-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/minrbook/boardproof-agent/actions/workflows/ci.yml)

**让 AI 设计的板，值得信任。**

BoardProof 在打样前发现规则检查之外的电气风险。它从嘉立创 EDA 工程读取网表、BOM 和 PCB，按项目规格定位到器件、工况和超限读数。改板后用同一份规格复验，把已解决的问题和待签核项交给工程师。结论可追到原始数据，证据包可独立校验。

嘉立创EDA「AI驱动硬件开发工具生态热身赛」参赛项目，AI Agent 赛道。

#嘉立创EDA AI生态热身赛

[观看参赛演示（B 站）](https://www.bilibili.com/video/BV1dVCizHEPe/) · [从案例重跑](#测试案例) · [参赛评审入口](docs/参赛交付核对.md)

## 解决什么问题

规则检查通过后，打样负责人还要判断电路在给定工况下是否达标、改动有没有引入新问题，以及哪些事项还需要签核。

- **在投板前发现过流。** 案例 4 的 ERC 和 DRC 均通过，LED 的仿真电流却约为 **34.07 mA**，是 **1.56 mA** 验收上限的约 21.8 倍。Agent 定位到 R1，经批准在工程副本由 **33.2 Ω 换为 1 kΩ**。同规格复验约为 **1.30 mA**，证书仍将 D1 结温保留给人工确认。 [完整修复复验](cases/case4_drc_clean_overcurrent/README.md)
- **把判断追到实际投板版本。** 案例 5 对照 Link to Video 制造网表和公开修复文件，用同一组直流探针验证两处连接差异。只对比修复提交及其直接父版，会漏掉制造批次的一处接线缺陷。 [制造网表与修复复算](cases/case5_linktovideo_rework/README.md)

## 当前状态

| 能力 | 状态 |
| :--- | :--- |
| 官方 CLI ERC/DRC + BOM 门禁（L1） | 已实现 ERC/DRC、BOM 必填列和立创编号检查 |
| ngspice 仿真（L2）、器件降额（L3） | 已实现 |
| 电气间隙/爬电（L4）、走线 I²R（L5） | 已实现 |
| 变异自证（L6）、追溯证书（L8） | 已实现 |
| 修复计划 `--fix-plan`（只出计划，不改工程） | 已实现 |
| 降额档位 `--profile`（`desktop` / `strict` / 自定义 YAML） | 已实现 |
| 显式跳过模型评审 `--skip-llm` | 已实现（与 `--models` 互斥） |
| 模型预测台账（L7，`--models` / `review`） | 已实现，逐项比较模型预测和仿真结果 |
| Agent Skill（`skills/boardproof/`） | 已提供，并在真实 CLI Agent 会话中验证（[记录](docs/Agent-Skill-实测.md)） |
| 演示视频 | 已完成。[B 站成片](https://www.bilibili.com/video/BV1dVCizHEPe/) · [GitHub 播放页](https://minrbook.github.io/boardproof-agent/demo/) · [录屏脚本](docs/参赛录屏脚本.md) |

逐项对照见 [目标验收表](docs/目标验收表.md) 与 [参赛交付核对](docs/参赛交付核对.md)。

## 快速开始

需要 Python 3.11+ 和可从命令行调用的 ngspice。整工程验证还需要嘉立创 EDA 专业版 CLI `lceda-pro`。 [ngspice 下载](https://ngspice.sourceforge.io/) · [Linux 和 Windows 复现环境](docs/reference.md#复现环境)

```bash
git clone https://github.com/minrbook/boardproof-agent.git
cd boardproof-agent
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest              # 不需要 lceda-pro
boardproof doctor   # 探测 lceda-pro 与 ngspice，不可用则报 ENV_NOT_READY
```

按 [Windows PowerShell 安装步骤](docs/reference.md#windows-powershell) 同样可以运行。只安装 Python 和 ngspice 时，可直接复算案例 5 的两项直流探针。

```bash
python cases/case5_linktovideo_rework/replay.py evidence_out/linktovideo-review
```

脚本通过 GitHub 读取固定版本的制造与修复资料。预期输出三行结果，分别是制造批次双 `FAIL`、修复前源码 `FAIL/PASS`、修复版双 `PASS`。 [案例 5 与离线运行方法](cases/case5_linktovideo_rework/README.md)

验证一个工程：

```bash
boardproof verify <工程路径> --spec <acceptance_spec.yaml> [--out DIR] [--fix-plan] [--profile desktop|strict]
boardproof verify <工程路径> --spec <acceptance_spec.yaml> --models bl:qwen4-max,claude:claude-sonnet-5-5   # 加跑 L7
boardproof verify-pack <证据包目录>   # 校验证据包是否被改动
```

## 八层证据

| 层 | 内容 |
| :-- | :--- |
| L1 | 用 `lceda-pro` 重跑 ERC/DRC，检查 BOM 是否非空及必填项是否齐全 |
| L2 | 从工程网表生成 SPICE 网表，按 spec 断言节点电压与元件电流 |
| L3 | 按 NASA EEE-INST-002 核算器件降额 |
| L4 | 按用户给定阈值测量电气间隙与绕槽爬电 |
| L5 | 走线直流 I²R 估算（仅预警） |
| L6 | 在内存中注入故障，击杀率不达标则拒发 `VERIFIED` |
| L7 | 比较模型预测和 L2 仿真工作点，记录待人工确认项 |
| L8 | 带 SHA-256 清单的证据包与证书，写入后通过完整性校验才发布 |

各层判定规则、命令参数和证据包字段见 [详细参考](docs/reference.md)。

## 模型预测与仿真比对

模型根据 SPICE 网表、网络名映射和工况预测电压与电流。BoardProof 再将预测值与 ngspice 仿真结果逐项比对，并记录需要人工确认的疑点。用导出的网表、验收规格和已接入的模型即可运行 `review`。

```bash
boardproof review --netlist examples/netlists/case3_relay_isolation.enet \
  --spec cases/case3_relay_isolation/acceptance_spec.yaml \
  --models bl:qwen4-max,claude:claude-sonnet-5-5 --out runs/case3
```

`review` 输出仿真结果和模型预测台账。打样前的放行结论由 `verify` 给出。实测命令、模型版本和结果见 [模型验证记录](docs/模型验证记录.md)，演示流程见 [参赛录屏脚本](docs/参赛录屏脚本.md)。

## 放行结论

程序根据各层检查结果给出下列六种结论。模型意见只列为待人工确认项，原有的确定性阻断仍生效。

| 结论 | 含义 |
| :--- | :--- |
| `ENV_NOT_READY` | 前置检查失败，例如 `lceda-pro doctor` 报错或工程路径无效。 |
| `UNVERIFIED_CHECKER` | 故障检出率低于配置要求，或必需的故障注入检查未得到结果。已发现的确定性缺陷会一并列出。 |
| `BLOCKED` | 确定性检查发现阻断项，例如 ERC/DRC 报错、BOM 为空或缺立创编号、爬电或间隙低于门限、器件应力超出绝对额定值。L1 未通过或确定性检查层报 `ERROR` 也会阻断。 |
| `HOLD_FOR_HUMAN_ECO` | `--fix-plan` 发现白名单外的修复事项，需人工改版。证据包在 `human_eco` 中列出这些事项。 |
| `CONDITIONAL` | 带条件放行：未触发阻断，仍有待确认事项，例如降额落在需签核区间、可选 I²R 超预警、多模型存在未裁决分歧，或必需层尚未执行（列入证据包 `not_run`）。 |
| `VERIFIED` | 验证通过：环境就绪，L1（官方 CLI ERC/DRC 与 BOM 检查）为 PASS，确定性检查与必填仿真断言通过，无确定性层 `ERROR`，故障注入检出率符合要求，且必需但未执行的层列表为空；可进入打样前的人工终审。 |

### 判定优先级

仲裁器（`src/boardproof/verdict_arbiter.py`）按 `ENV_NOT_READY` > `UNVERIFIED_CHECKER` > `BLOCKED` > `HOLD_FOR_HUMAN_ECO` > `CONDITIONAL` > `VERIFIED` 的顺序选取首个满足条件的结论。必需层未执行时，证据包会在 `not_run` 中列出缺项，结论最高为 `CONDITIONAL`。阻断原因、人工改版事项和待确认项分别记录在 `blocking_reasons`、`human_eco` 和 `conditionals`。

## 测试案例

建议按下面的顺序评审和演示。

| 顺序 | 案例 | 可核验的工程结果 |
| --- | --- | --- |
| 1 | [案例 4 · ERC/DRC 通过的过流板](cases/case4_drc_clean_overcurrent/README.md) | Agent 诊断后经批准换料。整工程复验中，D1 仿真电流从约 34.07 mA 降至 1.30 mA，两份证据包均可校验。 |
| 2 | [案例 5 · Link to Video 制造网表与修复复算](cases/case5_linktovideo_rework/README.md) | 同一组 L2 直流探针检查制造批次、修复前源码和修复版，复算 Q1 发射极短接，并识别制造批次中 C1 的连接差异。 |
| 3 | [案例 3 · 继电器隔离与工况变化](cases/case3_relay_isolation/README.md) | 隔离门限变化导致裁决变化，另有走线载流预警和人工 ECO。 |
| 4 | [案例 2 · 多项缺陷与失败闭合](cases/case2_pwr_led_defect/README.md) | 展示电压越限、耐压、PCB DRC、BOM 和工程加载异常。 |
| 5 | [案例 1 · 电源健康基线](cases/case1_pwr_led/README.md) | 验证正常工作点与缺少结温数据时的灰区处理。 |

案例 4 可用一条命令复现片中的受控换件。命令重建工程，在独立副本换件，并输出三个工况的前后读数和两份可校验的证据包。请使用全新的输出目录。

~~~bash
python cases/case4_drc_clean_overcurrent/eco.py demo evidence_out/case4-replay
~~~

案例 1–3 可从 Linux 或 Windows 重建。每次使用唯一的 EDA 工程名，将副本写入指定输出目录。

```bash
python cases/rebuild.py case1 evidence_out/case1
python cases/rebuild.py case2 evidence_out/case2
python cases/rebuild.py case3 evidence_out/case3
```

| 案例 | 命令（从仓库根目录执行，替换为对应案例输出目录） | 预期结论 | 2026-12-06 实测 |
| --- | --- | --- | --- |
| 案例 3A | `boardproof verify <输出目录>/case3_relay_isolation --spec cases/case3_relay_isolation/acceptance_spec.yaml` | `CONDITIONAL` | `CONDITIONAL` |
| 案例 3B | 3A 加 `--fix-plan` | `HOLD_FOR_HUMAN_ECO` | `HOLD_FOR_HUMAN_ECO` |
| 异常 C | `boardproof verify <输出目录>/case3_relay_isolation --spec cases/case3_relay_isolation/acceptance_spec_strict.yaml --fix-plan` | `BLOCKED`，`human_eco` 非空 | `BLOCKED`，`human_eco` 3 项 |
| 案例 2 主缺陷版 | `boardproof verify <输出目录>/case2_pwr_led_defect --spec cases/case2_pwr_led_defect/acceptance_spec.yaml` | `BLOCKED` | `BLOCKED` |
| 案例 2 L1 失败闭合版 | `boardproof verify <输出目录>/case2_l1_error --spec cases/case2_pwr_led_defect/acceptance_spec.yaml` | `BLOCKED`（L1–L6 层错误） | `BLOCKED` |
| case2_buggy_eco | 案例 2 主缺陷版加 `--fix-plan` | `BLOCKED`，`human_eco` 非空 | `BLOCKED`，计划 1 项、`human_eco` 4 项 |
| 案例 1 健康基线 | `boardproof verify <输出目录>/case1_pwr_led --spec cases/case1_pwr_led/acceptance_spec.yaml` | `CONDITIONAL`（仅 D1 结温未检） | `CONDITIONAL` |

`verify` 的网表、BOM、ERC/DRC 与 PCB 几何全部在运行时从工程经 `lceda-pro` 采集（网表为 `.enet`，存入证据包 `artifacts/netlist.enet`），代码与 spec 中没有预设连接；网表缺失或无法解析时 L2、L3 判层错误。

## 范围说明

BoardProof 的输出用于打样前的人工复核。法定检验、医疗器械认证和实板测试仍需单独完成。复杂重布线由人工处理。复现使用 ngspice，无需商业仿真器或厂商加密模型。版权标准数值表未随仓库分发。

## 已知局限

- Advanced Monolithic Systems 原厂 AMS1117 手册（<https://datasheet.octopart.com/AMS1117-3.3-Advanced-Monolithic-Systems-datasheet-31830847.pdf>）第 3 页 Note 5 写明：1.5V ≤ (VIN − VOUT) ≤ 12V 时输出电流大于 10mA 才保证稳压（最小负载电流 10mA）。案例 1 负载约 1.3mA，低于该值。本板实际器件 YONGYUTAI C2891839 手册未给出最小负载要求；L2 的理想 LDO 模型不能反映这一效应；BoardProof 目前不对此设门限。
- L2 使用理想 LDO 与通用 LED 模型，元件电流断言目前只支持 `diode_vf` 元件；L3 按仿真工作点和选用的降额配置判定。
- L4 只做 2D 同层表层量测，不做 3D 空气包络求解；RECT 焊盘圆角按直角、通孔焊盘与过孔按实心计（偏保守）；暂不支持内层与 `arc`/`fill`/覆铜。阈值只来自用户 spec；案例 1 只有一个电压组，隔离对的真实工程判定由案例 3 覆盖。
- L5 按直流模型估算走线压降和 I²R。铺铜散热、过孔热阻与环境对流不在模型范围内。等效长度按同网络同层线段长度累加（忽略覆铜，偏保守上限），线宽取最小线宽，铜厚取 spec `l5.copper_thickness_mm`（不解析工程文件），暂不支持 `arc`/`polyline`/覆铜等铜层图元；预警门限写在 `desktop` profile `l5` 段并标为用户设定，超限仅报 `WARN` 进入灰区项，不判规则阻断。
- L6 变异在内存中对采集数据（`.enet`、BOM、PCB 几何）施加，L1 只重判采集结果、不重跑官方 ERC/DRC；「改真实工程并用 `lceda-pro` 重跑」暂缓。
- L8 证据包的 SHA-256 清单只能发现证据包内容被改动，不能防止整体重新生成；没有数字签名。

## 许可证

Copyright 2026 minrbook

本项目采用 [Apache License 2.0](LICENSE) 许可，第三方声明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
