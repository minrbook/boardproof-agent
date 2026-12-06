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

工程重建完成后，运行：

```bash
boardproof verify cases/case1_pwr_led/out/case1_pwr_led --out cases/case1_pwr_led/out/evidence
```

## 当前实测结论

实测时间与环境：2026-12-06（UTC+8），`lceda-pro` 4.1.124。

- 建模与编辑器检查结果：原理图 DRC 0 条；PCB 自动布线作业 `completed`，25 段顶层走线；PCB DRC `passed`（0 违规）；BOM 5 行。
- `boardproof verify` 总结论为 `CONDITIONAL`，L1 为 `PASS`。
- `CONDITIONAL` 是因为必需层 L2–L6、L8 尚未实现、未执行（规则 A），并非由工程中检出的问题导致；L1 `PASS` 只代表官方 ERC/DRC 与 BOM 最小门禁通过。

CLI 输出示例：

```text
CONDITIONAL
未执行（必需）：
- L2 ngspice 仿真
- L3 降额
- L4 爬电/电气间隙
- L5 I²R 估算
- L6 变异击杀率
- L8 追溯证书
证据包：<路径>
```

对应证据包（`schema_version` 3）中的对应字段（另含 `human_eco` 字段存放人工 ECO 事项）：

```json
{
  "blocking_reasons": [],
  "human_eco": [],
  "conditionals": [],
  "not_run": [
    "L2 ngspice 仿真",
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

- 版图仅是最简摆放与自动布线，未做电气仿真，未出 Gerber。
- 每次重建会产生新的 UUID 与时间戳，重建结果不逐字节一致。
