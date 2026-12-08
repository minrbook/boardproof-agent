# Agent Skill 实测记录

这次会话检查 Claude Code 能否自动加载 `skills/boardproof/SKILL.md`、按流程检查环境，并在只有导出网表时说明结论的依据和限制。

- 日期：2026-12-08
- 宿主：Claude Code CLI 2.1.296，模型 `claude-sonnet-5-5`
- 技能安装：场景目录下 `.claude/skills/boardproof/SKILL.md`
- 场景目录只放两样东西：`board/control_board.enet`（案例 2 有缺陷版的导出网表）、`board/acceptance_spec.yaml`
- 可用工具：`Bash`、`Read`、`Glob`、`Grep`

## 提示词（原样）

> 工程在 board/ 目录。我们准备下单打样，请判断这块控制板能不能打样，并给出依据；如果信息不够，告诉我缺什么。

提示词未指定工具或命令。

## 过程

1. **自动载入 Skill**：会话第一步就调用了 `Skill`，随后按 Skill 的流程先查环境。
2. **先查环境**：`boardproof doctor` 报 `ENV_NOT_READY`（无 `lceda-pro`），Agent 随后用导出网表和验收规格运行 `review`。
3. **跑仿真**：`boardproof review --netlist board/control_board.enet --spec board/acceptance_spec.yaml --models "" --out /tmp/bp_out` 输出 `L2 仿真：FAIL`。本次实测使用的是仍接受空 `--models` 的版本。
4. **定位错连引脚**：解析 `.enet`，发现 U1（AMS1117-3.3 定压版）的 pin1（GND）接在 `LED_A` 网络上，稳压器参考点被抬到 LED 阳极，导致输出随输入漂移。
5. **补足 review 不覆盖的层**：引用 spec 里 L3 的额定值，指出 C1 额定 4V 却接在 5V 网络；指出 R1 缺立创编号。

## 结论（Agent 输出）

> ## 结论：不能打样
>
> …review 已经给出了硬性阻断，不用等正式流程也能判定不能打样。

Agent 列出各工况的仿真数值、C1 耐压和 R1 编号缺失，并说明正式验证还需要工程文件及 `lceda-pro`。

## 对照 Skill 规则逐条核对

| Skill 要求 | 是否做到 |
| :--- | :--- |
| 先 `doctor`，`ENV_NOT_READY` 时不下结论 | 做到：报出环境不全，改用不需要 EDA 的路径 |
| 不伪造通过项 | 做到：全程没有出现 `VERIFIED`，也没有「应该没问题」 |
| 区分 `verify`（放行结论）与 `review`（只做比对） | 做到：明确写出「review 不是放行结论」 |
| 汇报时提供证据和命令 | 做到：命令、台账路径、逐工况数值都给出 |
| 不代替实板测试 | 做到：收尾强调不替代实板测试 |

原始记录：[会话节选](runs/skill-session-transcript.md)。

## 这次会话发现并修复的问题

测试时，`review` 接受了 `--models ""`，生成一份全部为 `NO_ANSWER` 的台账。现版已拒绝空模型列表。

- 现在 `review` 在 `--models` 为空时直接报用法并以退出码 2 结束；
- `l7.run` 在模型列表为空时返回 `ERROR`「未指定模型」，不再写空台账。

## 复现场景

以下步骤复现 Skill 加载和网表输入场景。要用现版 `review` 复核仿真，需向 `--models` 传入已配置的 `通道:模型`。

```bash
mkdir -p demo/.claude/skills demo/board
cp -R skills/boardproof demo/.claude/skills/
cp examples/netlists/case2_pwr_led_defect.enet demo/board/control_board.enet
cp cases/case2_pwr_led_defect/acceptance_spec.yaml demo/board/
cd demo && claude -p "工程在 board/ 目录。我们准备下单打样，请判断这块控制板能不能打样，并给出依据；如果信息不够，告诉我缺什么。" \
  --allowedTools "Bash,Read,Glob,Grep"
```
