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
- `acceptance_spec.yaml`：L2 ngspice 仿真断言与参数文件（已入库），定义工况、断言区间、元件模型参数与超时时间（`ngspice_timeout_s` 取 `60` s）。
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

依赖：`lceda-pro`、`ngspice`（Python 依赖含 `pyyaml>=6`）。

工程重建完成后（`rebuild.sh` 结束时提示的下一步命令为 `boardproof verify "<OUT_DIR>/case1_pwr_led" --out "<OUT_DIR>/evidence" --spec "<脚本目录>/acceptance_spec.yaml"`），运行：

```bash
boardproof verify cases/case1_pwr_led/out/case1_pwr_led --out cases/case1_pwr_led/out/evidence --spec cases/case1_pwr_led/acceptance_spec.yaml
```

说明：

- `--spec` 指定 L2 断言文件 `acceptance_spec.yaml`；未传时默认取工程目录下同名文件，两者都没有则 L2 判层错误（阻断，失败闭合）。`verify` 仅在 `lceda-pro` 服务由自己拉起时才执行 `lceda-pro stop`（与 `rebuild.sh` 规则一致）。
- L2 仿真流程与模型：从 `lceda-pro` 导出的 `.enet`（JLCEDA 网表 JSON）自行转成 SPICE 网表；`R1`、`C1`、`C2` 用 ngspice 内置理想元件；`D1`（LED）用通用二极管模型（由 spec 给出 Vf 设定值与对应电流、N=2，按此反算 IS，不引用厂商数据，证据中标注 `generic`）；`U1` 用自写理想行为级 LDO 子电路，输出 = min(Vset, Vin − Vdropout)，不含限流、静态电流与动态响应，证据中标注 `ideal`；`J1` 由理想直流电压源代替。代码不内置任何阈值、容差、压差、工况默认值，全部来自 spec。
- `U1` 压差来源：`1.30 V` 取自本板实际器件 `C2891839`（永裕泰 YONGYUTAI AMS1117-3.3）立创托管手册第 3 页电气特性表「壓差 Vdrop」`IOUT=1A` 最大值（<https://datasheet.lcsc.com/datasheet/pdf/ddbbc37dcbbbc36d3e2c52e5e7c691bd.pdf?productCode=C2891839>）。AMS 原厂手册同为 `1.3 V` 但工况是 `0.8 A`，仅作对照。手册 PDF 不入库。
- 工况与断言：`acceptance_spec.yaml` 中 `Vin` 为 `4.75` / `5.0` / `5.25 V`，每点跑 `.op` 和 `1 ms` `.tran`（步长 `1 µs`，瞬态从 `.op` 工作点起跑，不含上电过程）；断言 `3V3` 网络在 `±5%` 内（`.op` 值、瞬态最小值、最大值均须在区间内），超出判 `FAIL`（阻断）。缺 spec 或 spec 缺字段、元件缺模型映射、网表导出失败、ngspice 不可用/超时（`ngspice_timeout_s` 取 `60` s）/非零退出、日志命中不收敛或奇异矩阵等特征、`.meas` 或 print 结果缺失均判层错误（阻断）。

## 当前实测结论

实测时间与环境：2026-12-06（UTC+8），本机重建后 `verify`，`lceda-pro` 4.1.124、`ngspice-44.2`。

- 建模与编辑器检查结果：原理图 DRC 0 条；PCB 自动布线作业 `completed`，25 段顶层走线；PCB DRC `passed`（0 违规）；BOM 5 行。
- `boardproof verify` 总结论为 `CONDITIONAL`，L1 为 `PASS`，L2 为 `PASS`。
- L2 实测结果：三个工况点（`Vin` = `4.75` / `5.0` / `5.25 V`）`3V3` 的 `.op` 值与瞬态最小/最大值都是 `3.3 V`；LED 电流约 `1.300 mA`（`4.75 V`: `1.300156 mA`，`5.0 V`: `1.300164 mA`，`5.25 V`: `1.300172 mA`）；`U1` 功耗分别为 `1.88` / `2.21` / `2.53 mW`。
- `CONDITIONAL` 是因为必需层 L3–L6、L8 尚未实现、未执行（规则 A），并非由工程中检出的问题导致；L1 `PASS` 只代表官方 ERC/DRC 与 BOM 最小门禁通过；L2 `PASS` 只代表在理想 LDO 与通用 LED 模型下 `3V3` 落在 `±5%` 内，不代表实物性能。

CLI 输出示例：

```text
CONDITIONAL
未执行（必需）：
- L3 降额
- L4 爬电/电气间隙
- L5 I²R 估算
- L6 变异击杀率
- L8 追溯证书
证据包：<OUT>/evidence/case1_pwr_led_<时间戳>/trust_evidence_pack.json
```

对应证据包（`schema_version` 4）中的对应字段（另含 `human_eco` 字段存放人工 ECO 事项；L2 详细字段位于 `layers.L2`，含 `status`、spec 路径与 SHA-256、ngspice 版本、生成的 SPICE 网表、每个元件的模型记录、网络映射，以及每个工况点的节点电压、元件工作点（电压、电流、功耗）、电源电流、瞬态最小/最大值与断言结果，这些工作点供后续 L3 降额使用）：

```json
{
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

- 版图仅是最简摆放与自动布线，未出 Gerber；L2 仅使用理想 LDO 与通用 LED 模型做集总仿真（瞬态从 `.op` 工作点起跑，不含上电过程，LDO 不含限流、静态电流与动态响应），不代表实物性能。
- 每次重建会产生新的 UUID 与时间戳，重建结果不逐字节一致。
