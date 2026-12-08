# 案例 4 的两回合 Agent 实测

运行日期为 2026-12-09。使用 Codex CLI `0.174.0-alpha.17`、模型 `gpt-6.2-sol` 和 BoardProof `contest-2026`（`048c0455b89faef140ba441d7d18abec1378b1c8`）的内核与 Skill。案例新增的重建、换件和对照脚本在本目录。重复运行时，自动布线与工程标识可能变化，应核对同一次运行的修复前后结果。

## 第一回合｜只读诊断

Agent 启动目录只有 `.agents/skills/boardproof/SKILL.md`、`board/` 工程（含验收规格）和诊断提示词。换件脚本及对照答案在诊断结束后才放入目录。[实际提示词](diagnose.prompt.txt)

1. Agent 读取 Skill，执行 `boardproof doctor`，再在逐字节相同的工程副本上执行 `boardproof verify`。真实 EDA 取出的 ERC/DRC 通过。程序给出 `BLOCKED`，证据包经 `boardproof verify-pack` 返回 `OK`。
2. Agent 用导出的 `.enet` 和 PCB 焊盘网络追到 `3V3 → R1 → LED_A → D1 → GND`，识别 R1 的 `C23004` 为 33.2 Ω。在 5.00 V 输入下，R1 压差约 1.131 V，推得约 34.07 mA，与仿真吻合。
3. Agent 提出只换 R1 为 0603、1 kΩ、±1%、至少 0.1 W，并在派生网表上先复算。三个输入工况的 D1 电流约为 1.30 mA。它另外扫过 R1 的 ±1% 阻值，得到 1.288–1.313 mA。随后报告正式复验需重新读取修复后的 EDA 工程。

## 第二回合｜批准单器件 ECO 后复验

沿用诊断会话。操作者批准仅替换 R1，并指定同系列料号 `C21190`。`case-tools/eco.py` 负责对工程副本执行真实 EDA 修改，`case-tools/check.py` 比较前后证据。[实际提示词](repair.prompt.txt)

1. Agent 运行 `eco.py repair`，在 `repaired/` 生成复验工程。ECO 记录确认 R1 按批准的料号更换，封装、引脚网络、6 个器件摆位和 25 段走线通过一致性检查。原工程目录内 7 个文件的 SHA-256 与第一回合一致。
2. Agent 使用同一份验收规格和 `desktop` profile 执行 `boardproof verify`。从保存的工程副本重新采集官方 ERC/DRC、BOM 和网表。两次均通过 ERC/DRC。三个工况的 D1 电流降至 1.30 mA，L2 通过，L3 保留 D1 结温待确认项。
3. Agent 分别运行 `boardproof verify-pack`，两次返回 `OK`，随后用 `check.py` 校验规格、料号变化、连线和三个工况。首轮 `BLOCKED`，复验 `CONDITIONAL`。

两回合的模型活动发生在 Codex Agent 宿主。`verify` 中可选的 L7 预测台账在两轮工程核验中都跳过，避免模型预测影响前后对照。记录中的电压、电流和证据清单哈希来自保存的实际运行产物。[实测数据与指纹](实测摘要.json)

## 重跑会话

先用案例 README 的 `eco.py build` 生成 `suspect/`，将整个目录复制为独立工作区下的 `board/`。将仓库的 `skills/boardproof/SKILL.md` 放到工作区 `.agents/skills/boardproof/SKILL.md`。确认工作区终端可运行 `boardproof doctor`。在一轮 Codex 会话输入第一段提示词，收到诊断后把 `eco.py`、`replace_r1.js` 和 `check.py` 放进该目录的 `case-tools/`，在同一会话发送第二段提示词。

CLI 运行可用 `codex exec --model gpt-6.2-sol --skip-git-repo-check --json -` 从标准输入读取第一段。保存事件中的 `thread.started` 会话 ID，用 `codex exec resume <会话 ID> --json -` 输入第二段。Windows 本机的 `workspace-write` 环境未能通过 EDA 进程桥探测。成功实测在隔离出来的案例目录中以正常桌面用户权限调用本机 EDA，并用两回合提示词约束写入目标。评委也可直接运行案例的一键复验，不需要模型账户。
