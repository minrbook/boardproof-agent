# BoardProof（板证）

面向 AI/人工生成 PCB 设计的可信验证 Agent（嘉立创EDA AI生态热身赛 · AI Agent 赛道）

#嘉立创EDA AI生态热身赛

**状态：开发中**

本仓库目前仅为骨架，功能尚在实现中，不含可运行案例、验收结果或基准数据。已实现：总放行仲裁器 `verdict_arbiter`（六态与优先级）与 `boardproof doctor` 环境检查；`boardproof verify` 仅为占位。

## 定位

BoardProof（板证）不是「AI 画板」工具，而是给 AI 或人工生成的 PCB 设计出具**可复现证据包**和**放行结论**的可信验证 Agent。它面向嘉立创 EDA（`lceda-pro` CLI / `.eprj3`），回答的是：「这块板到底敢不敢点下单打样？」

目标形态为独立 CLI Agent（计划命令名 `boardproof`），也可作为标准化 Verification Skill 挂接到主流 CLI Agent。赛道为嘉立创EDA「AI驱动硬件开发工具生态热身赛」的 **AI Agent 赛道**。

## 放行结论

总放行结论由硬编码仲裁器按优先级判定，共六态。大模型无权覆盖红牌，任何档位也不得把模型意见升为 `BLOCKED`。

| 结论 | 含义 |
| :--- | :--- |
| `ENV_NOT_READY` | 环境前置阻断：例如 `lceda-pro doctor` 失败或路径校验失败。拒绝运行，不伪造通过项。 |
| `UNVERIFIED_CHECKER` | 检查器自证未达标：故障注入/变异击杀率低于配置要求，或要求自证但未产出击杀率时拒发 `VERIFIED`。若同时存在确定性硬伤，一并列出，不隐瞒缺陷。 |
| `BLOCKED` | 确定性硬伤阻断，禁止打样。例如官方 ERC/DRC 报错、L1 未为 PASS、确定性层 ERROR、制造包缺失、BOM 缺立创编号或关键件缺货、爬电/间隙低于用户提供的阈值、器件应力超过绝对额定上限等。不得被仿真通过或模型好评覆盖。 |
| `HOLD_FOR_HUMAN_ECO` | 受控修复越界拦截：自动修复请求触及板框冲突、复杂重布线或超出已确认写回边界时，中止写回、保持原工程哈希不变，并给出带坐标与网络名的人工改版清单。 |
| `CONDITIONAL` | 带条件放行：无硬伤阻断，但仍有待确认事项，例如仿真因缺模型或未收敛而持有、降额落在需签核区间、可选 I²R 超预警、多模型存在未裁决分歧、BOM 未能核验实时库存，或未执行语义审查。 |
| `VERIFIED` | 验证通过：环境就绪，L1（官方 CLI ERC/DRC）为 PASS 且制造包非空，确定性硬门禁与必填仿真断言通过、无确定性层 ERROR，检查器自证达标；可进入打样前的人工终审。 |

## 六态优先级

仲裁器（`src/boardproof/verdict_arbiter.py`）按 `ENV_NOT_READY` > `UNVERIFIED_CHECKER` > `BLOCKED` > `HOLD_FOR_HUMAN_ECO` > `CONDITIONAL` > `VERIFIED` 的严格降序裁定。`BLOCKED` 与 `HOLD_FOR_HUMAN_ECO` 并发时输出 `BLOCKED`，越界 ECO 事项以 `[HUMAN_ECO]` 标注来源并入阻断原因。失败闭合：`VERIFIED` 要求 L1（ERC/DRC）为 PASS；任一确定性层 ERROR 计为阻断。大模型意见只能产生灰区项，无法推翻红牌，也不得升为 `BLOCKED`。

## 快速开始

```bash
pip install -e ".[dev]"
pytest
boardproof doctor   # 探测 lceda-pro 与 ngspice，不可用则报 ENV_NOT_READY
```

## 待定事项

以下事项尚待拍板，代码中以 `TODO(待定)` 标注，当前不实现：

- `--skip-llm` 的结论上限：**待定**
- 未给 `--models` 时第 7 层的行为：**待定**
- 命令退出码数值：**待定**（`doctor` 暂用 0 / 1）

## 八层证据

以下为设计中的证据层，**尚未实现**：

1. **官方 CLI ERC/DRC + BOM 硬门禁**：用 `lceda-pro` 独立重跑 ERC/DRC，并校验制造包（Gerber / BOM / CPL）非空、BOM 立创编号与现货。
2. **ngspice 批处理仿真**：对节点阈值等断言做集总仿真核验；缺模型或未收敛时诚实持有，不伪装通过。
3. **NASA EEE-INST-002 降额**：按公开的 NASA EEE-INST-002（April 2008 + Addendum I）规则核算器件应力。
4. **自研爬电 / 电气间隙几何**：用自研几何引擎核验间距；阈值由用户自行提供，不内置 IEC/GB 安规或载流数值表。
5. **可选走线载流 / I²R 估算**：该层只可导向 `CONDITIONAL`，不单独产出 `BLOCKED`。
6. **隔离沙箱故障注入 / 变异击杀率**：对检查器做自测；不达标则给出 `UNVERIFIED_CHECKER`。
7. **多模型共识与分歧台账**：记录多家模型的共识与分歧，供仲裁与兼容性复现，但不能覆盖确定性硬门禁。
8. **类 IEC 62304 / ISO 14971 追溯证书**：输出可追溯的证据包（计划为 JSON 与 Markdown/HTML），将各层结果映射到放行结论。

## 范围说明

赛期内明确不做或不承诺的事项包括：复杂自动重布线；法定安规或医疗器械认证宣称（本工具为通用开源工程辅助，不替代法定检验与实板测试）；将版权标准数值表写入仓库；把商业仿真器或厂商加密模型作为评委复现依赖。

演示案例与代码将在赛期新建，并做脱敏公开。

## 许可证

Copyright 2026 minrbook

本项目采用 [Apache License 2.0](LICENSE) 许可。
