# 案例 4｜规则检查通过的 LED 过流板

一块 5 V 输入、3.3 V 稳压的样板通过了嘉立创 EDA 的原理图 ERC 和 PCB DRC。提交打样前，还要核对 LED 支路能否满足 **1.30 mA ±20%** 的项目要求。案例从项目自有的案例 1 派生，使用系统库的真实器件创建缺陷工程。缺陷在网表中表现为 33.2 Ω 的限流电阻。

## 前后对照

| 检查项 | 疑似故障板 | 更换 R1 后 |
| --- | --- | --- |
| 官方原理图 ERC / PCB DRC | 0 条违规 / 通过 | 0 条违规 / 通过 |
| R1 | UNI-ROYAL `C23004`，33.2 Ω，0603 | 同系列 `C21190`，1 kΩ，0603 |
| 3V3 仿真值 | 三个输入工况均为 3.300 V | 三个输入工况均为 3.300 V |
| D1 仿真工作点电流 | 34.068–34.069 mA | 约 1.300 mA |
| D1 仿真功耗峰值（各 DC 工况） | 73.89 mW，高于 40 mW 额定 | 约 2.60 mW |
| 放行裁决 | `BLOCKED` | `CONDITIONAL`，仍需人工确认 D1 结温 |

实测环境为 Windows、Python 3.12.14、嘉立创 EDA 4.1.124、ngspice 47、默认 `desktop` profile。L3 从器件库读到 D1 正向电流额定 20 mA，同时记录规格回落值 25 mA 的差异。34.07 mA 在两种额定口径下都超限。电流和功耗来自集总仿真。D1 使用通用模型，尚无实板量测。

修复脚本用官方 Source API 在工程副本上更换 R1，等原理图写盘和网表刷新，再同步 PCB。脚本核对前后器件料号、封装、引脚网络、器件摆位和走线。复验重新打开已保存的副本，从 EDA 重新导出网表并运行规则检查。换件资料可按料号核对。[33.2 Ω 器件](https://www.lcsc.com/product-detail/C23004.html) · [1 kΩ 器件](https://www.lcsc.com/product-detail/C21190.html)

## 从零复现

在仓库根目录执行。按 [环境说明](../../docs/reference.md#复现环境lceda-prolinux-x64) 安装 BoardProof、`lceda-pro` 和 `ngspice`。EDA 客户端需能检索嘉立创系统库。本案例可用 Python 运行，无需 Bash。首次运行请使用全新的输出目录。

```bash
python cases/case4_drc_clean_overcurrent/eco.py demo evidence_out/case4-replay
```

`demo` 重建工程、重跑两次完整验证、执行预设的单器件 ECO，并实核前后证据。脚本成功退出时会打印两份证据包的位置和三个工况的对照表。需要逐步观察或录制 Agent 会话时，使用下面的分步命令。

```bash
boardproof doctor
python cases/case4_drc_clean_overcurrent/eco.py build evidence_out/case4
boardproof verify evidence_out/case4/suspect --profile desktop --fix-plan --skip-llm --out evidence_out/case4/before
```

预期 `BLOCKED`，退出码为 `1`。证书中 L1 为 `PASS`，L2 的 `I_D1` 失败且 `V_3V3` 通过，L3 报告 D1 正向电流和功耗超额定。在证据包的 `artifacts/netlist.enet` 里追查 `D1` 的阳极网络 `LED_A`，即可找到与 `3V3` 相连的 R1。立创库料号 `C23004` 对应 33.2 Ω，规格所需阻值可由 `(3.3 V − 2.0 V) / 1.30 mA ≈ 1 kΩ` 得出。

确认修复范围后，使用重建命令末行输出的 `.eprj3` 路径作为 `<疑似故障工程.eprj3>`。修复命令拒绝覆盖已有目录。

```bash
python cases/case4_drc_clean_overcurrent/eco.py repair "<疑似故障工程.eprj3>" evidence_out/case4/repaired
boardproof verify evidence_out/case4/repaired --profile desktop --skip-llm --out evidence_out/case4/after
python cases/case4_drc_clean_overcurrent/check.py "<before 下的证据包目录>" "<after 下的证据包目录>" evidence_out/case4/repaired.eco.json
```

复验预期 `CONDITIONAL`，退出码为 `1`。对照脚本同时校验两包哈希、确认验收规格与 profile 相同、比较从两版工程导出的料号和网络，并逐一核对三组电压、电流与结论。各次 `verify` 输出末行给出证据包路径。评委可分别打开其中的 `TRUST_CERTIFICATE.html` 查看追溯证据，也可单独运行 `boardproof verify-pack <证据包目录>`。

验收规格由重建脚本从案例 1 生成，保留其电压、电流和降额要求。L5 的走线估算使用 50 mA 的 LED 支路复核包络，输入侧与回流另计 10 mA 的稳压器静态电流裕量。前后共用同一份生成的规格。`--projects-dir` 可指定 EDA 实际工程目录。重建会在该目录下创建唯一命名的工程，并把待查工程复制到输出目录。

[真实 Agent 会话、原始提示词与复验步骤](Agent-实测.md)
