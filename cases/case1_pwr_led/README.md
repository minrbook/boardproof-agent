# 案例 1：5V→3.3V 电源指示板（case1_pwr_led）

## 用途

用真实 `lceda-pro` 工程演示 `boardproof verify` 流程，不是成品设计。

## 电路与器件

电路为 5V→3.3V 电源指示板，器件全部来自嘉立创EDA 系统库（按立创商城编号拉取），共 6 个器件（BOM 5 行）：

| 位号 | 型号与规格 | 立创商城编号 | 数量 |
| --- | --- | --- | --- |
| `J1` | PZ254V-11-02P（2P 2.54mm 排针） | `C492401` | 1 |
| `C1`、`C2` | 10uF 0805 | `C15850` | 2 |
| `U1` | AMS1117-3.3 SOT-223 | `C2891839` | 1 |
| `D1` | KT-0603R 红色 LED 0603 | `C2286` | 1 |
| `R1` | 1kΩ 0603 | `C21190` | 1 |

- 网络：`5V`、`3V3`、`GND`、`LED_A`。
- PCB 板框：1400×900 mil。

## 目录内容

- `rebuild.sh`：调用 `lceda-pro` 依次执行原理图与 PCB 建模脚本，并将生成的工程复制到 `out/`。
- `acceptance_spec.yaml`：L2 ngspice 仿真断言、L3 降额、L4 电气间隙/爬电、L5 走线 I²R 估算与 L6 变异自证配置文件（已入库），定义工况、断言区间、元件模型参数与超时时间（`ngspice_timeout_s` 取 `60` s），L3 各器件降额类别与手册额定值回落表（`l3.parts.<位号>.ratings`，附文档引用、URL 与位置，手册 PDF 不入库），L4 电压组与隔离对配置（`l4.groups` 与 `l4.pairs`；本案只声明一个电压组 `lv`，`pairs` 为空），L5 走线 I²R 估算配置（`l5.copper_thickness_mm` 两层均设为 `0.035 mm` 案例设定值，`l5.nets` 给出 4 个网络的电流与标称电压），以及 L6 变异自证配置（`l6.min_kill_rate` 设为 `1.0` 及 5 条变异定义）。
- `scripts/01_create_schematic.js`：在编辑器默认工程目录下新建 `.eprj3` 工程 `case1_pwr_led`，放置 6 个器件、连线与网络标识，运行原理图 DRC，导出网表与 BOM。
- `scripts/02_pcb.js`：在该工程中从原理图导入 PCB、按坐标摆放器件、画 1400×900 mil 板框、启动自动布线作业、运行 PCB DRC 并保存。
- `out/`：运行期目录，存放重建工程、步骤 JSON/日志与 `verify` 证据包，不入库。

## 重建

依赖：`lceda-pro`、`python3`。

在仓库根目录执行：

```bash
cases/case1_pwr_led/rebuild.sh
```

可选传入输出目录参数：`cases/case1_pwr_led/rebuild.sh [OUT_DIR]`（默认为 `cases/case1_pwr_led/out`）。

可用环境变量：

- `LCEDA_BIN`：`lceda-pro` 可执行文件名或路径，默认 `lceda-pro`。
- `LCEDA_PROJECTS_DIR`：编辑器默认工程目录，默认 `$HOME/LCEDA-Pro/projects`。

注意事项：

- 脚本重建前会删除 `$LCEDA_PROJECTS_DIR/case1_pwr_led`（`createProject` 在同名目录已存在时会生成带后缀的副本，必须先删除再新建）。
- 脚本只关闭自己打开的 `lceda-pro` 会话，且仅在服务由本脚本拉起时才在退出时调用 `lceda-pro stop`（启动前已在运行的服务会保留不停止）。

## 验证

依赖：`lceda-pro`、`ngspice`（Python 依赖含 `pyyaml>=6`，L4 新增 `shapely>=2`、`networkx>=3`，均为 BSD-3）。

工程重建完成后（`rebuild.sh` 结束时提示的下一步命令为 `boardproof verify "<OUT_DIR>/case1_pwr_led" --out "<OUT_DIR>/evidence" --spec "<脚本目录>/acceptance_spec.yaml"`），运行：

```bash
boardproof verify cases/case1_pwr_led/out/case1_pwr_led --out cases/case1_pwr_led/out/evidence --spec cases/case1_pwr_led/acceptance_spec.yaml
```

校验证据包清单可运行：

```bash
boardproof verify-pack cases/case1_pwr_led/out/evidence/case1_pwr_led_<时间戳>
```

说明：

- `--spec` 指定 L2 断言、L3 降额、L4 电气间隙/爬电、L5 走线 I²R 估算与 L6 变异自证配置文件 `acceptance_spec.yaml`；未传时默认取工程目录下同名文件，两者都没有则 L2 判层错误（阻断，失败闭合，L3、L4、L5、L6 亦判层错误）。`verify` 不提供关闭检查的 CLI 开关（测试内部钩子除外），且仅在 `lceda-pro` 服务由自己拉起时才执行 `lceda-pro stop`（与 `rebuild.sh` 规则一致）。
- L2 仿真流程与模型：从 `lceda-pro` 导出的 `.enet`（JLCEDA 网表 JSON）自行转成 SPICE 网表；`R1`、`C1`、`C2` 用 ngspice 内置理想元件；`D1`（LED）用通用二极管模型（由 spec 给出 Vf 设定值与对应电流、N=2，按此反算 IS，不引用厂商数据，证据中标注 `generic`）；`U1` 用自写理想行为级 LDO 子电路，输出 = min(Vset, Vin − Vdropout)，不含限流、静态电流与动态响应，证据中标注 `ideal`；`J1` 由理想直流电压源代替。代码不内置任何阈值、容差、压差、工况默认值，全部来自 spec。
- `U1` 压差来源：`1.30 V` 取自本板实际器件 `C2891839`（永裕泰 YONGYUTAI AMS1117-3.3）立创托管手册第 3 页电气特性表「壓差 Vdrop」`IOUT=1A` 最大值（<https://datasheet.lcsc.com/datasheet/pdf/ddbbc37dcbbbc36d3e2c52e5e7c691bd.pdf?productCode=C2891839>）。AMS 原厂手册同为 `1.3 V` 但工况是 `0.8 A`，仅作对照。手册 PDF 不入库。
- 工况与断言：`acceptance_spec.yaml` 中 `Vin` 为 `4.75` / `5.0` / `5.25 V`，每点跑 `.op` 和 `1 ms` `.tran`（步长 `1 µs`，瞬态从 `.op` 工作点起跑，不含上电过程）；断言 `3V3` 网络在 `±5%` 内，并新增元件电流断言 `I_D1`（`{id, element, nominal_a, tolerance_pct, source}`，目前只支持 `diode_vf` 元件的二极管正向电流，取 ngspice `@d1[id]` 器件电流；本案设定 `D1` 电流 `1.3 mA ±20%`，标为「案例设定值」）；各断言的 `.op` 值、瞬态最小值、最大值均须在区间内，超出判 `FAIL`（阻断）。缺 spec 或 spec 缺字段、元件缺模型映射、网表导出失败、ngspice 不可用/超时（`ngspice_timeout_s` 取 `60` s）/非零退出、日志命中不收敛或奇异矩阵等特征、`.meas` 或 print 结果缺失均判层错误（阻断）。
- L3 降额依据与 profile：依据 NASA/TP—2003–212242（EEE-INST-002，2008-04 Incorporated Addendum 1，<https://nepp.nasa.gov/docuploads/FFB52B88-36AE-4378-A05B2C084B5EE2CC/EEE-INST-002_add1.pdf>），工作应力取 L2 各工况点 `.op` 结果的最差值（L2 层错误时 L3 判层错误）。降额系数写在包内 `src/boardproof/profiles/desktop.yaml`（默认，环境温度 `40°C`）与 `strict.yaml`，每个系数带文献编号、表号与 PDF 页码，`desktop` 偏离原文处逐条标注 `desktop_choice` 及理由；`strict` 目前仅有配置文件与测试覆盖，未提供 `--profile` 参数（`verify` 固定使用 `desktop`）。`desktop` 下超过厂家绝对额定（应力比 > 1.0）为阻断，超过降额限但未超过额定为灰区（进入 `conditionals`，结论最高 `CONDITIONAL`）；`strict` 按原文，超过降额限即阻断，启用陶瓷电容 `<10V` 至少额定 `100V` 硬条件，连接器电压取 25%×耐压与 75%×额定工作电压较小者，连接器触点电流需按线规（本工程未给出，记未检）。
- L3 额定值来源与本案规则：额定值先读 `.enet` 中立创库元件 `props`（如 `Power(Watts)`、`Voltage Rating`、`Current Rating`、`Operating Temperature`），读不到才用 `acceptance_spec.yaml` 的 `l3.parts.<位号>.ratings` 回落表（每项带值、文档、URL、位置，手册 PDF 不入库）；两边都没有或位号在 spec 中缺少降额类别均判层错误（阻断）；两边数值不同时采用立创库属性并在证据 `rating_notes` 记录。默认 `desktop` profile 下：`R1` 按电阻 RM 行（功率 0.60、电压 0.80 且不超过 `√(P降额×R)`、`T1=70°C` 起线性降额到 `118°C` 为 0）；`C1`、`C2` 按陶瓷电容电压 0.60（不采用 `<10V` 至少额定 `100V` 硬条件）；`D1` 按通用二极管行（`If` 0.50、`PIV` 0.70、`Pd` 0.50，并检查环境温度不超过器件工作温度上限；`KT-0603R` 手册未给出 `Tjmax` 与热阻，不编造数值，结温项记为「未检」进入 `conditionals`，不视为通过）；`U1` 按线性稳压器 M4（PEM）（输入电压 0.80，降额分母取推荐工作条件 `12V`、应力比 1.0 分母取极限 `18V`；输出电流 0.70；结温取 `0.70×额定` 与 `85°C` 较低者，按 `Tj=Ta+Pd×θJA` 估算，`θJA` 取永裕泰手册 `120°C/W`，`Pd` 按手册最大静态电流补入 `Iq_max×Vin`；`VIN−VOUT` 按手册对该器件版本规定的最大输入输出差 `6.7V` 的 0.9，降额限 `0.9×6.7=6.03V`，出处为永裕泰手册第 3 页 AMS1117-3.3 行条件 `4.75V≤VIN≤10V`，`10V−3.3V`）；`J1` 连接器电流按厂家额定 `3A`、电压按 `25%×耐压 500V=125V`、温度按额定减 `25°C`。
- L4 电气间隙/爬电规则与本案配置：L4 从 `lceda-pro` 采集 PCB 几何（焊盘、走线、过孔、板框；`arc`/`fill`/覆铜等铜层图元暂不支持，出现即判层错误），换算为 mm，用 `shapely` 计算同层异网最小电气间隙，用 `networkx` 可见性图计算沿板面绕挖槽的最短爬电路径（宽度小于 spec `min_slot_width_mm` 的槽忽略）。阈值只来自 `acceptance_spec.yaml` 的 `l4` 段（`groups` 声明电压组 → 网络，`pairs` 声明需隔离的组对及 `min_clearance_mm`、`min_creepage_mm`、`source`），代码与仓库不内置任何安规标准数值。任一隔离对实测间隙或爬电低于 spec 阈值判 `FAIL`（阻断）；显式声明的空 `pairs` 判 `PASS`；缺 `l4` 段、引用未定义的组、网络未归入任何组、读不到 PCB 几何、存在暂不支持的铜层图元均判层错误（阻断）。本案 `l4` 段只声明一个电压组 `lv`（`5V`、`3V3`、`GND`、`LED_A`），`pairs` 为空；L4 判 `PASS`，注明「仅一个电压组，无需隔离对」；同组网间最小间距由 L1 官方 PCB DRC 覆盖。案例 1 只能说明 L4 不误报（L4 的 `PASS` / `FAIL` 两条路径及挖槽/过窄槽处理由合成几何测试用例覆盖，门限写在用例自己的 spec 中并标注「测试用示例值」）。
- L5 走线 I²R 直流估算规则与本案配置：对 spec `l5.nets` 列出的每个网络、每个有走线的铜层分别估算：等效长度 = 同网络同层线段长度累加（忽略覆铜，偏保守上限），线宽取最小线宽，铜厚取 spec `l5.copper_thickness_mm`（不解析工程文件）；铜电阻率常数取 `ρ20 = 1.7241e-8 Ω·m`、`α = 0.00393/°C`（NBS Handbook 100《Copper Wire Tables》，<https://nvlpubs.nist.gov/nistpubs/Legacy/hb/nbshandbook100.pdf>），温度取 profile 环境温度（`desktop` 为 `40°C`）；输出电阻 `R`、压降 `ΔV` 与 `ΔV%`、`I²R` 及电流密度 `J`。预警门限写在 `desktop` profile `l5` 段并标为用户设定：压降 ≤ 网络标称电压（spec `nominal_v`）的 `1%`，电流密度 ≤ `20 A/mm²`；超过门限判 L5 `WARN`，记入灰区项（结论最高 `CONDITIONAL`）；L5 永远不判 `BLOCKED` 的规则阻断；缺 `l5` 段、缺参数、网络名写错、走线层缺铜厚，或网络含暂不支持的铜层图元（`arc`/`polyline`/覆铜等）均判层错误（失败闭合，结论 `BLOCKED`）。报告声明：「仅为简单直流物理估算，未考虑铺铜散热、过孔热阻与环境对流，不可等同于 PCB 热仿真」。本案 `l5` 段配置两层铜厚均为 `0.035 mm`（案例设定值，1oz）；电流 `5V` 与 `GND` 为 `11.56 mA`（LED 支路 `1.56 mA` + `U1` 静态电流手册最大值 `10 mA`，与 L3 口径一致），`3V3` 与 `LED_A` 为 `1.56 mA`（`I_D1` 断言上限）；标称电压 `5V` `5.0 V`、`GND` `5.0 V`（以供电电压为基准）、`3V3` `3.3 V`、`LED_A` `2.0 V`（L2 工作点）。
- L6 变异自证规则与本案配置：spec 必须提供 `l6.min_kill_rate`（缺失判层错误）。变异在内存中对采集数据（`.enet`、BOM、PCB 几何）施加，支持 `net_open`、`net_move`、`attr_set`、`bom_clear_lcsc` 四类，按与 `verify` 相同方式重跑 L1–L4 判定；L1 只重判采集结果，不重跑官方 ERC/DRC；「改真实工程并用 `lceda-pro` 重跑」暂缓。运行前后各算一次工程哈希，不一致判层错误 `SANDBOX_INTEGRITY_VIOLATION`。带 `not_applicable` 的条目不施加、不计入分母；无法施加的条目不计入分母并给出灰区项。击杀指预期层出现基线没有的新阻断发现（`FAIL` 或 `ERROR`），记录被哪一层、哪条规则抓到（`kind` 为 `rule` 或 `layer_error`），只因层报错被抓到的单独标记 `caught_by_layer_error_only`。击杀率低于门限或无有效变异判 L6 `FAIL`（仲裁 `UNVERIFIED_CHECKER`），层错误仲裁为 `BLOCKED`。本案 `l6.min_kill_rate` 设为 `1.0`（用户设定），共配置 5 条变异（4 条有效变异，1 条因无隔离对标注 `not_applicable`）。
- L8 追溯证书与证据包校验：每次 `verify` 在证据包目录写出 `trust_evidence_pack.json`、`TRUST_CERTIFICATE.md`、`TRUST_CERTIFICATE.html`（单文件自包含，无脚本与外链）、`artifacts/`（`acceptance_spec.yaml`、`desktop` profile、`.enet` 网表、L2 生成的 SPICE 网表，缺哪个不写哪个）和 `artifact_manifest.json`（每个文件的路径、字节数、SHA-256）。先写临时目录再整体改名，任一步失败不留半成品：CLI 输出 `EVIDENCE_BUILD_ERROR`，退出码 2，不会输出放行结论。证书含总结论、工程前后哈希、各层状态、阻断/灰区/未执行、L6 击杀率、追溯矩阵与免责声明。可用 `boardproof verify-pack <证据包目录>` 逐个比对清单，输出 `HASH_MISMATCH <path>`、`MISSING <path>`、`UNLISTED <path>`、`MANIFEST_ERROR <原因>`，全部一致输出 `OK` 退出码 0，否则退出码 1。

## 当前实测结论

实测时间与环境：2026-12-06（UTC+8），本机重建后 `verify`，`lceda-pro` 4.1.124、`ngspice-44.2`（L3、L5 为默认 `desktop` profile）。

- 建模与编辑器检查结果：原理图 DRC 0 条；PCB 自动布线作业 `completed`，25 段顶层走线；PCB DRC `passed`（0 违规）；BOM 5 行。
- `boardproof verify` 总结论为 `CONDITIONAL`，L1 为 `PASS`，L2 为 `PASS`，L3 为 `WARN`（`D1` 结温未检），L4 为 `PASS`，L5 为 `PASS`，L6 为 `PASS`，L8 为 `PASS`（L7 默认非必需、尚未实现，`not_run` 为空）。
- L2 实测结果：三个工况点（`Vin` = `4.75` / `5.0` / `5.25 V`）`3V3` 的 `.op` 值与瞬态最小/最大值都是 `3.3 V`；`I_D1`（D1 正向电流）断言 `PASS`，三工况 `.op` 为 `1.300156` / `1.300164` / `1.300172 mA`（位于 `1.3 mA ±20%` 区间内）；`U1` 功耗分别为 `1.88` / `2.21` / `2.53 mW`。
- L3 实测结果（`desktop` profile）：18 个判定行全部在降额限内（无灰区行、无阻断）；唯一灰区项为 `D1` 结温未检。主要应力比（工作应力 / 额定）：`C1` 电压 `5.25 V / 25 V = 0.21`；`C2` 电压 `3.3 V / 25 V = 0.132`；`R1` 功率 `1.69 mW / 100 mW = 0.0169`；`D1` 正向电流 `1.30 mA / 20 mA = 0.065`（立创库属性 `20 mA`，与手册绝对额定 `25 mA` 不一致，按规则用立创库属性，证据已记录）；`U1` 输入 `5.25 V / 18 V = 0.29`（降额限 `9.6 V`）、`VIN−VOUT` `1.95 V / 6.7 V = 0.291`（降额限 `0.9×6.7=6.03 V`）、估算结温 `46.6°C`（降额限 `85°C`）；`J1` 电压 `5.25 V / 250 V = 0.021`（降额限 `125 V`）、电流 `1.3 mA / 3 A`。同一案例在 `strict` profile 下 L3 为 `FAIL`：`C1`、`C2` 工作电压低于 `10 V` 而额定 `25 V` 未达 `100 V` 硬条件。
- L4 实测结果：判 `PASS`，注明「仅一个电压组，无需隔离对」（仅声明一个电压组 `lv`，`pairs` 为空；同组网间最小间距由 L1 官方 PCB DRC 覆盖）。记录的异网最小间距（无挖槽，爬电等于间隙）：顶层 `5V`–`GND` `0.190 mm`、`3V3`–`GND` `0.190 mm`、`GND`–`LED_A` `0.192 mm`、`3V3`–`LED_A` `0.348 mm`、`3V3`–`5V` `0.553 mm`、`5V`–`LED_A` `7.216 mm`；底层 `5V`–`GND` `0.541 mm`。
- L5 实测结果（顶层，线宽均 `0.254 mm`，`40°C`）：四个网络压降（`0.0010%`–`0.0184%`）与电流密度（`0.175`–`1.30 A/mm²`）均低于预警门限，判 `PASS`（明细见下表）。
- L6 实测结果：`min_kill_rate` 为 `1.0`（用户设定），有效变异 4 个、击杀 4 个、击杀率 `1.0`，判 `PASS`；运行前后工程哈希一致；四个被抓到的变异均为规则命中，没有仅靠层报错（如矩阵奇异）抓到的。测试中用内部钩子屏蔽 L3 时，`M2_CAP_UNDERRATED` 存活、击杀率 `0.75`，仲裁为 `UNVERIFIED_CHECKER`（见 `tests/test_l6.py`）。
- L8 实测结果：判 `PASS`；追溯矩阵共 35 行（L1 1、L2 2、L3 19、L4 1、L5 4、L6 6、L7 1、L8 1）。`verify-pack` 对原证据包输出 `OK`（退出码 0）；改动一个 `artifacts` 文件 1 字节并新增一个文件后，输出 `HASH_MISMATCH artifacts/l2_netlist.cir` 与 `UNLISTED extra.txt`，退出码 1。
- `CONDITIONAL` 唯一原因是 L3 有一项未检（`D1` 结温，唯一灰区项）；规则 A 下已无「必需但未执行」的层（`not_run` 为空，L7 默认非必需）；L1 `PASS` 只代表官方 ERC/DRC 与 BOM 最小门禁通过；L2 `PASS` 只代表在理想 LDO 与通用 LED 模型下 `3V3` 落在 `±5%` 内且 `I_D1` 落在 `1.3 mA ±20%` 内，不代表实物性能；L3 结论只针对理想仿真工作点与 `desktop` profile，不代表实物寿命或可靠性；L4 `PASS` 因本案仅声明一个电压组且 `pairs` 为空，只能说明 L4 不误报；L5 `PASS` 仅为简单直流物理估算，未考虑铺铜散热、过孔热阻与环境对流，不可等同于 PCB 热仿真；L6 `PASS` 基于内存中对采集数据施加变异并重跑 L1–L4 判定（L1 不重跑官方 ERC/DRC）；L8 `PASS` 的 SHA-256 清单只能发现证据包内容被改动，不能防止整体重新生成，且没有数字签名。

L5 走线 I²R 估算实测明细（顶层，线宽均 `0.254 mm`，`40°C`）：

| 网络 | 长度上限 | R | 压降 | 电流密度 |
| --- | --- | --- | --- | --- |
| `5V` | 20.42 mm | 0.0427 Ω | 0.494 mV（0.0099%） | 1.30 A/mm² |
| `GND` | 38.02 mm | 0.0795 Ω | 0.919 mV（0.0184%） | 1.30 A/mm² |
| `3V3` | 16.16 mm | 0.0338 Ω | 0.053 mV（0.0016%） | 0.175 A/mm² |
| `LED_A` | 6.12 mm | 0.0128 Ω | 0.020 mV（0.0010%） | 0.175 A/mm² |

L6 变异实测明细：

| 变异 | 内容 | 被抓到 |
| --- | --- | --- |
| `M1_NET_OPEN` | 断开 D1 阳极 | L2 规则：`I_D1` 断言（电流≈0，三工况全部越界） |
| `M2_CAP_UNDERRATED` | C1 额定电压 25V→4V | L3 规则：C1 电压应力 5.25V 超额定 4V（应力比 1.312） |
| `M3_CLEARANCE_SHRINK` | 缩小隔离组间距 | 本案例不适用：只有一个电压组，无隔离对；L4 判定能力由 `tests/test_l4.py` 合成几何用例证明 |
| `M4_BOM_NO_LCSC` | 去掉 R1 立创编号 | L1 规则：BOM 行 R1 缺少立创编号 |
| `M5_CROSS_DOMAIN` | R1 由 3V3 错接 5V | L2 规则：`I_D1` 断言（2.71/2.96/3.20 mA 超上限 1.56mA） |

CLI 输出示例：

```text
CONDITIONAL
灰区项：
- [L3] D1 结温未检：器件手册未给出 Tjmax/热阻（缺 tj_max_c、theta_ja_c_per_w），不编造数值，也不视为通过
证据包：<OUT>/evidence/case1_pwr_led_<时间戳>/trust_evidence_pack.json
```

对应证据包（`schema_version` 9）中的对应字段（另含 `human_eco` 字段存放人工 ECO 事项，新增 `tool`、`traceability_matrix`（由各层结果自动生成：需求、验证方法、状态、证据引用、剩余风险）、`disclaimers` 与 `layers.L8`；L2 详细字段位于 `layers.L2`，含 `status`、spec 路径与 SHA-256、ngspice 版本、生成的 SPICE 网表、每个元件的模型记录、网络映射，以及每个工况点的节点电压、元件工作点（电压、电流、功耗）、电源电流、瞬态最小/最大值与断言结果，这些工作点供 L3 降额使用；L3 详细字段位于 `layers.L3`，含 `status`、`profile`（名称、SHA-256、分界、文献）、环境温度、spec 路径与 SHA-256、逐项判定行 `rows`（位号、应力项、工作应力、最差工况 `Vin`、额定、降额限、系数、额定应力比、降额应力比、状态、profile 出处）、`unchecked`、`ratings`（每个额定值的来源）、`rating_notes`、`skipped_rules`；L4 详细字段位于 `layers.L4`，含 `groups`、`pairs` 结果、全部异网间距行 `net_pairs`（层、网络、间隙、爬电、最近点坐标）、几何摘要与免责说明；L5 详细字段位于 `layers.L5`，含 `status`、`reasons`、`conditionals`、`constants`、`thresholds`、`copper_thickness_mm`、`note` 与 `rows[]`（`net`、`layer`、`current_a`、`basis`、`nominal_v`、`segment_count`、`length_mm`、`min_width_mm`、`thickness_mm`、`area_mm2`、`rho_ohm_m`、`r_ohm`、`drop_v`、`drop_pct`、`power_w`、`j_a_per_mm2`、`status`）；L6 详细字段位于 `layers.L6`，含 `status`、`reasons`、`conditionals`、`min_kill_rate`、`kill_rate`、`note`、`integrity`（`before`/`after`）、`baseline`、`mutants`（`id`、`category`、`summary`、`expected_layer`、`target`、`status`、`caught_by`、`caught_by_layer_error_only`、`layers`）与 `counts`）：

```json
{
  "blocking_reasons": [],
  "human_eco": [],
  "conditionals": [
    "[L3] D1 结温未检：器件手册未给出 Tjmax/热阻（缺 tj_max_c、theta_ja_c_per_w），不编造数值，也不视为通过"
  ],
  "not_run": []
}
```

## 工程哈希说明

- `boardproof verify` 证据包中的 `project.sha256_before` 与 `project.sha256_after` 对 `.eprj3` 工程计算的是**整个工程文件夹**的指纹：遍历文件夹内全部文件，按相对路径排序，逐行拼接 `<相对路径>\0<该文件 sha256>\n` 后再取 sha256；仅对 `.eprj2` 单文件才是文件本身的 sha256。
- 实测同一工程的文件夹指纹为 `5cb658f8…`（证据包中的值），而单独对 `case1_pwr_led.eprj3` 这个 JSON 文件取 sha256 得到 `dde4d5e0…`，两者不同是因为计算输入不同，不是哈希异常。
- 每次重建都会产生新的 UUID 与时间戳，因此本机重建后的工程哈希与上述实测值不同，属预期现象。

## 为什么不提交工程文件

本仓库不提交 `.eprj3` 工程文件夹本身（其中包含嘉立创EDA 系统库的符号与封装数据）。原因如下：

- 嘉立创EDA 用户协议（<https://lceda.cn/page/legal> ，2026-08-18 版）第 10.1、10.8 条称平台资料与内容汇编归平台或其内容提供者所有，未见允许以开源许可再分发系统库符号/封装的条款；
- EasyEDA Terms（<https://easyeda.com/page/legal> ，2026-09-21 版）第 VII 条禁止复制、分发平台内容；
- 旧版条款（<https://lceda.cn/page/legal-2022.04.12>）第六条（3）称未经书面许可不得对官方库文件二次改造、销售或纳入对外销售的数据包。

上述条款对“随开源工程分发系统库数据”未作明确许可，因此仓库只提供重建脚本（通过立创商城编号在本机从系统库拉取器件），由使用者在本机生成工程。是否提交工程文件待项目负责人决定。

## 脚本来源说明

`scripts/01_create_schematic.js` 与 `scripts/02_pcb.js` 均由 Gemini 编写；执行者仅修改过 `scripts/01_create_schematic.js` 的版图常量（器件坐标、`BASE_Y`、`SPACING`、`STUB_LEN`），使器件落入 A4 图框（A4 图页实测范围 `x` 0..1170、`y` 0..825，单位 10mil，`y` 向上）。

## 已知局限

- 版图仅是最简摆放与自动布线，未出 Gerber；L2 仅使用理想 LDO 与通用 LED 模型做集总仿真（瞬态从 `.op` 工作点起跑，不含上电过程，LDO 不含限流、静态电流与动态响应），元件电流断言目前只支持 `diode_vf` 元件，不代表实物性能。
- L3 的结温为按典型热阻的估算；D1 结温未检；连接器电流取仿真电源电流。
- L4 只做 2D 同层表层量测，不做 3D 空气包络求解；RECT 焊盘圆角按直角、通孔焊盘与过孔按实心计（偏保守）；暂不支持内层与 `arc`/`fill`/覆铜。本案仅声明一个电压组且 `pairs` 为空，只能说明 L4 不误报。
- L5 仅为简单直流物理估算，未考虑铺铜散热、过孔热阻与环境对流，不可等同于 PCB 热仿真；等效长度按同网络同层线段长度累加（忽略覆铜，偏保守上限），线宽取最小线宽，铜厚取 spec `l5.copper_thickness_mm`（本案为 `0.035 mm` 案例设定值，不解析工程文件），暂不支持 `arc`/`polyline`/覆铜等铜层图元；预警门限写在 `desktop` profile `l5` 段并标为用户设定，超限仅报 `WARN` 进入灰区项，不判规则阻断。
- L6 变异在内存中对采集数据（`.enet`、BOM、PCB 几何）施加，L1 只重判采集结果、不重跑官方 ERC/DRC；「改真实工程并用 `lceda-pro` 重跑」暂缓；本案 `M3_CLEARANCE_SHRINK` 因只有一个电压组而不适用，L4 判定能力由 `tests/test_l4.py` 合成几何用例证明。
- L8 证据包的 SHA-256 清单只能发现证据包内容被改动，不能防止整体重新生成；没有数字签名。
- 每次重建会产生新的 UUID 与时间戳，重建结果不逐字节一致。
- Advanced Monolithic Systems 原厂 AMS1117 手册（<https://datasheet.octopart.com/AMS1117-3.3-Advanced-Monolithic-Systems-datasheet-31830847.pdf>）第 3 页 Note 5 写明：1.5V ≤ (VIN − VOUT) ≤ 12V 时输出电流大于 10mA 才保证稳压（最小负载电流 10mA）。案例 1 负载约 1.3mA，低于该值。本板实际器件 YONGYUTAI C2891839 手册未给出最小负载要求；L2 的理想 LDO 模型不能反映这一效应；BoardProof 目前不对此设门限。
