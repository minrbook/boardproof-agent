---
name: boardproof
description: 用 BoardProof 给嘉立创EDA工程出具打样放行结论与可复现证据包；回答「这块板敢不敢打样」，或在没有 EDA 客户端时用导出网表做仿真与模型预测比对。
---

# BoardProof 验证技能

## 何时使用

- 用户问一块 PCB 能不能打样、有没有隐患、AI 画的板靠不靠谱。
- 用户手上有 `.eprj2` / `.eprj3` 工程，或从嘉立创EDA导出的 `.enet` 网表。
- 用户要一份可核对的验证证据（证书、哈希清单），而不是口头结论。

## 先决条件

- `boardproof` 可执行：`pip install -e ".[dev]"`（仓库根目录）。
- `verify` 需要 `lceda-pro`（嘉立创EDA专业版 CLI）与 `ngspice`；`review` 只需要 `ngspice`。
- 案例需要 `acceptance_spec.yaml`（断言、降额、间距阈值、L7 容差都在里面）。

## 怎么用

```bash
boardproof doctor                 # 先确认环境，ENV_NOT_READY 时不要下结论
boardproof verify <工程> --spec <spec.yaml> [--fix-plan] [--models 通道:模型,...]
boardproof review --netlist <x.enet> --spec <spec.yaml> --models 通道:模型,...
boardproof verify-pack <证据包目录>   # 复核证据包是否被改动
```

## 怎么解读

| 结论 | 该做什么 |
| :--- | :--- |
| `VERIFIED` | 可进入打样前人工终审；仍不替代实板测试。 |
| `CONDITIONAL` | 看 `灰区项`：未检项、降额临界、模型预测不符、未执行层；逐项让人确认。 |
| `BLOCKED` | 禁止打样。把 `阻断原因` 原样转述，不要改写、不要弱化。 |
| `HOLD_FOR_HUMAN_ECO` | 有越界修复，只能人工改版；原工程未被修改。 |
| `UNVERIFIED_CHECKER` | 检查器自证没过（变异击杀率低），结论不可信，先修检查器。 |
| `ENV_NOT_READY` | 环境不全，先修复环境；不要伪造通过项。 |

- 模型意见（L7）只出现在灰区项，永远不能推翻 `BLOCKED`，也不能把结论升为 `VERIFIED`。
- 汇报时给出证据包路径与其中关键字段（`blocking_reasons`、`conditionals`、`layers`），不要说「我感觉没问题」。

## 边界

- 不修改原工程（`--fix-plan` 只出计划）。
- 不做安规或医疗认证宣称，不替代法定检验与实板测试。
