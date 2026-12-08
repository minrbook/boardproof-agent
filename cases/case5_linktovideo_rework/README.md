# 案例 5｜Link to Video 首版实板故障复算

Link to Video 是 Mark Dymek 开源的 NES-001 电源与复合视频替换板，硬件许可为 CERN-OHL-S-2.0。原作者记录首版实板有正常的 5 V 供电，但没有复合视频输出。Q1 发射极被绑在 +5 V 网络上。仓库保留了 2026-07-16 的 PCBWay 制造网表、问题修复提交和针对旧板的返修说明。[OSHWA US002842](https://certification.oshwa.org/us002842.html) · [上游故障与返修记录](https://github.com/danielboston38/linktovideo#q1-emitter-rework-v1-boards) · [修复提交](https://github.com/danielboston38/linktovideo/commit/185a5bbf74819cdd13ca8c086fb1af1fb74eacd9)

## 从三个历史版本复算

| 版本 | PCB 焊盘连接 | Q1 发射极探针 | C1 正极探针 |
| --- | --- | --- | --- |
| [V1 制造批次](https://github.com/danielboston38/linktovideo/tree/1c1a4264ed8fc74af54c3953adcc5ca975e6ca33/pcbway_production/2026-07-16-23-35-56) | Q1 发射极直连 +5 V，C1 正极经 R1 接 +5 V | 0.999001 V，`FAIL` | 0.768640 V，`FAIL` |
| [修复提交的直接父版](https://github.com/danielboston38/linktovideo/tree/73425bb92955097f6c44035bc6aff1dc8ee308b2) | Q1 发射极、C1 正极均直连 +5 V | 0.999001 V，`FAIL` | 0.999001 V，`PASS` |
| [修复提交](https://github.com/danielboston38/linktovideo/tree/185a5bbf74819cdd13ca8c086fb1af1fb74eacd9) | Q1 发射极经 R1 接 +5 V，C1 正极直连 +5 V | 0.768640 V，`PASS` | 0.999001 V，`PASS` |

前两行的区别说明了为什么要核对制造批次。只看修复提交的直接父版，会漏掉实际 V1 批次上的 **C1 隔着电阻接到电源轨**。回放逐项核对了 V1 设计文件与该批次 IPC 制造网表中的 6 个焊盘。R1 电阻值使用 PCB 和制造 BOM 中的 300 Ω。上游返修文档里的约 330 Ω 是辨别连线的参考读数。[制造 BOM 与 IPC 网表](https://github.com/danielboston38/linktovideo/tree/1c1a4264ed8fc74af54c3953adcc5ca975e6ca33/pcbway_production/2026-07-16-23-35-56)

## 复现方法

在仓库根目录安装 BoardProof 和 ngspice 后运行。脚本按完整 Git 提交号读取三个上游 `.kicad_pcb` 和一份 IPC 文件，并逐一核对输入 SHA-256。也可用 `--upstream <本地 Git 克隆路径>` 从同一组提交离线读取。输出目录须为新目录。

```bash
python cases/case5_linktovideo_rework/replay.py evidence_out/linktovideo-replay
```

脚本从 PCB 焊盘提取 J4.3、Q1.1、R1.1、R1.2、C1.1 和 C2.1 的网络属性。它保留 R1 的实际阻值和两端连线，并分别对 Q1 发射极和 C1 正极运行同一套虚拟探针。探针用 1.0 V 激励，经 1 Ω 串联电阻接到原板 +5 V 网络，再以 1 kΩ 对被测点加负载。按修复要求，Q1 发射极应经过 R1，C1 正极应直连电源。BoardProof L2 用 ngspice 检查两个电压区间，单个探针的验收规格在三个版本中固定。

输出包括 `comparison.json`、每个探针的验收 YAML、由上游焊盘网络派生的 `.enet`，以及 BoardProof 输出的 SPICE 元件片段。可以从结果逐项追溯到上游提交、焊盘、器件阻值和检查范围。[已复算的 JSON](复算摘要.json)

表中电压是**低压虚拟探针的仿真读数**，用于复核故障支路的直流连接。上游实板故障依据来自原作者，修复后的 `PASS` 特指这两项 L2 断言。完整的视频链路、整板 ERC/DRC 和修复后的实物测试还需各自的证据。用于展示完整嘉立创 EDA 工程和 Agent 修复复验时，见[案例 4](../case4_drc_clean_overcurrent/README.md)。
