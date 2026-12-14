# 案例 3：5V 继电器隔离板（`case3_relay_isolation`）

这块继电器隔离板为自设计电路（Apache-2.0），用于验证 L4 隔离判定、L5 载流预警和 `--fix-plan`。

## 电路说明

- 低压侧：J1（2P 排针）输入 5V。继电器 K1（HF46F-G/5-HS1）的线圈直接接在 J1 的 5V 与 GND 之间，**由 J1 输入的 5V 供电，由外部开关控制**（外部开关在板外，接通 J1 的 5V 即吸合）；D1（1N4148W）为续流二极管；R1（1kΩ）+ D2（红色 LED）为指示灯。
- 负载侧：K1 常开触点经 J2（KF301-5.0-2P 端子）串入外部 24V DC / 3A 阻性负载回路（网络 `LOAD_A`、`LOAD_B`）。
- 版图（手工确定性走线，不用自动布线）：指示灯 R1、D2 放在负载端子旁，与负载侧铜皮最小间距约 4mm；负载走线有意保留 10 mil（0.254mm）窄线。

| 位号 | 立创编号 | 器件 | 网络 |
| --- | --- | --- | --- |
| J1 | C492401 | PZ254V-11-02P | 1=5V，2=GND |
| K1 | C165255 | HF46F-G/5-HS1 | 1=5V、6=GND（线圈）；3=LOAD_A、2=LOAD_B（触点） |
| D1 | C2892570 | 1N4148W | 1(K)=5V，2(A)=GND |
| R1 | C21190 | 0603WAF1001T5E（1kΩ） | 1=5V，2=LED_A |
| D2 | C2286 | KT-0603R | 1(A)=LED_A，2(K)=GND |
| J2 | C474881 | KF301-5.0-2P | 1=LOAD_A，2=LOAD_B |

## 文件

- `scripts/01_create_schematic.js`：建工程、放置器件、按引脚画短线与网络标识；导出网表后按 `.enet` 的 `pinInfoMap` 解析，与由实际画线任务推导出的期望网表严格比对（推导与比对函数和案例 1、2 共用 `cases/_shared/netlist_check.js`，重建时由 `cases/jsinline.py` 内联），不一致、推导出错或解析失败即报错，重建脚本在自检未通过时直接失败。
- `scripts/02_pcb.js`：放置封装并核对 14 个焊盘中心（≤0.5 mil），画板框与 18 段手工走线，跑 PCB DRC 并保存。
- [重建入口](../rebuild.py) 调用本机 `lceda-pro` 依次执行两个脚本，生成唯一的工程并复制到输出目录。
- `acceptance_spec.yaml`：基础门限版（3A、3B 使用）。
- `acceptance_spec_strict.yaml`：加严门限版（异常 C 使用），与基础版只差 L4 隔离门限。
- 工程文件与器件手册 PDF 不入库。

## 案例设定值（不引用 IEC/GB 标准）

| 项 | 值 |
| --- | --- |
| 负载 | 24V DC，3A 阻性 |
| L4 基础门限（lv–hv） | 电气间隙 2.0mm，爬电 2.5mm |
| L4 加严门限（异常 C） | 电气间隙 6.0mm，爬电 8.0mm |
| L5 | 负载网络按 3A 计；门限沿用 profile（压降 1%、电流密度 20 A/mm²），超限判 WARN |
| 供电工况 | Vin 4.75 / 5.0 / 5.25V |

器件额定值（spec `l3.parts` 回落表）按厂家手册核对并注明出处：HF46F 触点 10A / 30VDC、5V 线圈电阻 125Ω、线圈最高 6.5V；1N4148W VRM 100V、IO 150mA、Pd 500mW、Tj 150℃、RθJA 250℃/W；KF301 额定电流 16A（UL）/17A（IEC）、额定电压 250V（IEC）、耐压 1600V、工作温度上限 120℃。判定时先读立创库属性，读不到才用回落表（例如 J2 电流按立创库属性 17A）。

降额（`desktop` profile）：继电器按 NASA EEE-INST-002 Section R1 Table 4（PDF 第 230 页），Iderated = Irated × T × R × L，T=0.85（环境 40°C 落在 +40~+84°C 档）、R=0.85（动作频率未知，>10 与 <1 次/小时两档均为 0.85）、L=0.8（阻性负载持续接通，归 All other load conditions）；线圈按注 1 不降额。续流二极管按 Section S1 Table 4（PDF 第 270 页）：PIV 0.70、正向电流 0.50、功耗 0.50、结温 0.80；浪涌/续流电流因 L2 不仿真开关瞬态记为未检。

## 复现

在仓库根目录运行。

```bash
python cases/rebuild.py case3 evidence_out/case3
boardproof verify evidence_out/case3/case3_relay_isolation --spec cases/case3_relay_isolation/acceptance_spec.yaml               # 3A
boardproof verify evidence_out/case3/case3_relay_isolation --spec cases/case3_relay_isolation/acceptance_spec.yaml --fix-plan    # 3B
boardproof verify evidence_out/case3/case3_relay_isolation --spec cases/case3_relay_isolation/acceptance_spec_strict.yaml --fix-plan  # 异常 C
boardproof verify-pack <证据包目录>
```

`--fix-plan` 只出修复计划，不自动修改工程，由人执行修复。白名单只有「补填立创编号」。

## 预期与实测结论

实测时间与环境：2026-12-06（UTC+8），`lceda-pro` 4.1.124、`ngspice-44.2`，L3、L5 为默认 `desktop` profile。重建：原理图 DRC 0 条、网表 5 个网络严格核对通过、焊盘 14/14 核对通过、手工走线 18/18、PCB DRC 通过。三次 `verify` 前后工程文件哈希一致；三个证据包 `verify-pack` 均为 `OK`。

| 情形 | 预期 | 实测 |
| --- | --- | --- |
| 3A：基础 spec | `CONDITIONAL` | `CONDITIONAL`（一致） |
| 3B：基础 spec + `--fix-plan` | `HOLD_FOR_HUMAN_ECO` | `HOLD_FOR_HUMAN_ECO`（一致）；`human_eco` 2 条：LOAD_A、LOAD_B 加宽走线 |
| 异常 C：加严 spec + `--fix-plan` | `BLOCKED`，`human_eco` 非空 | `BLOCKED`（一致）；`human_eco` 3 条：lv–hv 隔离几何、LOAD_A / LOAD_B 加宽走线 |

各层实测（3A）：

| 层 | 状态 | 明细 |
| --- | --- | --- |
| L1 | `PASS` | 原理图 ERC、PCB DRC 通过，BOM 6 个器件均有立创编号 |
| L2 | `PASS` | `I_D2` 在 3.0mA ±20% 内（Vin=5.25V 时 3.25mA）；线圈按 125Ω 电阻建模，触点回路不进仿真 |
| L3 | `WARN` | 21 行无超额定、无超降额；K1 触点电流 3A / 降额限 5.78A、触点电压 24V / 30V、线圈 5.25V / 6.5V；D1 反压 5.25V / 降额限 70V；灰区 2 条未检：D1 浪涌/续流电流、D2 结温（手册无 Tjmax/热阻） |
| L4 | `PASS` | lv–hv 最小电气间隙 = 最小爬电 = 4.078mm（LED_A–LOAD_A，层 1），≥ 2.0 / 2.5mm |
| L5 | `WARN` | LOAD_A、LOAD_B 电流密度 337.46 A/mm²，**是门限 20 A/mm² 的 16.9 倍**；压降 0.19%（门限 1%） |
| L6 | `PASS` | 5/5 击杀；`M3_CLEARANCE_SHRINK` 把负载侧铜皮平移使间距缩到 1.0mm，由 L4 抓到 |
| L7 | 非必需，未运行 | — |
| L8 | `PASS` | 证据包与清单生成通过，追溯矩阵 38 行 |

异常 C 的阻断原因：lv–hv 电气间隙 4.078mm 低于 6.0mm、爬电 4.078mm 低于 8.0mm（LED_A–LOAD_A，层 1）。修复计划（白名单内）为空，越界项全部进入 `human_eco`，由人评估改板。

证书（Markdown / HTML）与 CLI 输出都有「超限预警项」表，写出实际值、门限与倍数。
