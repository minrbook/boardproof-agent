# BoardProof（板证）

面向 AI/人工生成 PCB 设计的可信验证 Agent（嘉立创EDA AI生态热身赛 · AI Agent 赛道）

#嘉立创EDA AI生态热身赛

**状态：开发中**

本仓库尚在实现中，目前含 3 个案例的重建脚本与规约文件（`cases/case1_pwr_led/`、`cases/case2_pwr_led_defect/`、`cases/case3_relay_isolation/`，不含工程文件本身，原因见各目录 README；各案例预期与实测见下文「案例」一节）。已实现：总放行仲裁器 `verdict_arbiter`（六态、优先级、规则 A）、`boardproof doctor` 环境检查（要求 `lceda-pro` 编辑器会话已连接，`connected:false` 报 `ENV_NOT_READY`）、`boardproof verify <工程> [--out DIR] [--spec PATH]` 的 L1（官方 ERC/DRC + BOM 最小门禁，BOM 现货核验未做；2026-12-06 定稿规则：原理图 ERC/DRC 的 warn 级违规不再阻断，改为进入 `conditionals`，总结论最高 `CONDITIONAL`，error / fatalError / 未知类型违规、PCB DRC failed 及空 BOM 仍为阻断）、L2（ngspice 批处理仿真，按 `--spec` 或工程目录下 `acceptance_spec.yaml` 执行 `.op` 与 `.tran` 并校验节点电压断言与元件电流断言，失败或层错误均阻断）、L3（NASA EEE-INST-002 降额核算，工作应力取 L2 `.op` 最差工况值，降额系数写在包内 `src/boardproof/profiles/desktop.yaml` 与 `strict.yaml`，当前 `verify` 固定使用默认 `desktop` profile，超过绝对额定阻断，超过降额限或手册缺关键参数记未检进入 `conditionals`）、L4（电气间隙/沿面爬电几何核验，从 `lceda-pro` 采集 PCB 几何并换算为 mm，用 `shapely` 计算同层异网最小电气间隙、用 `networkx` 可见性图计算沿板面绕挖槽的最短爬电路径，阈值全部来自 spec 的 `l4` 段且不内置安规标准数值，违规或层错误均阻断）、L5（走线 I²R 直流估算，对 spec `l5.nets` 列出的每个网络、每个有走线的铜层按同层线段累加长度、最小线宽、spec `l5.copper_thickness_mm` 铜厚、NBS Handbook 100 铜电阻率常数与 profile 环境温度估算 R、ΔV、ΔV%、I²R 与电流密度 J，超过 `desktop` profile `l5` 预警门限判 `WARN` 进入 `conditionals`，L5 永远不判规则阻断，缺参数、网络名写错、走线层缺铜厚或含暂不支持的铜层图元判层错误阻断）、L6（内存变异自证，对采集的 `.enet`/BOM/PCB 几何施加变异并按与 `verify` 相同方式重跑 L1–L4 判定，L1 只重判采集结果、不重跑官方 ERC/DRC，运行前后校验工程哈希，击杀率低于 spec `l6.min_kill_rate` 或无有效变异时判 `UNVERIFIED_CHECKER`，层错误判 `BLOCKED`，无关闭检查的 CLI 开关）与 L8（追溯证书：每次 `verify` 先写临时目录再整体改名，在证据包目录写出 `trust_evidence_pack.json`、`TRUST_CERTIFICATE.md`、`TRUST_CERTIFICATE.html`、`artifacts/` 与 `artifact_manifest.json`，任一步失败不留半成品，CLI 输出 `EVIDENCE_BUILD_ERROR`，退出码 2，不会输出放行结论），以及 `boardproof verify-pack <证据包目录>` 证据包清单比对命令。八层中第 1–6、8 层已实现，仅 L7 尚未实现，且 L7 默认非必需（不列入 `not_run`，仅严格模式下必需；`strict` 降额 profile 已有文件与测试覆盖，但严格模式、`--profile`、`--skip-llm` 参数尚未实现），默认模式下规则 A 已无「必需但未执行」的层。证据包 schema_version 9 把阻断原因、人工 ECO、灰区项、未执行层分别写入 `blocking_reasons`、`human_eco`、`conditionals`、`not_run`，新增 `tool`、`traceability_matrix`（由各层结果自动生成：需求、验证方法、状态、证据引用、剩余风险）、`disclaimers` 与 `layers.L8`，并在 `layers.L2` 记录仿真详情与工作点、在 `layers.L3` 记录降额 profile、逐项判定行、额定值来源与未检项、在 `layers.L4` 记录 `groups`、`pairs` 结果、全部异网间距行 `net_pairs`、几何摘要与免责说明、在 `layers.L5` 记录物理常数、门限、铜厚、报告声明与各网络逐层估算行 `rows`、在 `layers.L6` 记录门限、击杀率、工程哈希完整性、基线、各变异详情与汇总计数。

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

- `boardproof verify <工程路径> [--out DIR] [--spec PATH]`：工程为 `.eprj2` 单文件或 `.eprj3`（文件夹内的 `xxx.eprj3`，也可直接传该文件夹）；`--spec` 指定 L2 断言、L3 降额、L4 电气间隙/爬电、L5 走线 I²R 估算与 L6 变异自证配置文件 `acceptance_spec.yaml`，未传时默认取工程目录下同名文件，两者都没有则 L2 判层错误（阻断，失败闭合，L3、L4、L5、L6 亦判层错误）；L3、L5 当前固定使用包内默认 `desktop` profile（未提供 `--profile` 参数），也不提供关闭检查的 CLI 开关（测试内部钩子除外）。在临时副本上运行，不改动原工程，且仅在 `lceda-pro` 服务由本次 `verify` 自行拉起时才执行 `lceda-pro stop`（运行前已启动的服务保留不停止）；证据包目录为 `<DIR>/<工程名>_<时间戳>/`（默认 `DIR` 为 `evidence_out`），内含 `trust_evidence_pack.json`、`TRUST_CERTIFICATE.md`、`TRUST_CERTIFICATE.html`（单文件自包含，无脚本与外链）、`artifacts/`（`acceptance_spec.yaml`、`desktop` profile、`.enet` 网表、L2 生成的 SPICE 网表，缺哪个不写哪个）与 `artifact_manifest.json`（每个文件的路径、字节数、SHA-256）。先写临时目录再整体改名，任一步失败不留半成品：CLI 输出 `EVIDENCE_BUILD_ERROR`，退出码 2，不会输出放行结论；其余情况退出码暂定：`VERIFIED` 返回 0，其余返回 1（正式数值待定）。
- `verify` 输出与证据包字段：CLI 第一行输出总结论，之后仅在非空时依次输出 `阻断原因：`、`人工 ECO：`、`灰区项：`、`未执行（必需）：` 四段（每项一行 `- 文本`）；若 L7 为非必需且未运行，再输出一行 `L7：非必需，未运行`（不写入 `not_run`）；最后一行输出 `证据包：<路径>`；对应证据包（`schema_version` 9）中，`blocking_reasons` 为确定性阻断原因（`HOLD_FOR_HUMAN_ECO` / `CONDITIONAL` / `VERIFIED` 时为空），`human_eco` 为人工 ECO 事项（所有结论下原样保留），`conditionals` 为灰区项，`not_run` 为必需但未执行的层（不带前缀）；新增 `tool`、`traceability_matrix`（由各层结果自动生成：需求、验证方法、状态、证据引用、剩余风险）、`disclaimers` 与 `layers.L8`；L2 详细字段位于 `layers.L2`（含 `status`、spec 路径与 SHA-256、ngspice 版本、生成的 SPICE 网表、各元件模型记录、网络映射，以及各工况点的节点电压、元件工作点、电源电流、瞬态最小/最大值与断言结果，工作点供 L3 降额使用）；L3 详细字段位于 `layers.L3`（含 `status`、`profile` 名称/SHA-256/分界/文献、环境温度、spec 路径与 SHA-256、逐项判定行 `rows`、`unchecked`、`ratings`、`rating_notes`、`skipped_rules`）；L4 详细字段位于 `layers.L4`（含 `groups`、`pairs` 结果、全部异网间距行 `net_pairs`（层、网络、间隙、爬电、最近点坐标）、几何摘要与免责说明）；L5 详细字段位于 `layers.L5`（含 `status`、`reasons`、`conditionals`、`constants`、`thresholds`、`copper_thickness_mm`、`note` 与 `rows[]`（`net`、`layer`、`current_a`、`basis`、`nominal_v`、`segment_count`、`length_mm`、`min_width_mm`、`thickness_mm`、`area_mm2`、`rho_ohm_m`、`r_ohm`、`drop_v`、`drop_pct`、`power_w`、`j_a_per_mm2`、`status`））；L6 详细字段位于 `layers.L6`（含 `status`、`reasons`、`conditionals`、`min_kill_rate`、`kill_rate`、`note`、`integrity`（`before`/`after` 工程哈希）、`baseline`、`mutants` 列表（`id`、`category`、`summary`、`expected_layer`、`target`、`status`、`caught_by`、`caught_by_layer_error_only`、`layers`）与 `counts`）。实测示例片段：

  ```json
  {
    "verdict": "CONDITIONAL",
    "blocking_reasons": [],
    "human_eco": [],
    "conditionals": [
      "[L3] D1 结温未检：器件手册未给出 Tjmax/热阻（缺 tj_max_c、theta_ja_c_per_w），不编造数值，也不视为通过"
    ],
    "not_run": []
  }
  ```
- `boardproof verify <工程路径> --fix-plan`：**只出修复计划，不自动修改工程，由人执行修复**。按各层结果确定性生成修复候选项（L1 BOM 缺立创编号→补填编号、L1 原理图 ERC / PCB DRC→人工修正、L2 断言越限→人工改电路、L3 超额定或超降额→换更高额定器件、L4 隔离对间隙/爬电不足→改布局/开槽/扩板框、L5 I²R 预警→按门限反算所需线宽）；类别在 profile `fix_plan.whitelist` 内的列入修复计划（证据包 `fix_plan.planned`、CLI「修复计划（白名单内，由人执行）：」段），越界的写入人工 ECO（`human_eco`，经仲裁器：无硬伤时结论为 `HOLD_FOR_HUMAN_ECO`，有硬伤时仍为 `BLOCKED`，阻断原因不变）。默认白名单只有 `bom_fill_supplier_part`（执行者推荐值：探底中仅「改原理图器件 Supplier Part 属性」经实测可稳定写入），白名单加载失败判层错误阻断。证据包新增 `fix_plan` 段（未启用时为 `{"enabled": false}`），证书增加「修复计划（--fix-plan）」节；原工程哈希前后记录不变。
- `boardproof verify-pack <证据包目录>`：按 `artifact_manifest.json` 逐个比对目录内文件清单与 SHA-256，输出 `HASH_MISMATCH <path>`、`MISSING <path>`、`UNLISTED <path>`、`MANIFEST_ERROR <原因>`；全部一致输出 `OK` 且退出码 0，否则退出码 1。
- 运行需要 `lceda-pro`（嘉立创EDA专业版 CLI），L2 需要 `ngspice`（CI 通过 `apt` 安装）；Python 依赖含 `pyyaml>=6`，L4 新增 `shapely>=2`、`networkx>=3`（均为 BSD-3）。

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
- 命令退出码数值：**待定**（`doctor` 暂用 0 / 1，`verify` 暂用 0（`VERIFIED`）/ 1（其余放行结论）/ 2（`EVIDENCE_BUILD_ERROR`），`verify-pack` 为 0（`OK`）/ 1（校验失败））

## 八层证据

以下为设计中的八层证据，当前第 1 层已实现最小门禁、第 2–6 层与第 8 层已实现，仅第 7 层**尚未实现**：

1. **官方 CLI ERC/DRC + BOM 硬门禁** [已实现最小门禁（现货核验未做）]：用 `lceda-pro` 独立重跑 ERC/DRC，并校验制造包（Gerber / BOM / CPL）非空、BOM 立创编号与现货；其中原理图 ERC/DRC 的 warn 级违规不再阻断，改为进入 `conditionals`（总结论最高 `CONDITIONAL`），error / fatalError / 未知类型违规、PCB DRC failed 及空 BOM 仍判 `FAIL`（`BLOCKED`）。
2. **ngspice 批处理仿真** [已实现]：从 `lceda-pro` 导出的 `.enet`（JLCEDA 网表 JSON）自行转换为 SPICE 网表，按 `--spec` 指定的 `acceptance_spec.yaml`（未传时默认取工程目录下同名文件）对各工况执行 `.op` 与 `.tran`（瞬态从 `.op` 工作点起跑，不含上电过程）并校验节点电压断言与元件电流断言（元件电流断言格式为 `{id, element, nominal_a, tolerance_pct, source}`，目前只支持 `diode_vf` 元件的二极管正向电流，取 ngspice `@d1[id]` 器件电流，`.op`、瞬态最小值与最大值均需在区间内）；R、C 用 ngspice 内置理想元件，LED 用通用二极管模型（由 spec 给出 Vf 设定值与对应电流、N=2，按此反算 IS，不引用厂商数据，证据中标注 `generic`），LDO 用自写理想行为级子电路（输出 = min(Vset, Vin − Vdropout)，不含限流、静态电流与动态响应，证据中标注 `ideal`），电源连接器由理想直流电压源代替。代码不内置任何阈值、容差、压差、工况默认值，全部来自 spec。断言超出区间判 `FAIL`（阻断）；缺 spec 或 spec 缺字段、元件缺模型映射、网表导出失败、ngspice 不可用/超时（spec 中 `ngspice_timeout_s`）/非零退出、日志命中不收敛或奇异矩阵等特征、`.meas` 或 print 结果缺失均判层错误（阻断，失败闭合）。证据包（`schema_version` 9）的 `layers.L2` 记录 `status`、spec 路径与 SHA-256、ngspice 版本、生成的 SPICE 网表、每个元件的模型记录（`kind`、参数、`ideal`/`generic` 标记、来源）、网络映射，以及每个工况点的节点电压、元件工作点（电压、电流、功耗）、电源电流、瞬态最小/最大值与断言结果，工作点供 L3 降额使用。
3. **NASA EEE-INST-002 降额** [已实现]：依据公开的 NASA/TP—2003–212242（EEE-INST-002，2008-04 Incorporated Addendum 1，<https://nepp.nasa.gov/docuploads/FFB52B88-36AE-4378-A05B2C084B5EE2CC/EEE-INST-002_add1.pdf>）核算器件应力。工作应力取 L2 各工况点 `.op` 结果的最差值，L2 层错误时 L3 判层错误。降额系数写在包内 profile：`src/boardproof/profiles/desktop.yaml`（默认，环境温度 40°C）与 `src/boardproof/profiles/strict.yaml`，每个系数附文献编号、表号与 PDF 页码，`desktop` 偏离原文处逐条标注 `desktop_choice` 及理由；`strict` 目前仅有配置文件与测试覆盖，未提供 `--profile` 参数（`verify` 固定用 `desktop`）。默认 `desktop` profile 要点：电阻（RM 行）功率 0.60、电压 0.80 且不超过 `√(P降额×R)`、T1=70°C 起线性降额到 118°C 为 0；陶瓷电容电压 0.60（不采用「<10V 至少额定 100V」硬条件）；LED 按通用二极管行 `If` 0.50、`PIV` 0.70、`Pd` 0.50，并检查环境温度不超过器件工作温度上限；线性稳压器按 M4（PEM），输入电压 0.80（降额分母取推荐工作条件，应力比 1.0 分母取绝对极限）、输出电流 0.70、结温取 `0.70×额定` 与 85°C 较低者、`VIN−VOUT` 按手册对该器件版本规定的最大输入输出差的 0.9（定压版取保证条件的最大 VIN 减标称输出电压），结温按 `Tj=Ta+Pd×θJA` 估算且 `Pd` 按手册最大静态电流补入 `Iq_max×Vin`（弥补 L2 理想 LDO 不含静态电流）；连接器电流按厂家额定、电压按 25%×耐压、温度按额定减 25°C。分界：`desktop` 下超过厂家绝对额定（应力比 > 1.0）阻断，超过降额限但未超额定为灰区（进入 `conditionals`，结论最高 `CONDITIONAL`）；`strict` 按原文，超过降额限即阻断，启用陶瓷电容 `<10V` 至少额定 100V 硬条件，连接器电压取 25%×耐压与 75%×额定工作电压较小者，连接器触点电流需按线规（工程未给出时记未检）。额定值先读 `.enet` 中立创库元件 `props`（如 `Power(Watts)`、`Voltage Rating`、`Current Rating`、`Operating Temperature`），读不到才用 spec 的 `l3.parts.<位号>.ratings` 回落表（每项带值、文档、URL、位置，手册 PDF 不入库），两边数值不同时以立创库属性为准并在证据 `rating_notes` 记录，两边均缺失或位号在 spec 中缺降额类别均判层错误（阻断）。器件手册缺少的数据不编造，对应检查项记为「未检」进入 `conditionals`，不视为通过。证据包（`schema_version` 9）的 `layers.L3` 记录 `status`、`profile`（名称、SHA-256、分界、文献）、环境温度、spec 路径与 SHA-256、逐项判定行 `rows`（位号、应力项、工作应力、最差工况 `Vin`、额定、降额限、系数、额定应力比、降额应力比、状态、profile 出处）、`unchecked`、`ratings`（每个额定值的来源）、`rating_notes`、`skipped_rules`。
4. **自研爬电 / 电气间隙几何** [已实现]：从 `lceda-pro` 采集 PCB 几何（焊盘、走线、过孔、板框；`arc`/`fill`/覆铜等铜层图元暂不支持，出现即判层错误），换算为 mm，用 `shapely` 计算同层异网最小电气间隙，用 `networkx` 可见性图计算沿板面绕挖槽的最短爬电路径（宽度小于 spec `min_slot_width_mm` 的槽忽略）。阈值只来自案例 spec 的 `l4` 段：`groups`（电压组 → 网络）与 `pairs`（需隔离的组对，含 `min_clearance_mm`、`min_creepage_mm`、`source`）；代码与仓库不内置任何安规标准数值。任一隔离对实测间隙或爬电低于 spec 阈值判 `FAIL`（阻断）；显式声明的空 `pairs` 判 `PASS`；缺 `l4` 段、引用未定义的组、网络未归入任何组、读不到 PCB 几何、存在暂不支持的铜层图元均判层错误（阻断）。只做 2D 同层表层量测，不做 3D 空气包络求解；RECT 焊盘圆角按直角、通孔焊盘与过孔按实心计（偏保守）；暂不支持内层与 `arc`/`fill`/覆铜。测试含合成几何用例（两个电压组、一个隔离对，达标与违规各一，覆盖 `PASS` / `FAIL` 两条路径，门限写在用例自己的 spec 中并标注「测试用示例值」；另有挖槽与过窄槽用例）；案例 1 仅有一个电压组，只能说明 L4 不误报；案例 3 有低压/负载两个电压组，基础门限下 `PASS`、加严门限下 `FAIL`。证据包（`schema_version` 9）的 `layers.L4` 记录 `groups`、`pairs` 结果、全部异网间距行 `net_pairs`（层、网络、间隙、爬电、最近点坐标）、几何摘要与免责说明。
5. **走线 I²R 直流估算** [已实现]：对 spec `l5.nets` 列出的每个网络、每个有走线的铜层分别估算：等效长度 = 同网络同层线段长度累加（忽略覆铜，偏保守上限），线宽取最小线宽，铜厚取 spec `l5.copper_thickness_mm`（不解析工程文件）；铜电阻率常数取 `ρ20 = 1.7241e-8 Ω·m`、`α = 0.00393/°C`（NBS Handbook 100《Copper Wire Tables》，<https://nvlpubs.nist.gov/nistpubs/Legacy/hb/nbshandbook100.pdf>），温度取 profile 环境温度（`desktop` 为 `40°C`）；输出电阻 `R`、压降 `ΔV` 与 `ΔV%`、`I²R` 及电流密度 `J`。预警门限写在 `desktop` profile `l5` 段并标为用户设定：压降 ≤ 网络标称电压（spec `nominal_v`）的 `1%`，电流密度 ≤ `20 A/mm²`。超过门限判 L5 `WARN`，记入灰区项（结论最高 `CONDITIONAL`）；L5 永远不判 `BLOCKED` 的规则阻断。缺 `l5` 段、缺参数、网络名写错、走线层缺铜厚，或网络含暂不支持的铜层图元（`arc`/`polyline`/覆铜等）均判层错误（失败闭合，结论 `BLOCKED`）。报告声明：「仅为简单直流物理估算，未考虑铺铜散热、过孔热阻与环境对流，不可等同于 PCB 热仿真」。证据包（`schema_version` 9）的 `layers.L5` 记录 `status`、`reasons`、`conditionals`、`constants`、`thresholds`、`copper_thickness_mm`、`note` 与 `rows[]`（`net`、`layer`、`current_a`、`basis`、`nominal_v`、`segment_count`、`length_mm`、`min_width_mm`、`thickness_mm`、`area_mm2`、`rho_ohm_m`、`r_ohm`、`drop_v`、`drop_pct`、`power_w`、`j_a_per_mm2`、`status`）。
6. **隔离沙箱故障注入 / 变异击杀率** [已实现]：spec 必须提供 `l6.min_kill_rate`（缺失判层错误）。变异在内存中对采集数据（`.enet`、BOM、PCB 几何）施加，按与 `verify` 相同方式重跑 L1–L4 判定；L1 只重判采集结果，不重跑官方 ERC/DRC；「改真实工程并用 `lceda-pro` 重跑」暂缓。运行前后各计算一次工程哈希，不一致判层错误 `SANDBOX_INTEGRITY_VIOLATION`。变异类别包括 `net_open`、`net_move`、`attr_set`、`bom_clear_lcsc`、`clearance_shrink`（在内存中把隔离对一侧的焊盘、走线、过孔沿两组最近点连线平移，使最小间距缩到 spec 给定值，由 L4 判定）；带 `not_applicable` 的条目不施加、不计入分母；无法施加的条目不计入分母并给出灰区项。击杀定义为预期层出现基线没有的新阻断发现（`FAIL` 或 `ERROR`），记录被哪一层、哪条规则抓到（`kind` 为 `rule` 或 `layer_error`），只因层报错被抓到的单独标记 `caught_by_layer_error_only`。击杀率低于门限或无有效变异时 L6 判 `FAIL`、仲裁为 `UNVERIFIED_CHECKER`；L6 层错误仲裁为 `BLOCKED`。没有可关闭检查的 CLI 开关（测试内部钩子除外；测试中用内部钩子屏蔽 L3 时，案例 1 的 `M2_CAP_UNDERRATED` 存活、击杀率 `0.75`，仲裁为 `UNVERIFIED_CHECKER`，见 `tests/test_l6.py`）。证据包（`schema_version` 9）的 `layers.L6` 记录 `status`、`reasons`、`conditionals`、`min_kill_rate`、`kill_rate`、`note`、`integrity`（`before`/`after`）、`baseline`、`mutants`（`id`、`category`、`summary`、`expected_layer`、`target`、`status` 取 `KILLED`/`SURVIVED`/`NOT_APPLICABLE`/`INVALID`、`caught_by`、`caught_by_layer_error_only`、`layers`）与 `counts`。
7. **多模型共识与分歧台账** [尚未实现]：记录多家模型的共识与分歧，供仲裁与兼容性复现，但不能覆盖确定性硬门禁。
8. **追溯证书** [已实现]：每次 `verify` 在证据包目录写出 `trust_evidence_pack.json`、`TRUST_CERTIFICATE.md`、`TRUST_CERTIFICATE.html`（单文件自包含，无脚本与外链）、`artifacts/`（`acceptance_spec.yaml`、`desktop` profile、`.enet` 网表、L2 生成的 SPICE 网表，缺哪个不写哪个）和 `artifact_manifest.json`（每个文件的路径、字节数、SHA-256）。先写临时目录再整体改名，任一步失败不留半成品：CLI 输出 `EVIDENCE_BUILD_ERROR`，退出码 2，不会输出放行结论。证据包（`schema_version` 9）新增 `tool`、`traceability_matrix`（由各层结果自动生成：需求、验证方法、状态、证据引用、剩余风险）、`disclaimers`、`layers.L8`；证书含总结论、工程前后哈希、各层状态、阻断/灰区/未执行、L6 击杀率、追溯矩阵与免责声明；L7 默认非必需且未运行时，证书各层状态与追溯矩阵的状态列显示为「非必需，未运行」（证据包 JSON 仍为 `NOT_RUN`，不列入 `not_run`）。可用 `boardproof verify-pack <证据包目录>` 逐个比对清单（输出 `HASH_MISMATCH <path>`、`MISSING <path>`、`UNLISTED <path>`、`MANIFEST_ERROR <原因>`，全部一致输出 `OK` 退出码 0，否则退出码 1）。SHA-256 清单只能发现证据包内容被改动，不能防止整体重新生成；没有数字签名。

## 案例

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

赛期内明确不做或不承诺的事项包括：复杂自动重布线；法定安规或医疗器械认证宣称（本工具为通用开源工程辅助，不替代法定检验与实板测试）；将版权标准数值表写入仓库；把商业仿真器或厂商加密模型作为评委复现依赖。

演示案例与代码将在赛期新建，并做脱敏公开。

## 许可证

Copyright 2026 minrbook

本项目采用 [Apache License 2.0](LICENSE) 许可。

## 已知局限

- Advanced Monolithic Systems 原厂 AMS1117 手册（<https://datasheet.octopart.com/AMS1117-3.3-Advanced-Monolithic-Systems-datasheet-31830847.pdf>）第 3 页 Note 5 写明：1.5V ≤ (VIN − VOUT) ≤ 12V 时输出电流大于 10mA 才保证稳压（最小负载电流 10mA）。案例 1 负载约 1.3mA，低于该值。本板实际器件 YONGYUTAI C2891839 手册未给出最小负载要求；L2 的理想 LDO 模型不能反映这一效应；BoardProof 目前不对此设门限。
- L2 使用理想 LDO 与通用 LED 模型，元件电流断言目前只支持 `diode_vf` 元件；L3 结论只针对理想仿真工作点与 desktop profile。
- L4 只做 2D 同层表层量测，不做 3D 空气包络求解；RECT 焊盘圆角按直角、通孔焊盘与过孔按实心计（偏保守）；暂不支持内层与 `arc`/`fill`/覆铜。阈值只来自用户 spec；案例 1 只有一个电压组，隔离对的真实工程判定由案例 3 覆盖。
- L5 仅为简单直流物理估算，未考虑铺铜散热、过孔热阻与环境对流，不可等同于 PCB 热仿真；等效长度按同网络同层线段长度累加（忽略覆铜，偏保守上限），线宽取最小线宽，铜厚取 spec `l5.copper_thickness_mm`（不解析工程文件），暂不支持 `arc`/`polyline`/覆铜等铜层图元；预警门限写在 `desktop` profile `l5` 段并标为用户设定，超限仅报 `WARN` 进入灰区项，不判规则阻断。
- L6 变异在内存中对采集数据（`.enet`、BOM、PCB 几何）施加，L1 只重判采集结果、不重跑官方 ERC/DRC；「改真实工程并用 `lceda-pro` 重跑」暂缓。
- L8 证据包的 SHA-256 清单只能发现证据包内容被改动，不能防止整体重新生成；没有数字签名。
