from itertools import product

import pytest

from boardproof.verdict_arbiter import Evidence, Verdict, arbitrate

# 各信号按优先级从高到低排列：(Evidence 字段, 触发值, 对应结论)
SIGNALS = [
    ("env_errors", ["doctor 失败"], Verdict.ENV_NOT_READY),
    ("kill_rate", 0.5, Verdict.UNVERIFIED_CHECKER),  # 配合 min_kill_rate=1.0
    ("blockers", ["ERC 报错 2"], Verdict.BLOCKED),
    ("eco_items", ["移动板框 J1"], Verdict.HOLD_FOR_HUMAN_ECO),
    ("conditionals", ["STOCK_UNVERIFIED"], Verdict.CONDITIONAL),
]


def build(flags: tuple[bool, ...], **extra) -> Evidence:
    values = {"min_kill_rate": 1.0, "kill_rate": 1.0, "l1_passed": True, **extra}
    for on, (name, value, _) in zip(flags, SIGNALS):
        if on:
            values[name] = value
    return Evidence(**values)


def test_verified_when_nothing_triggers():
    decision = arbitrate(Evidence(min_kill_rate=1.0, kill_rate=1.0, l1_passed=True))
    assert decision.verdict is Verdict.VERIFIED
    assert decision.reasons == []


def test_verified_when_self_test_not_required():
    assert arbitrate(Evidence(l1_passed=True)).verdict is Verdict.VERIFIED


@pytest.mark.parametrize("flags", list(product([False, True], repeat=len(SIGNALS))))
def test_every_precedence_combination(flags):
    expected = next(
        (verdict for on, (_, _, verdict) in zip(flags, SIGNALS) if on),
        Verdict.VERIFIED,
    )
    assert arbitrate(build(flags)).verdict is expected


def test_env_not_ready_lists_only_env_errors():
    decision = arbitrate(Evidence(env_errors=["a", "b"], blockers=["x"]))
    assert decision.reasons == ["a", "b"]


def test_kill_rate_equal_to_threshold_passes():
    assert (
        arbitrate(Evidence(min_kill_rate=0.8, kill_rate=0.8, l1_passed=True)).verdict
        is Verdict.VERIFIED
    )


def test_required_self_test_without_result_is_unverified():
    decision = arbitrate(Evidence(min_kill_rate=1.0, kill_rate=None, l1_passed=True))
    assert decision.verdict is Verdict.UNVERIFIED_CHECKER


def test_unverified_checker_keeps_blockers_visible():
    decision = arbitrate(
        Evidence(min_kill_rate=1.0, kill_rate=0.4, blockers=["DRC 报错 1"], l1_passed=True)
    )
    assert decision.verdict is Verdict.UNVERIFIED_CHECKER
    assert decision.reasons[0] == "DRC 报错 1"
    assert "UNVERIFIED_CHECKER" in decision.reasons[-1]


def test_blocked_wins_over_eco_and_merges_eco_with_source():
    decision = arbitrate(
        Evidence(
            blockers=["爬电距离不足"],
            eco_items=["重布 N1", "移动板框"],
            l1_passed=True,
        )
    )
    assert decision.verdict is Verdict.BLOCKED
    assert decision.reasons == [
        "爬电距离不足",
        "[HUMAN_ECO] 重布 N1",
        "[HUMAN_ECO] 移动板框",
    ]


def test_eco_alone_holds_for_human():
    decision = arbitrate(
        Evidence(eco_items=["移动板框"], conditionals=["仿真 HOLD"], l1_passed=True)
    )
    assert decision.verdict is Verdict.HOLD_FOR_HUMAN_ECO
    assert decision.reasons == ["移动板框"]


def test_conditional_reports_reasons():
    decision = arbitrate(
        Evidence(conditionals=["仿真 HOLD", "模型分歧"], l1_passed=True)
    )
    assert decision.verdict is Verdict.CONDITIONAL
    assert decision.reasons == ["仿真 HOLD", "模型分歧"]


def test_llm_opinion_cannot_override_red_card():
    # 模型意见只能作为灰区项进入，任何档位都不得将其升为 BLOCKED。
    decision = arbitrate(
        Evidence(blockers=["ERC 报错 1"], conditionals=["模型一致好评/分歧"], l1_passed=True)
    )
    assert decision.verdict is Verdict.BLOCKED
    assert decision.reasons == ["ERC 报错 1"]


def test_missing_l1_pass_is_blocked():
    # 默认 l1_passed=False：未给出 L1 结果不得签发 VERIFIED。
    decision = arbitrate(Evidence())
    assert decision.verdict is Verdict.BLOCKED
    assert any(r.startswith("[L1]") for r in decision.reasons)


def test_l1_not_pass_blocks_even_with_conditionals():
    decision = arbitrate(Evidence(l1_passed=False, conditionals=["STOCK_UNVERIFIED"]))
    assert decision.verdict is Verdict.BLOCKED
    assert any(r.startswith("[L1]") for r in decision.reasons)


def test_layer_error_is_a_blocker():
    decision = arbitrate(
        Evidence(l1_passed=True, layer_errors=["L2 ngspice 崩溃"], conditionals=["仿真 HOLD"])
    )
    assert decision.verdict is Verdict.BLOCKED
    assert decision.reasons == ["[LAYER_ERROR] L2 ngspice 崩溃"]


def test_unverified_checker_lists_fail_closed_blockers():
    decision = arbitrate(
        Evidence(min_kill_rate=1.0, kill_rate=0.4, layer_errors=["L4 几何引擎异常"])
    )
    assert decision.verdict is Verdict.UNVERIFIED_CHECKER
    assert decision.reasons[0].startswith("[L1]")
    assert decision.reasons[1] == "[LAYER_ERROR] L4 几何引擎异常"
    assert "UNVERIFIED_CHECKER" in decision.reasons[-1]


def test_input_lists_are_not_mutated():
    blockers, eco, errors = ["b"], ["e"], ["L3 崩溃"]
    arbitrate(Evidence(blockers=blockers, eco_items=eco, layer_errors=errors, l1_passed=True))
    assert blockers == ["b"] and eco == ["e"] and errors == ["L3 崩溃"]
