# BoardProof 详细参考

安装步骤和测试案例见 [README.md](../README.md)。

## 命令与证据包字段

- `boardproof verify <工程路径> [--out DIR] [--spec PATH] [--profile NAME|PATH] [--models 通道:模型,... | --skip-llm]`：工程为 `.eprj2` 单文件或 `.eprj3`（文件夹内的 `xxx.eprj3`，也可直接传该文件夹）；`--spec` 指定 L2 断言、L3 降额、L4 电气间隙/爬电、L5 走线 I²R 估算与 L6 变异自证配置文件 `acceptance_spec.yaml`，未传时默认取工程目录下同名文件，两者都没有则 L2 判层错误（阻断，失败闭合，L3、L4、L5、L6 亦判层错误）；`--profile` 选降额 profile：内置 `desktop`（默认）或 `strict`，也可给 YAML 文件路径；该 profile 同时决定 L3 降额系数、L4 的严格门限（spec `l4.pairs[].strict`，未给则沿用基础门限）、L5 预警门限与修复计划白名单。解析失败时各层判为 `ERROR`。`--skip-llm` 仅跳过 L7，与 `--models` 互斥。在临时副本上运行，不改动原工程，且仅在 `lceda-pro` 服务由本次 `verify` 自行拉起时才执行 `lceda-pro stop`（运行前已启动的服务保留不停止）；证据包目录为 `<DIR>/<工程名>_<时间戳>/`（默认 `DIR` 为 `evidence_out`），内含 `trust_evidence_pack.json`、`TRUST_CERTIFICATE.md`、`TRUST_CERTIFICATE.html`（单文件自包含，无脚本与外链）、`artifacts/`（`acceptance_spec.yaml`、所用 profile、`.enet` 网表、L2 生成的 SPICE 网表，缺哪个不写哪个）与 `artifact_manifest.json`（每个文件的路径、字节数、SHA-256）。先写临时目录再整体改名，任一步失败不留半成品：CLI 输出 `EVIDENCE_BUILD_ERROR`，退出码 2，不会输出放行结论；其余情况退出码暂定：`VERIFIED` 返回 0，其余返回 1（正式数值待定）。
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

## 复现环境

### Linux x64

从官方下载 `lceda-pro-linux-x64-4.1.124.zip`，校验 SHA-256 为 `61e4c913377856f3ef770a0bf5e2f252bf9e7cf6a4b42f79f6a58a8bd407c43f`（本项目实测值，官方未公布校验和），解压后把可执行文件软链到 `PATH`，例如：

```bash
sha256sum lceda-pro-linux-x64-4.1.124.zip   # 应为上述值
unzip lceda-pro-linux-x64-4.1.124.zip -d ~/lceda-pro-4.1.124
ln -s ~/lceda-pro-4.1.124/lceda-pro/lceda-pro ~/.local/bin/lceda-pro
lceda-pro doctor   # 返回 JSON 信封；`value.connected` 为 false 属正常（尚未 open 工程）
```

说明：不提供一键安装脚本；无图形界面的环境运行时 stderr 会出现 GPU 初始化报错，属已知现象，BoardProof 只解析 stdout 的 JSON。

### Windows PowerShell

确认 PowerShell 可调用 `python` 和 `ngspice`。运行整工程验证或重建时，将嘉立创 EDA 专业版 CLI 目录也加到 `PATH`。在仓库根目录运行。

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
.venv\Scripts\boardproof.exe doctor
.venv\Scripts\python.exe cases/rebuild.py case3 evidence_out/case3
.venv\Scripts\boardproof.exe verify evidence_out/case3/case3_relay_isolation --spec cases/case3_relay_isolation/acceptance_spec.yaml
```

案例 1–3 的重建命令默认查找用户文档目录下的 `LCEDA-Pro/projects`。如果编辑器使用其他工程目录，请加 `--projects-dir "<编辑器工程目录>"`。历史 Bash 入口接受 `LCEDA_PROJECTS_DIR` 和 `LCEDA_BIN` 环境变量。

## 待定事项

以下事项尚待拍板，代码中以 `TODO(待定)` 标注，当前不实现：

- 原待定项（`--skip-llm` 结论上限、未给 `--models` 时第 7 层行为，Q17）**已定稿（2026-12-06）**：L7 多模型层默认非必需（不列入 `not_run`），默认模式下未给 `--models` 或使用 `--skip-llm` 均不阻止 `VERIFIED`（其余必需层 L1–L6、L8 全通过且无灰区项时可得 `VERIFIED`）；仅严格模式下 L7 为必需层，未执行或使用 `--skip-llm` 时列入 `not_run`、结论最高 `CONDITIONAL`（`--profile strict` 且未给 `--models` 或使用 `--skip-llm` 时，L7 列入 `not_run`、结论最高 `CONDITIONAL`；默认模式下 `--skip-llm` 不阻止 `VERIFIED`，证据包 `layers.L7.skipped` 记录该选择）。
- 命令退出码数值：**待定**（`doctor` 暂用 0 / 1，`verify` 暂用 0（`VERIFIED`）/ 1（其余放行结论）/ 2（`EVIDENCE_BUILD_ERROR`），`verify-pack` 为 0（`OK`）/ 1（校验失败））

## 八层证据

1. **官方 CLI ERC/DRC + BOM 硬门禁** [现货核验未接入]：用 `lceda-pro` 独立重跑 ERC/DRC，并检查 BOM 是否非空、必填列和立创编号是否齐全；其中原理图 ERC/DRC 的 warn 级违规不再阻断，改为进入 `conditionals`（总结论最高 `CONDITIONAL`），error / fatalError / 未知类型违规、PCB DRC failed 及空 BOM 仍判 `FAIL`（`BLOCKED`）。
2. **ngspice 批处理仿真** [已实现]：从 `lceda-pro` 导出的 `.enet`（JLCEDA 网表 JSON）自行转换为 SPICE 网表，按 `--spec` 指定的 `acceptance_spec.yaml`（未传时默认取工程目录下同名文件）对各工况执行 `.op` 与 `.tran`（瞬态从 `.op` 工作点起跑，不含上电过程）并校验节点电压断言与元件电流断言（元件电流断言格式为 `{id, element, nominal_a, tolerance_pct, source}`，目前只支持 `diode_vf` 元件的二极管正向电流，取 ngspice `@d1[id]` 器件电流，`.op`、瞬态最小值与最大值均需在区间内）；R、C 用 ngspice 内置理想元件，LED 用通用二极管模型（由 spec 给出 Vf 设定值与对应电流、N=2，按此反算 IS，不引用厂商数据，证据中标注 `generic`），LDO 用自写理想行为级子电路（输出 = min(Vset, Vin − Vdropout)，不含限流、静态电流与动态响应，证据中标注 `ideal`），电源连接器由理想直流电压源代替。代码不内置任何阈值、容差、压差、工况默认值，全部来自 spec。断言超出区间判 `FAIL`（阻断）；缺 spec 或 spec 缺字段、元件缺模型映射、网表导出失败、ngspice 不可用/超时（spec 中 `ngspice_timeout_s`）/非零退出、日志命中不收敛或奇异矩阵等特征、`.meas` 或 print 结果缺失均判层错误（阻断，失败闭合）。证据包（`schema_version` 9）的 `layers.L2` 记录 `status`、spec 路径与 SHA-256、ngspice 版本、生成的 SPICE 网表、每个元件的模型记录（`kind`、参数、`ideal`/`generic` 标记、来源）、网络映射，以及每个工况点的节点电压、元件工作点（电压、电流、功耗）、电源电流、瞬态最小/最大值与断言结果，工作点供 L3 降额使用。
3. **NASA EEE-INST-002 降额** [已实现]：依据公开的 NASA/TP—2003–212242（EEE-INST-002，2008-04 Incorporated Addendum 1，<https://nepp.nasa.gov/docuploads/FFB52B88-36AE-4378-A05B2C084B5EE2CC/EEE-INST-002_add1.pdf>）核算器件应力。工作应力取 L2 各工况点 `.op` 结果的最差值，L2 层错误时 L3 判层错误。降额系数写在包内 profile：`src/boardproof/profiles/desktop.yaml`（默认，环境温度 40°C）与 `src/boardproof/profiles/strict.yaml`，每个系数附文献编号、表号与 PDF 页码，`desktop` 偏离原文处逐条标注 `desktop_choice` 及理由；`strict` 由 `--profile strict` 选用：超过降额限即阻断，并以 spec `l4.pairs[].strict` 作为隔离门限。默认 `desktop` profile 要点：电阻（RM 行）功率 0.60、电压 0.80 且不超过 `√(P降额×R)`、T1=70°C 起线性降额到 118°C 为 0；陶瓷电容电压 0.60（不采用「<10V 至少额定 100V」硬条件）；LED 按通用二极管行 `If` 0.50、`PIV` 0.70、`Pd` 0.50，并检查环境温度不超过器件工作温度上限；线性稳压器按 M4（PEM），输入电压 0.80（降额分母取推荐工作条件，应力比 1.0 分母取绝对极限）、输出电流 0.70、结温取 `0.70×额定` 与 85°C 较低者、`VIN−VOUT` 按手册对该器件版本规定的最大输入输出差的 0.9（定压版取保证条件的最大 VIN 减标称输出电压），结温按 `Tj=Ta+Pd×θJA` 估算且 `Pd` 按手册最大静态电流补入 `Iq_max×Vin`（弥补 L2 理想 LDO 不含静态电流）；连接器电流按厂家额定、电压按 25%×耐压、温度按额定减 25°C。分界：`desktop` 下超过厂家绝对额定（应力比 > 1.0）阻断，超过降额限但未超额定为灰区（进入 `conditionals`，结论最高 `CONDITIONAL`）；`strict` 按原文，超过降额限即阻断，启用陶瓷电容 `<10V` 至少额定 100V 硬条件，连接器电压取 25%×耐压与 75%×额定工作电压较小者，连接器触点电流需按线规（工程未给出时记未检）。额定值先读 `.enet` 中立创库元件 `props`（如 `Power(Watts)`、`Voltage Rating`、`Current Rating`、`Operating Temperature`），读不到才用 spec 的 `l3.parts.<位号>.ratings` 回落表（每项带值、文档、URL、位置，手册 PDF 不入库），两边数值不同时以立创库属性为准并在证据 `rating_notes` 记录，两边均缺失或位号在 spec 中缺降额类别均判层错误（阻断）。器件手册缺少的数据不编造，对应检查项记为「未检」进入 `conditionals`，不视为通过。证据包（`schema_version` 9）的 `layers.L3` 记录 `status`、`profile`（名称、SHA-256、分界、文献）、环境温度、spec 路径与 SHA-256、逐项判定行 `rows`（位号、应力项、工作应力、最差工况 `Vin`、额定、降额限、系数、额定应力比、降额应力比、状态、profile 出处）、`unchecked`、`ratings`（每个额定值的来源）、`rating_notes`、`skipped_rules`。
4. **自研爬电 / 电气间隙几何** [已实现]：从 `lceda-pro` 采集 PCB 几何（焊盘、走线、过孔、板框；`arc`/`fill`/覆铜等铜层图元暂不支持，出现即判层错误），换算为 mm，用 `shapely` 计算同层异网最小电气间隙，用 `networkx` 可见性图计算沿板面绕挖槽的最短爬电路径（宽度小于 spec `min_slot_width_mm` 的槽忽略）。阈值只来自案例 spec 的 `l4` 段：`groups`（电压组 → 网络）与 `pairs`（需隔离的组对，含 `min_clearance_mm`、`min_creepage_mm`、`source`）；代码与仓库不内置任何安规标准数值。任一隔离对实测间隙或爬电低于 spec 阈值判 `FAIL`（阻断）；显式声明的空 `pairs` 判 `PASS`；缺 `l4` 段、引用未定义的组、网络未归入任何组、读不到 PCB 几何、存在暂不支持的铜层图元均判层错误（阻断）。只做 2D 同层表层量测，不做 3D 空气包络求解；RECT 焊盘圆角按直角、通孔焊盘与过孔按实心计（偏保守）；暂不支持内层与 `arc`/`fill`/覆铜。测试含合成几何用例（两个电压组、一个隔离对，达标与违规各一，覆盖 `PASS` / `FAIL` 两条路径，门限写在用例自己的 spec 中并标注「测试用示例值」；另有挖槽与过窄槽用例）；案例 1 覆盖单电压组、无隔离对的情形；案例 3 有低压/负载两个电压组，基础门限下 `PASS`、加严门限下 `FAIL`。证据包（`schema_version` 9）的 `layers.L4` 记录 `groups`、`pairs` 结果、全部异网间距行 `net_pairs`（层、网络、间隙、爬电、最近点坐标）、几何摘要与免责说明。
5. **走线 I²R 直流估算** [已实现]：对 spec `l5.nets` 列出的每个网络、每个有走线的铜层分别估算：等效长度 = 同网络同层线段长度累加（忽略覆铜，偏保守上限），线宽取最小线宽，铜厚取 spec `l5.copper_thickness_mm`（不解析工程文件）；铜电阻率常数取 `ρ20 = 1.7241e-8 Ω·m`、`α = 0.00393/°C`（NBS Handbook 100《Copper Wire Tables》，<https://nvlpubs.nist.gov/nistpubs/Legacy/hb/nbshandbook100.pdf>），温度取 profile 环境温度（`desktop` 为 `40°C`）；输出电阻 `R`、压降 `ΔV` 与 `ΔV%`、`I²R` 及电流密度 `J`。预警门限写在 `desktop` profile `l5` 段并标为用户设定：压降 ≤ 网络标称电压（spec `nominal_v`）的 `1%`，电流密度 ≤ `20 A/mm²`。超过门限判 L5 `WARN`，记入灰区项（结论最高 `CONDITIONAL`）；L5 永远不判 `BLOCKED` 的规则阻断。缺 `l5` 段、缺参数、网络名写错、走线层缺铜厚，或网络含暂不支持的铜层图元（`arc`/`polyline`/覆铜等）均判层错误（失败闭合，结论 `BLOCKED`）。报告声明：「仅为简单直流物理估算，未考虑铺铜散热、过孔热阻与环境对流，不可等同于 PCB 热仿真」。证据包（`schema_version` 9）的 `layers.L5` 记录 `status`、`reasons`、`conditionals`、`constants`、`thresholds`、`copper_thickness_mm`、`note` 与 `rows[]`（`net`、`layer`、`current_a`、`basis`、`nominal_v`、`segment_count`、`length_mm`、`min_width_mm`、`thickness_mm`、`area_mm2`、`rho_ohm_m`、`r_ohm`、`drop_v`、`drop_pct`、`power_w`、`j_a_per_mm2`、`status`）。
6. **隔离沙箱故障注入 / 变异击杀率** [已实现]：spec 必须提供 `l6.min_kill_rate`（缺失判层错误）。变异在内存中对采集数据（`.enet`、BOM、PCB 几何）施加，按与 `verify` 相同方式重跑 L1–L4 判定；L1 只重判采集结果，不重跑官方 ERC/DRC；「改真实工程并用 `lceda-pro` 重跑」暂缓。运行前后各计算一次工程哈希，不一致判层错误 `SANDBOX_INTEGRITY_VIOLATION`。变异类别包括 `net_open`、`net_move`、`attr_set`、`bom_clear_lcsc`、`clearance_shrink`（在内存中把隔离对一侧的焊盘、走线、过孔沿两组最近点连线平移，使最小间距缩到 spec 给定值，由 L4 判定）；带 `not_applicable` 的条目不施加、不计入分母；无法施加的条目不计入分母并给出灰区项。击杀定义为预期层出现基线没有的新阻断发现（`FAIL` 或 `ERROR`），记录被哪一层、哪条规则抓到（`kind` 为 `rule` 或 `layer_error`），只因层报错被抓到的单独标记 `caught_by_layer_error_only`。击杀率低于门限或无有效变异时 L6 判 `FAIL`、仲裁为 `UNVERIFIED_CHECKER`；L6 层错误仲裁为 `BLOCKED`。没有可关闭检查的 CLI 开关（测试内部钩子除外；测试中用内部钩子屏蔽 L3 时，案例 1 的 `M2_CAP_UNDERRATED` 存活、击杀率 `0.75`，仲裁为 `UNVERIFIED_CHECKER`，见 `tests/test_l6.py`）。证据包（`schema_version` 9）的 `layers.L6` 记录 `status`、`reasons`、`conditionals`、`min_kill_rate`、`kill_rate`、`note`、`integrity`（`before`/`after`）、`baseline`、`mutants`（`id`、`category`、`summary`、`expected_layer`、`target`、`status` 取 `KILLED`/`SURVIVED`/`NOT_APPLICABLE`/`INVALID`、`caught_by`、`caught_by_layer_error_only`、`layers`）与 `counts`。
7. **模型预测台账** [已实现]：`--models 通道:模型,...` 或 `review` 命令触发。模型只拿到 L2 生成的 SPICE 网表、网络名映射与工况，拿不到仿真结果与断言，逐项预测节点电压与元件电流；预测值按 spec `l7` 段的 `tolerance_pct`、`abs_floor_v`、`abs_floor_a` 与 L2 `.op` 结果比对，分相符、数值相符但方向相反、不符、未作答四种，写入台账（`l7_ledger.json` / `l7_ledger.md`）。模型提出、仿真无法裁决的疑点原样列为待人工确认项。通道：`claude`（Claude Code CLI，无工具）、`codex`（Codex CLI，只读沙箱）、`bl`（阿里云百炼）、`openai`（任意兼容接口）。调用失败、格式不符、配额耗尽只记灰区项，不影响其余模型，也不改变放行结论；所有模型都失败时本层判 ERROR。模型意见只进灰区项：不能推翻 `BLOCKED`，也不能把结论升为 `VERIFIED`。
8. **追溯证书** [已实现]：每次 `verify` 在证据包目录写出 `trust_evidence_pack.json`、`TRUST_CERTIFICATE.md`、`TRUST_CERTIFICATE.html`（单文件自包含，无脚本与外链）、`artifacts/`（`acceptance_spec.yaml`、所用 profile、`.enet` 网表、L2 生成的 SPICE 网表，缺哪个不写哪个）和 `artifact_manifest.json`（每个文件的路径、字节数、SHA-256）。先写临时目录再整体改名，任一步失败不留半成品：CLI 输出 `EVIDENCE_BUILD_ERROR`，退出码 2，不会输出放行结论。证据包（`schema_version` 9）新增 `tool`、`traceability_matrix`（由各层结果自动生成：需求、验证方法、状态、证据引用、剩余风险）、`disclaimers`、`layers.L8`；证书含总结论、工程前后哈希、各层状态、阻断/灰区/未执行、L6 击杀率、追溯矩阵与免责声明；L7 默认非必需且未运行时，证书各层状态与追溯矩阵的状态列显示为「非必需，未运行」（证据包 JSON 仍为 `NOT_RUN`，不列入 `not_run`）。可用 `boardproof verify-pack <证据包目录>` 逐个比对清单（输出 `HASH_MISMATCH <path>`、`MISSING <path>`、`UNLISTED <path>`、`MANIFEST_ERROR <原因>`，全部一致输出 `OK` 退出码 0，否则退出码 1）。SHA-256 清单只能发现证据包内容被改动，不能防止整体重新生成；没有数字签名。
