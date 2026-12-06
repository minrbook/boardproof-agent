"""总放行仲裁器（实现方案 §2.3）：硬编码状态机，按严格降序优先级确定性裁定。

输入是各证据层已归类的发现项。本模块不读取任何大模型意见：模型只能经
``conditionals`` 贡献灰区项，因此永远无法推翻 BLOCKED 等红牌，任何档位
也不得把模型意见升为 BLOCKED。

规则 A（必需层未执行）：``not_run`` 非空时结论最高为 CONDITIONAL，未执行层
列入 ``Decision.not_run``；``reasons`` 只含确定性阻断原因（HOLD_FOR_HUMAN_ECO、
CONDITIONAL 与 VERIFIED 时为空），人工 ECO 事项在所有结论下原样写入
``Decision.human_eco``（不并入 ``reasons``）。若存在更高优先级的红牌或人工
ECO，则保持原结论与原阻断原因不变，同时原样保留 ``human_eco``、``conditionals``
与 ``not_run``。

TODO(待定)：``--skip-llm`` 的结论上限、未给 ``--models`` 时 L7 的行为尚未拍板，
本模块不处理。
"""

from dataclasses import dataclass, field
from enum import StrEnum


class Verdict(StrEnum):
    ENV_NOT_READY = "ENV_NOT_READY"
    UNVERIFIED_CHECKER = "UNVERIFIED_CHECKER"
    BLOCKED = "BLOCKED"
    HOLD_FOR_HUMAN_ECO = "HOLD_FOR_HUMAN_ECO"
    CONDITIONAL = "CONDITIONAL"
    VERIFIED = "VERIFIED"


@dataclass(frozen=True)
class Evidence:
    """各层汇总后的发现项，均为人类可读的原因文本。"""

    env_errors: list[str] = field(default_factory=list)  # doctor/路径等前置失败
    min_kill_rate: float | None = None  # None 表示该档位不要求变异自证
    kill_rate: float | None = None  # None 表示自证未产出结果，按未达标处理
    blockers: list[str] = field(default_factory=list)  # 确定性硬伤（§2.3 第 3 条）
    eco_items: list[str] = field(default_factory=list)  # 越界修复的人工 ECO 清单
    conditionals: list[str] = field(default_factory=list)  # 灰区项（§2.3 第 5 条）
    not_run: list[str] = field(default_factory=list)  # 必需但未执行的层（规则 A）
    # 失败闭合：未给出 L1 结果视为未 PASS；确定性层 ERROR 并入阻断原因。
    l1_passed: bool = False
    layer_errors: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Decision:
    verdict: Verdict
    reasons: list[str]
    human_eco: list[str] = field(default_factory=list)
    conditionals: list[str] = field(default_factory=list)
    not_run: list[str] = field(default_factory=list)


def _blockers(evidence: Evidence) -> list[str]:
    reasons = list(evidence.blockers)
    if not evidence.l1_passed:
        reasons.append("[L1] 官方 ERC/DRC 未通过（失败闭合：VERIFIED 要求 L1 为 PASS）")
    reasons.extend(f"[LAYER_ERROR] {item}" for item in evidence.layer_errors)
    return reasons


def arbitrate(evidence: Evidence) -> Decision:
    """按 ENV_NOT_READY > UNVERIFIED_CHECKER > BLOCKED > HOLD_FOR_HUMAN_ECO
    > CONDITIONAL > VERIFIED 裁定。"""
    human_eco = list(evidence.eco_items)
    conditionals = list(evidence.conditionals)
    not_run = list(evidence.not_run)

    if evidence.env_errors:
        return Decision(
            Verdict.ENV_NOT_READY,
            list(evidence.env_errors),
            human_eco=human_eco,
            conditionals=conditionals,
            not_run=not_run,
        )

    blockers = _blockers(evidence)
    if evidence.min_kill_rate is not None and (
        evidence.kill_rate is None or evidence.kill_rate < evidence.min_kill_rate
    ):
        # 自证未产出结果（None）按未达标处理；硬伤一并列出，不隐瞒。
        summary = (
            f"[UNVERIFIED_CHECKER] 变异击杀率 {evidence.kill_rate}"
            f" < 要求 {evidence.min_kill_rate}"
        )
        return Decision(
            Verdict.UNVERIFIED_CHECKER,
            [*blockers, summary],
            human_eco=human_eco,
            conditionals=conditionals,
            not_run=not_run,
        )

    if blockers:
        # 2026-12-06 用户定稿：BLOCKED 优先于 HOLD_FOR_HUMAN_ECO；
        # 阻断原因只含确定性硬伤，人工 ECO 事项单独写入 human_eco。
        return Decision(
            Verdict.BLOCKED,
            blockers,
            human_eco=human_eco,
            conditionals=conditionals,
            not_run=not_run,
        )

    if human_eco:
        return Decision(
            Verdict.HOLD_FOR_HUMAN_ECO,
            [],
            human_eco=human_eco,
            conditionals=conditionals,
            not_run=not_run,
        )

    if conditionals or not_run:
        return Decision(
            Verdict.CONDITIONAL,
            [],
            human_eco=human_eco,
            conditionals=conditionals,
            not_run=not_run,
        )

    return Decision(
        Verdict.VERIFIED,
        [],
        human_eco=human_eco,
        conditionals=conditionals,
        not_run=not_run,
    )
