"""总放行仲裁器（实现方案 §2.3）：硬编码状态机，按严格降序优先级确定性裁定。

输入是各证据层已归类的发现项。本模块不读取任何大模型意见：模型只能经
``conditionals`` 贡献灰区项，因此永远无法推翻 BLOCKED 等红牌。

TODO(待定)：``--skip-llm`` 的结论上限、未给 ``--models`` 时 L7 的行为尚未拍板，
本模块不处理；各层 ``LayerResult`` 到本输入的归类留待后续实现各层时补充。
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
    kill_rate: float | None = None  # None 表示自证未产出结果
    blockers: list[str] = field(default_factory=list)  # 确定性硬伤（§2.3 第 3 条）
    eco_items: list[str] = field(default_factory=list)  # 越界修复的人工 ECO 清单
    conditionals: list[str] = field(default_factory=list)  # 灰区项（§2.3 第 5 条）


@dataclass(frozen=True)
class Decision:
    verdict: Verdict
    reasons: list[str]


def arbitrate(evidence: Evidence) -> Decision:
    """按 ENV_NOT_READY > UNVERIFIED_CHECKER > BLOCKED > HOLD_FOR_HUMAN_ECO
    > CONDITIONAL > VERIFIED 裁定。"""
    if evidence.env_errors:
        return Decision(Verdict.ENV_NOT_READY, list(evidence.env_errors))

    if evidence.min_kill_rate is not None and (
        evidence.kill_rate is None or evidence.kill_rate < evidence.min_kill_rate
    ):
        summary = (
            f"[UNVERIFIED_CHECKER] 变异击杀率 {evidence.kill_rate}"
            f" < 要求 {evidence.min_kill_rate}"
        )
        # 自证未产出结果（None）按未达标处理；硬伤一并列出，不隐瞒。
        return Decision(Verdict.UNVERIFIED_CHECKER, [*evidence.blockers, summary])

    if evidence.blockers:
        # 2026-12-06 用户定稿：BLOCKED 优先于 HOLD_FOR_HUMAN_ECO，
        # ECO 事项并入阻断原因并标注来源。
        eco = [f"[HUMAN_ECO] {item}" for item in evidence.eco_items]
        return Decision(Verdict.BLOCKED, [*evidence.blockers, *eco])

    if evidence.eco_items:
        return Decision(Verdict.HOLD_FOR_HUMAN_ECO, list(evidence.eco_items))

    if evidence.conditionals:
        return Decision(Verdict.CONDITIONAL, list(evidence.conditionals))

    return Decision(Verdict.VERIFIED, [])
