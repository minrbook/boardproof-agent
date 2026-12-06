# BoardProof（板证）

面向 AI/人工生成 PCB 设计的可信验证 Agent（嘉立创EDA AI生态热身赛 · AI Agent 赛道）

#嘉立创EDA AI生态热身赛

**状态：开发中**

本仓库尚在实现中，目前含案例 1 的重建脚本与 L2 断言文件 `cases/case1_pwr_led/`（不含工程文件本身，原因见该目录 README），不含验收结果或基准数据。已实现：总放行仲裁器 `verdict_arbiter`（六态、优先级、规则 A）、`boardproof doctor` 环境检查（要求 `lceda-pro` 编辑器会话已连接，`connected:false` 报 `ENV_NOT_READY`）、`boardproof verify <工程> [--out DIR] [--spec PATH]` 的 L1（官方 ERC/DRC + BOM 最小门禁，BOM 现货核验未做；2026-12-06 定稿规则：原理图 ERC/DRC 的 warn 级违规不再阻断，改为进入 `conditionals`，总结论最高 `CONDITIONAL`，error / fatalError / 未知类型违规、PCB DRC failed 及空 BOM 仍为阻断）与 L2（ngspice 批处理仿真，按 `--spec` 或工程目录下 `acceptance_spec.yaml` 执行 `.op` 与 `.tran` 并校验节点断言，失败或层错误均阻断）。L3–L8 尚未实现，其中 L7 默认非必需（不列入 `not_run`，仅严格模式下必需；严格模式、`--profile`、`--skip-llm` 参数尚未实现），默认模式下 `verify` 将必需但未执行的 L3–L6、L8（共 5 个）列入 `not_run`，因此当前最高结论仍为 `CONDITIONAL`，不可能出 `VERIFIED`。证据包 schema_version 4 把阻断原因、人工 ECO、灰区项、未执行层分别写入 `blocking_reasons`、`human_eco`、`conditionals`、`not_run`，并在 `layers.L2` 记录仿真详情与工作点。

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
| `CONDITIONAL` | 带条件放行：无硬伤阻断，但仍有待确认事项，例如降额落在需签核区间、可选 I²R 超预警、多模型存在未裁决分歧、BOM 未能核验实时库存、未执行语义审查，或必需层尚未执行（列入证据包 `not_run`）。 |
| `VERIFIED` | 验证通过：环境就绪，L1（官方 CLI ERC/DRC）为 PASS 且制造包非空，确定性硬门禁与必填仿真断言通过、无确定性层 ERROR，检查器自证达标，且必需但未执行的层列表为空；可进入打样前的人工终审。 |

## 六态优先级

仲裁器（`src/boardproof/verdict_arbiter.py`）按 `ENV_NOT_READY` > `UNVERIFIED_CHECKER` > `BLOCKED` > `HOLD_FOR_HUMAN_ECO` > `CONDITIONAL` > `VERIFIED` 的严格降序裁定。`BLOCKED` 与 `HOLD_FOR_HUMAN_ECO` 并发时输出 `BLOCKED`，越界 ECO 事项不再并入阻断原因，而是单独原样写入 `human_eco`。失败闭合：`VERIFIED` 要求 L1（ERC/DRC）为 PASS；任一确定性层 ERROR 计为阻断。规则 A（必需层未执行）：仲裁器记录「必需但未执行的层」（`Evidence.not_run`），该列表非空时总结论最高为 `CONDITIONAL`；未执行层只写入 `Decision.not_run` / 证据包 `not_run`，灰区项只写入 `conditionals`，`Decision.reasons` / 证据包 `blocking_reasons` 只含确定性阻断原因（`CONDITIONAL` 与 `VERIFIED` 时为空），三者在任何结论下都原样输出；有更高优先级结论（`BLOCKED` / `HOLD_FOR_HUMAN_ECO` / `UNVERIFIED_CHECKER` / `ENV_NOT_READY`）触发时仍按原优先级裁定，不受它影响；因此 `VERIFIED` 还要求「必需但未执行的层列表为空」。大模型意见只能产生灰区项，无法推翻红牌，也不得升为 `BLOCKED`。

## 快速开始

```bash
pip install -e ".[dev]"
pytest
boardproof doctor   # 探测 lceda-pro 与 ngspice，不可用则报 ENV_NOT_READY
```

### 用法

- `boardproof verify <工程路径> [--out DIR] [--spec PATH]`：工程为 `.eprj2` 单文件或 `.eprj3`（文件夹内的 `xxx.eprj3`，也可直接传该文件夹）；`--spec` 指定 L2 断言文件 `acceptance_spec.yaml`，未传时默认取工程目录下同名文件，两者都没有则 L2 判层错误（阻断，失败闭合）。在临时副本上运行，不改动原工程，且仅在 `lceda-pro` 服务由本次 `verify` 自行拉起时才执行 `lceda-pro stop`（运行前已启动的服务保留不停止）；证据包写入 `<DIR>/<工程名>_<时间戳>/trust_evidence_pack.json`，默认 `DIR` 为 `evidence_out`。退出码暂定：`VERIFIED` 返回 0，其余返回 1（正式数值待定）。
- `verify` 输出与证据包字段：CLI 第一行输出总结论，之后仅在非空时依次输出 `阻断原因：`、`人工 ECO：`、`灰区项：`、`未执行（必需）：` 四段（每项一行 `- 文本`），最后一行输出 `证据包：<路径>`；对应证据包（`schema_version` 4）中，`blocking_reasons` 为确定性阻断原因（`HOLD_FOR_HUMAN_ECO` / `CONDITIONAL` / `VERIFIED` 时为空），`human_eco` 为人工 ECO 事项（所有结论下原样保留），`conditionals` 为灰区项，`not_run` 为必需但未执行的层（不带前缀）；L2 详细字段位于 `layers.L2`（含 `status`、spec 路径与 SHA-256、ngspice 版本、生成的 SPICE 网表、各元件模型记录、网络映射，以及各工况点的节点电压、元件工作点、电源电流、瞬态最小/最大值与断言结果，工作点供后续 L3 降额使用）。实测示例片段：

  ```json
  {
    "verdict": "CONDITIONAL",
    "blocking_reasons": [],
    "human_eco": [],
    "conditionals": [],
    "not_run": [
      "L3 降额",
      "L4 爬电/电气间隙",
      "L5 I²R 估算",
      "L6 变异击杀率",
      "L8 追溯证书"
    ]
  }
  ```
- 运行需要 `lceda-pro`（嘉立创EDA专业版 CLI），L2 需要 `ngspice`（CI 通过 `apt` 安装）；Python 依赖含 `pyyaml>=6`。

### 复现环境（lceda-pro，Linux x64）

从官方下载 `lceda-pro-linux-x64-4.1.124.zip`，校验 SHA-256 为 `61e4c913377856f3ef770a0bf5e2f252bf9e7cf6a4b42f79f6a58a8bd407c43f`（本项目实测值，官方未公布校验和），解压后把可执行文件软链到 `PATH`，例如：

```bash
sha256sum lceda-pro-linux-x64-4.1.124.zip   # 应为上述值
unzip lceda-pro-linux-x64-4.1.124.zip -d ~/lceda-pro-4.1.124
ln -s ~/lceda-pro-4.1.124/lceda-pro/lceda-pro ~/.local/bin/lceda-pro
lceda-pro doctor   # 返回 JSON 信封；`value.connected` 为 false 属正常（尚未 open 工程）
```

说明：不提供一键安装脚本；无图形界面的环境运行时 stderr 会出现 GPU 初始化报错，属已知现象，BoardProof 只解析 stdout 的 JSON。

## 待定事项

以下事项尚待拍板，代码中以 `TODO(待定)` 标注，当前不实现：

- 原待定项（`--skip-llm` 结论上限、未给 `--models` 时第 7 层行为，Q17）**已定稿（2026-12-06）**：L7 多模型层默认非必需（不列入 `not_run`），默认模式下未给 `--models` 或使用 `--skip-llm` 均不阻止 `VERIFIED`（其余必需层 L1–L6、L8 全通过且无灰区项时可得 `VERIFIED`）；仅严格模式下 L7 为必需层，未执行或使用 `--skip-llm` 时列入 `not_run`、结论最高 `CONDITIONAL`（严格模式、`--profile`、`--skip-llm` 参数尚未实现）。
- 命令退出码数值：**待定**（`doctor` 暂用 0 / 1，`verify` 暂用 0（`VERIFIED`）/ 1（其余））

## 八层证据

以下为设计中的八层证据，当前第 1 层已实现最小门禁、第 2 层已实现，第 3–8 层**尚未实现**：

1. **官方 CLI ERC/DRC + BOM 硬门禁** [已实现最小门禁（现货核验未做）]：用 `lceda-pro` 独立重跑 ERC/DRC，并校验制造包（Gerber / BOM / CPL）非空、BOM 立创编号与现货；其中原理图 ERC/DRC 的 warn 级违规不再阻断，改为进入 `conditionals`（总结论最高 `CONDITIONAL`），error / fatalError / 未知类型违规、PCB DRC failed 及空 BOM 仍判 `FAIL`（`BLOCKED`）。
2. **ngspice 批处理仿真** [已实现]：从 `lceda-pro` 导出的 `.enet`（JLCEDA 网表 JSON）自行转换为 SPICE 网表，按 `--spec` 指定的 `acceptance_spec.yaml`（未传时默认取工程目录下同名文件）对各工况执行 `.op` 与 `.tran`（瞬态从 `.op` 工作点起跑，不含上电过程）并校验节点断言；R、C 用 ngspice 内置理想元件，LED 用通用二极管模型（由 spec 给出 Vf 设定值与对应电流、N=2，按此反算 IS，不引用厂商数据，证据中标注 `generic`），LDO 用自写理想行为级子电路（输出 = min(Vset, Vin − Vdropout)，不含限流、静态电流与动态响应，证据中标注 `ideal`），电源连接器由理想直流电压源代替。代码不内置任何阈值、容差、压差、工况默认值，全部来自 spec。断言超出区间判 `FAIL`（阻断）；缺 spec 或 spec 缺字段、元件缺模型映射、网表导出失败、ngspice 不可用/超时（spec 中 `ngspice_timeout_s`）/非零退出、日志命中不收敛或奇异矩阵等特征、`.meas` 或 print 结果缺失均判层错误（阻断，失败闭合）。证据包（`schema_version` 4）的 `layers.L2` 记录 `status`、spec 路径与 SHA-256、ngspice 版本、生成的 SPICE 网表、每个元件的模型记录（`kind`、参数、`ideal`/`generic` 标记、来源）、网络映射，以及每个工况点的节点电压、元件工作点（电压、电流、功耗）、电源电流、瞬态最小/最大值与断言结果，工作点供后续 L3 降额使用。
3. **NASA EEE-INST-002 降额** [尚未实现]：按公开的 NASA EEE-INST-002（April 2008 + Addendum I）规则核算器件应力。
4. **自研爬电 / 电气间隙几何** [尚未实现]：用自研几何引擎核验间距；阈值由用户自行提供，不内置 IEC/GB 安规或载流数值表。
5. **可选走线载流 / I²R 估算** [尚未实现]：该层只可导向 `CONDITIONAL`，不单独产出 `BLOCKED`。
6. **隔离沙箱故障注入 / 变异击杀率** [尚未实现]：对检查器做自测；不达标则给出 `UNVERIFIED_CHECKER`。
7. **多模型共识与分歧台账** [尚未实现]：记录多家模型的共识与分歧，供仲裁与兼容性复现，但不能覆盖确定性硬门禁。
8. **类 IEC 62304 / ISO 14971 追溯证书** [尚未实现]：输出可追溯的证据包（计划为 JSON 与 Markdown/HTML），将各层结果映射到放行结论。

## 范围说明

赛期内明确不做或不承诺的事项包括：复杂自动重布线；法定安规或医疗器械认证宣称（本工具为通用开源工程辅助，不替代法定检验与实板测试）；将版权标准数值表写入仓库；把商业仿真器或厂商加密模型作为评委复现依赖。

演示案例与代码将在赛期新建，并做脱敏公开。

## 许可证

Copyright 2026 minrbook

本项目采用 [Apache License 2.0](LICENSE) 许可。
