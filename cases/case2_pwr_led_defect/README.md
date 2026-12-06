# 案例 2：5V→3.3V 电源指示板确定性阻断（case2_pwr_led_defect）

## 用途

本案例基于与案例 1 相同的 5V→3.3V 电源指示板电路，通过主动埋入跨层确定性硬伤以及构造损坏工程，验证 `boardproof verify` 在缺陷场景下的确定性阻断（`BLOCKED`）与异常输入下的失败闭合能力。本案例不是成品设计。

工程文件不入库，由 `rebuild.sh` 在本地已登录可用的 `lceda-pro` 中重建。

## 电路与埋入缺陷

基础电路与案例 1 一致，包含 5V 输入接口 `J1`、3.3V LDO `U1`、电容 `C1`/`C2`、1kΩ 电阻 `R1` 与指示灯 `D1`（LED）。

### 变体 1：主缺陷版（`case2_pwr_led_defect`）

在基础电路上埋入 4 处跨层确定性硬伤：

| 缺陷编号 | 目标检查层 | 埋入改动 | 预期触发 |
| --- | --- | --- | --- |
| 缺陷 1a | L1（PCB DRC） | 自动布线后删除 `J1.1` 焊盘处的 `5V` 走线段 | PCB DRC 报「未连接」×2 |
| 缺陷 1b | L1（BOM 门禁） | 将 `R1` 的 `Supplier Part`（立创编号）置空（生成脚本读回校验为空，否则报错退出） | BOM 门禁阻断 |
| 缺陷 2 | L3（降额） | 将 `C1` 改为立创 `C97885`（Murata `GRM188R60G106ME47D`，10µF 4V） | `5.25V` 输入下电压应力超过额定 `4V`（应力比 `1.312`） |
| 缺陷 3 | L2（仿真） | 将 `U1` 的 `GND` 引脚接到 `LED_A` 网络（地回路错连） | `ngspice` 仿真中 `3V3` 轨越限、`D1` 电流越限 |

### 变体 2：L1 失败闭合版（`case2_l1_error`）

由 `rebuild.sh` 在重建主缺陷工程后复制工程，并将 `.eprj3` 文件截断为一半，使 L1 无法加载工程，验证失败闭合行为。

## 文件说明

本目录脚本均由案例 1 复制修改而来，所有针对案例 2 的改动均使用 `// [案例2 …]` 注释标出：

- `rebuild.sh`：调用本地 `lceda-pro` 依次执行原理图与 PCB 脚本以重建主缺陷工程 `case2_pwr_led_defect`，并复制工程后将 `.eprj3` 截断为一半，额外生成 `case2_l1_error`。
- `acceptance_spec.yaml`：验收规格配置文件，包含 L2 仿真断言、L3 器件额定值（含 `C1` 立创 `C97885` / Murata `GRM188R60G106ME47D` 10µF 4V，手册以 Octopart 公开 PDF 链接引用，PDF 不入库）、电压组配置（仅声明一个电压组）及 L6 变异定义（`M1`–`M5`）。
- `scripts/01_create_schematic.js`：原理图建模脚本，埋入缺陷 1b（`R1` 的 `Supplier Part` 置空并读回校验，非空则报错退出）、缺陷 2（`C1` 改为立创 `C97885`）与缺陷 3（`U1` 的 `GND` 引脚接到 `LED_A` 网络）。
- `scripts/02_pcb.js`：PCB 建模与布线脚本，埋入缺陷 1a（自动布线后删除 `J1.1` 焊盘处的 `5V` 走线段）。

## 复现步骤

前置要求：本地需已安装、已登录且可用的 `lceda-pro`。

### 1. 重建工程

在 `cases/case2_pwr_led_defect` 目录下执行，在指定输出目录生成主缺陷版 `case2_pwr_led_defect` 与 L1 失败闭合版 `case2_l1_error`：

```bash
./rebuild.sh <输出目录>
```

### 2. 运行验证

在仓库根目录分别对两个变体执行 `boardproof verify`：

```bash
boardproof verify <输出目录>/case2_pwr_led_defect --spec cases/case2_pwr_led_defect/acceptance_spec.yaml
boardproof verify <输出目录>/case2_l1_error --spec cases/case2_pwr_led_defect/acceptance_spec.yaml
```

### 3. 校验证据包

对生成的证据包目录运行清单校验：

```bash
boardproof verify-pack <证据包目录>
```

### L6 变异配置（`acceptance_spec.yaml`）

因 `R1` 已作为本案例的缺陷目标（缺陷 1b），`M4` 改用 `C2`；因电路仅包含一个电压组，`M3` 标注不适用：

| 变异 | 预期层 | 变异内容与说明 |
| --- | --- | --- |
| `M1` | L2 | 断开 `D1` 网络 |
| `M2` | L3 | 把 `C2` 额定电压改为 `2V` |
| `M3` | 不适用 | 隔离间距（不适用：只有一个电压组） |
| `M4` | L1 | 清 `C2` 立创编号（因 `R1` 已是缺陷目标，改用 `C2`） |
| `M5` | L2 | `R1` 由 `3V3` 错接到 `5V` |

## 预期与实测结论

实测时间与环境：`2026-12-06`，`lceda-pro 4.1.124`。

### 主缺陷版（`case2_pwr_led_defect`）

- **总结论**：预期 `BLOCKED`，实测 `BLOCKED`（与预期一致）。
- **证据包校验（`verify-pack`）**：`OK`。
- **灰区项**：`D1` 结温未检（手册缺 `Tjmax`/热阻）。

各层实测结果：

| 检查层 | 实测状态 | 实测明细 |
| --- | --- | --- |
| L1 | `FAIL` | PCB DRC「未连接」×2；BOM 第 5 行 `R1` 缺少立创编号 |
| L2 | `FAIL` | `Vin = 4.75V` 时 `V_3V3 = 3.45V`（在 `[3.135, 3.465]V` 区间内）；`Vin = 5.0V` 时 `V_3V3 = 3.70V`、`I_D1 = 1.69mA`；`Vin = 5.25V` 时 `V_3V3 = 3.95V`、`I_D1 = 1.93mA`，`V_3V3` 超出 `[3.135, 3.465]V`、`I_D1` 超出 `[1.04, 1.56]mA` |
| L3 | `FAIL` | `C1` 在 `5.25V` 输入下电压应力超过额定 `4V`（应力比 `1.312`） |
| L4 | `PASS` | 通过 |
| L5 | `PASS` | 通过 |
| L6 | `PASS` | 变异杀伤率 `1.0`（`4/4`，`M3` 不适用） |
| L7 | 未运行 | 非必需 |
| L8 | `PASS` | 证据包与清单生成通过 |

### L1 失败闭合版（`case2_l1_error`）

- **总结论**：预期 `BLOCKED`（失败闭合），实测 `BLOCKED`（与预期一致），退出码 `1`。
- **证据包校验（`verify-pack`）**：`OK`。

各层实测结果：

| 检查层 | 实测状态 | 实测明细 |
| --- | --- | --- |
| L1 | `ERROR` | 工程树加载超时，未发现原理图或 PCB |
| L2–L6 | `ERROR` | 因缺少前置输入，各层均判 `ERROR`（失败闭合） |
| L8 | `PASS` | 证据包与清单生成通过 |

### 并发变体（`case2_buggy_eco`：主缺陷版 + `--fix-plan`）

```bash
boardproof verify <输出目录>/case2_pwr_led_defect --spec cases/case2_pwr_led_defect/acceptance_spec.yaml --fix-plan
```

`--fix-plan` 只出修复计划，不自动修改工程，由人执行修复。

- **总结论**：预期 `BLOCKED`、`human_eco` 非空且不并入阻断原因；实测 `BLOCKED`（与预期一致），阻断原因与不加 `--fix-plan` 时完全相同，原工程哈希前后一致，`verify-pack` 为 `OK`。
- **白名单内修复计划（1 项）**：`FX02` 为 R1 补填立创编号（`bom_fill_supplier_part`）。
- **越界项（4 项，写入 `human_eco`）**：`FX01` 人工修正 PCB DRC 违规；`FX03` / `FX04` 人工改电路使 `V_3V3`、`I_D1` 回到区间（最差 3.95V、1.93mA，Vin=5.25V）；`FX05` 将 C1 换为额定 ≥ 5.25V 的器件。

## 证据说明

- **证据产出与校验**：主缺陷版与 L1 失败闭合版运行 `boardproof verify` 后，L8 均判 `PASS` 并产出证据包；对两者的证据包分别执行 `boardproof verify-pack <证据包目录>`，实测均返回 `OK`。清单校验用于发现证据包内容被改动，不能防止整体重新生成。
- **灰区与未检说明**：主缺陷版中 `D1` 结温因手册缺 `Tjmax`/热阻记入灰区项，未检出不视为通过；L7 属非必需层，未运行。
- **工程文件与手册不入库**：
  - `.eprj3` 工程文件不入库（原因同案例 1），需通过 `rebuild.sh` 在本地已登录可用的 `lceda-pro` 中重建。
  - 器件手册 PDF 不入库；`C1`（立创 `C97885`，Murata `GRM188R60G106ME47D`，10µF 4V）的额定值记录在 `acceptance_spec.yaml` 中，并附 Octopart 公开 PDF 手册链接。

## 未覆盖范围与说明

- **并发变体不另建工程**：「硬伤与越界 ECO 并发」变体（`case2_buggy_eco`）直接对主缺陷版加 `--fix-plan` 运行，不另外收缩板框（`--fix-plan` 不评估板框余量，PCB 几何类修复一律不在白名单内）。
- **验证边界**：本案例电路仅有一个电压组，L6 的 `M3`（隔离间距）标注不适用，本案例不用于演示隔离间距违规阻断；实测结果仅反映上述预设硬伤与截断工程在给定规格与环境下的阻断行为，不代表对其他电路缺陷的完备覆盖。
