# BoardProof（板证）

[![CI](https://github.com/minrbook/boardproof-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/minrbook/boardproof-agent/actions/workflows/ci.yml)

**这块板到底敢不敢点下单打样？** BoardProof 读取嘉立创EDA专业版工程，独立复核，给出放行结论和可复现的证据包。

嘉立创EDA「AI驱动硬件开发工具生态热身赛」参赛项目，AI Agent 赛道。

#嘉立创EDA AI生态热身赛

## 解决什么问题

AI 或人工生成的 PCB 设计，即使通过 ERC/DRC，仍可能存在器件降额不足、节点电压越限、隔离间距不够等问题。BoardProof 面向准备打样的硬件开发者和使用 AI 画板的人，用确定性检查回答能否打样；模型意见不能推翻确定性红牌。

## 当前状态（开发中）

| 能力 | 状态 |
| :--- | :--- |
| 官方 CLI ERC/DRC + BOM 门禁（L1） | 已实现最小门禁，现货核验未做 |
| ngspice 仿真（L2）、器件降额（L3） | 已实现 |
| 电气间隙/爬电（L4）、走线 I²R（L5） | 已实现 |
| 变异自证（L6）、追溯证书（L8） | 已实现 |
| 修复计划 `--fix-plan`（只出计划，不改工程） | 已实现 |
| 降额档位 `--profile`（`desktop` / `strict` / 自定义 YAML） | 已实现 |
| 显式跳过模型评审 `--skip-llm` | 已实现（与 `--models` 互斥） |
| 模型预测台账（L7，`--models` / `review`） | 已实现：模型先预测，仿真裁决，只进灰区项 |
| Agent Skill（`skills/boardproof/`） | 已提供，并在真实 CLI Agent 会话中验证（[记录](docs/Agent-Skill-实测.md)） |
| 演示视频 | 尚未发布 |

逐项对照见 [目标验收表](docs/目标验收表.md)。

## 快速开始

需要 Python 3.11+、[ngspice](https://ngspice.sourceforge.io/)，实际验证工程还需要嘉立创EDA专业版 CLI `lceda-pro`（安装方法见[复现环境](docs/reference.md#复现环境lceda-prolinux-x64)）。

```bash
git clone https://github.com/minrbook/boardproof-agent.git
cd boardproof-agent
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest              # 不需要 lceda-pro
boardproof doctor   # 探测 lceda-pro 与 ngspice，不可用则报 ENV_NOT_READY
```

验证一个工程：

```bash
boardproof verify <工程路径> --spec <acceptance_spec.yaml> [--out DIR] [--fix-plan] [--profile desktop|strict]
boardproof verify <工程路径> --models bl:qwen4-max,claude:claude-sonnet-5-5   # 加跑 L7
boardproof verify-pack <证据包目录>   # 校验证据包是否被改动
```

## 八层证据

| 层 | 内容 |
| :-- | :--- |
| L1 | 用 `lceda-pro` 重跑 ERC/DRC，检查制造包与 BOM |
| L2 | 从工程网表生成 SPICE 网表，按 spec 断言节点电压与元件电流 |
| L3 | 按 NASA EEE-INST-002 核算器件降额 |
| L4 | 按用户给定阈值测量电气间隙与绕槽爬电 |
| L5 | 走线直流 I²R 估算（仅预警） |
| L6 | 在内存中注入故障，击杀率不达标则拒发 `VERIFIED` |
| L7 | 模型先预测工作点，再由 L2 仿真裁决；只能进灰区项 |
| L8 | 带 SHA-256 清单的证据包与证书 |

各层判定规则、命令参数和证据包字段见 [详细参考](docs/reference.md)。

## 为什么模型不能自己说「没问题」

一块板可不可信，不能由同一个会说漂亮话的系统自己判定。BoardProof 让模型先**预测**：拿到 SPICE 网表和工况，拿不到仿真结果，逐项报出节点电压与元件电流。预测随后由 ngspice 裁决，对错写进台账；模型提出的、仿真无法验证的疑点，原样列为待人工确认项。

模型意见只进灰区，**永远不能推翻 `BLOCKED`，也不能把结论升为 `VERIFIED`**。没有 `lceda-pro` 时也能复现这一层：

```bash
bash cases/case3_relay_isolation/rebuild.sh out      # 重建案例工程（需要 lceda-pro）
boardproof review --netlist examples/netlists/case3_relay_isolation.enet \
  --spec cases/case3_relay_isolation/acceptance_spec.yaml \
  --models bl:qwen4-max,claude:claude-sonnet-5-5 --out runs/case3
```

实测记录（模型、版本、结果、命令）见 [模型验证记录](docs/模型验证记录.md)。`review` 只做仿真与比对，不是放行结论；放行请用 `verify`。

## 放行结论

总放行结论由硬编码仲裁器按优先级判定，共六态。大模型无权覆盖红牌，任何档位也不得把模型意见升为 `BLOCKED`。

| 结论 | 含义 |
| :--- | :--- |
| `ENV_NOT_READY` | 环境前置阻断：例如 `lceda-pro doctor` 失败或路径校验失败。拒绝运行，不伪造通过项。 |
| `UNVERIFIED_CHECKER` | 检查器自证未达标：故障注入/变异击杀率低于配置要求，或要求自证但未产出击杀率时拒发 `VERIFIED`。若同时存在确定性硬伤，一并列出，不隐瞒缺陷。 |
| `BLOCKED` | 确定性硬伤阻断，禁止打样。例如官方 ERC/DRC 报错、L1 未为 PASS、确定性层 ERROR、制造包缺失、BOM 缺立创编号或关键件缺货、爬电/间隙低于用户提供的阈值、器件应力超过绝对额定上限等。不得被仿真通过或模型好评覆盖。 |
| `HOLD_FOR_HUMAN_ECO` | 受控修复越界拦截：自动修复请求触及板框冲突、复杂重布线或超出已确认写回边界时，中止写回、保持原工程哈希不变，并给出带坐标与网络名的人工改版清单。 |
| `CONDITIONAL` | 带条件放行：无硬伤阻断，但仍有待确认事项，例如降额落在需签核区间、可选 I²R 超预警、多模型存在未裁决分歧、BOM 未能核验实时库存、未执行语义审查，或必需层尚未执行（列入证据包 `not_run`）。 |
| `VERIFIED` | 验证通过：环境就绪，L1（官方 CLI ERC/DRC）为 PASS 且制造包非空，确定性硬门禁与必填仿真断言通过、无确定性层 ERROR，检查器自证达标，且必需但未执行的层列表为空；可进入打样前的人工终审。 |

### 六态优先级

仲裁器（`src/boardproof/verdict_arbiter.py`）按 `ENV_NOT_READY` > `UNVERIFIED_CHECKER` > `BLOCKED` > `HOLD_FOR_HUMAN_ECO` > `CONDITIONAL` > `VERIFIED` 的严格降序裁定。`BLOCKED` 与 `HOLD_FOR_HUMAN_ECO` 并发时输出 `BLOCKED`，越界 ECO 事项不再并入阻断原因，而是单独原样写入 `human_eco`。失败闭合：`VERIFIED` 要求 L1（ERC/DRC）为 PASS；任一确定性层 ERROR 计为阻断。规则 A（必需层未执行）：仲裁器记录「必需但未执行的层」（`Evidence.not_run`），该列表非空时总结论最高为 `CONDITIONAL`；未执行层只写入 `Decision.not_run` / 证据包 `not_run`，灰区项只写入 `conditionals`，`Decision.reasons` / 证据包 `blocking_reasons` 只含确定性阻断原因（`CONDITIONAL` 与 `VERIFIED` 时为空），三者在任何结论下都原样输出；有更高优先级结论（`BLOCKED` / `HOLD_FOR_HUMAN_ECO` / `UNVERIFIED_CHECKER` / `ENV_NOT_READY`）触发时仍按原优先级裁定，不受它影响；因此 `VERIFIED` 还要求「必需但未执行的层列表为空」。大模型意见只能产生灰区项，无法推翻红牌，也不得升为 `BLOCKED`。

## 测试案例

仓库不含工程文件本身（原因见各案例目录 README），先用对应脚本重建：

```bash
bash cases/<案例目录>/rebuild.sh <输出目录>
```

| 案例 | 命令（在仓库根目录，先用各目录 `rebuild.sh <输出目录>` 重建工程） | 预期结论 | 2026-12-06 实测 |
| --- | --- | --- | --- |
| 案例 1 健康基线 | `boardproof verify <输出目录>/case1_pwr_led --spec cases/case1_pwr_led/acceptance_spec.yaml` | `CONDITIONAL`（仅 D1 结温未检） | `CONDITIONAL` |
| 案例 2 主缺陷版 | `boardproof verify <输出目录>/case2_pwr_led_defect --spec cases/case2_pwr_led_defect/acceptance_spec.yaml` | `BLOCKED` | `BLOCKED` |
| 案例 2 L1 失败闭合版 | `boardproof verify <输出目录>/case2_l1_error --spec cases/case2_pwr_led_defect/acceptance_spec.yaml` | `BLOCKED`（L1–L6 层错误） | `BLOCKED` |
| case2_buggy_eco | 案例 2 主缺陷版加 `--fix-plan` | `BLOCKED`，`human_eco` 非空 | `BLOCKED`，计划 1 项、`human_eco` 4 项 |
| 案例 3A | `boardproof verify <输出目录>/case3_relay_isolation --spec cases/case3_relay_isolation/acceptance_spec.yaml` | `CONDITIONAL` | `CONDITIONAL` |
| 案例 3B | 3A 加 `--fix-plan` | `HOLD_FOR_HUMAN_ECO` | `HOLD_FOR_HUMAN_ECO` |
| 异常 C | `--spec cases/case3_relay_isolation/acceptance_spec_strict.yaml --fix-plan` | `BLOCKED`，`human_eco` 非空 | `BLOCKED`，`human_eco` 3 项 |

`verify` 的网表、BOM、ERC/DRC 与 PCB 几何全部在运行时从工程经 `lceda-pro` 采集（网表为 `.enet`，存入证据包 `artifacts/netlist.enet`），代码与 spec 中没有预设连接；网表缺失或无法解析时 L2、L3 判层错误。

## 范围说明

不做、不承诺：复杂自动重布线；法定安规或医疗器械认证宣称（本工具是通用开源工程辅助，不替代法定检验与实板测试）；将版权标准数值表写入仓库；把商业仿真器或厂商加密模型作为复现依赖。

## 已知局限

- Advanced Monolithic Systems 原厂 AMS1117 手册（<https://datasheet.octopart.com/AMS1117-3.3-Advanced-Monolithic-Systems-datasheet-31830847.pdf>）第 3 页 Note 5 写明：1.5V ≤ (VIN − VOUT) ≤ 12V 时输出电流大于 10mA 才保证稳压（最小负载电流 10mA）。案例 1 负载约 1.3mA，低于该值。本板实际器件 YONGYUTAI C2891839 手册未给出最小负载要求；L2 的理想 LDO 模型不能反映这一效应；BoardProof 目前不对此设门限。
- L2 使用理想 LDO 与通用 LED 模型，元件电流断言目前只支持 `diode_vf` 元件；L3 结论只针对理想仿真工作点与 desktop profile。
- L4 只做 2D 同层表层量测，不做 3D 空气包络求解；RECT 焊盘圆角按直角、通孔焊盘与过孔按实心计（偏保守）；暂不支持内层与 `arc`/`fill`/覆铜。阈值只来自用户 spec；案例 1 只有一个电压组，隔离对的真实工程判定由案例 3 覆盖。
- L5 仅为简单直流物理估算，未考虑铺铜散热、过孔热阻与环境对流，不可等同于 PCB 热仿真；等效长度按同网络同层线段长度累加（忽略覆铜，偏保守上限），线宽取最小线宽，铜厚取 spec `l5.copper_thickness_mm`（不解析工程文件），暂不支持 `arc`/`polyline`/覆铜等铜层图元；预警门限写在 `desktop` profile `l5` 段并标为用户设定，超限仅报 `WARN` 进入灰区项，不判规则阻断。
- L6 变异在内存中对采集数据（`.enet`、BOM、PCB 几何）施加，L1 只重判采集结果、不重跑官方 ERC/DRC；「改真实工程并用 `lceda-pro` 重跑」暂缓。
- L8 证据包的 SHA-256 清单只能发现证据包内容被改动，不能防止整体重新生成；没有数字签名。

## 许可证

Copyright 2026 minrbook

本项目采用 [Apache License 2.0](LICENSE) 许可，第三方声明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
