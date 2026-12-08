import dataclasses
from itertools import product

import pytest

from boardproof.verdict_arbiter import Decision, Evidence, Verdict, arbitrate

# 各信号按优先级从高到低排列：(Evidence 字段, 触发值, 对应结论)
SIGNALS = [
    ("env_errors", ["doctor 失败"], Verdict.ENV_NOT_READY),
    ("kill_rate", 0.5, Verdict.UNVERIFIED_CHECKER),  # 配合 min_kill_rate=1.0
    ("blockers", ["ERC 报错 2"], Verdict.BLOCKED),
    ("eco_items", ["移动板框 J1"], Verdict.HOLD_FOR_HUMAN_ECO),
    ("conditionals", ["STOCK_UNVERIFIED"], Verdict.CONDITIONAL),
    ("not_run", ["L2 ngspice 仿真"], Verdict.CONDITIONAL),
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
    assert decision.human_eco == []
    assert decision.conditionals == []
    assert decision.not_run == []


def test_verified_when_self_test_not_required_and_not_run_empty():
    decision = arbitrate(Evidence(l1_passed=True, not_run=[]))
    assert decision.verdict is Verdict.VERIFIED
    assert decision.reasons == []
    assert decision.human_eco == []
    assert decision.conditionals == []
    assert decision.not_run == []


@pytest.mark.parametrize("flags", list(product([False, True], repeat=len(SIGNALS))))
def test_every_precedence_combination(flags):
    expected = next(
        (verdict for on, (_, _, verdict) in zip(flags, SIGNALS) if on),
        Verdict.VERIFIED,
    )
    assert arbitrate(build(flags)).verdict is expected


def test_env_not_ready_lists_only_env_errors():
    decision = arbitrate(Evidence(env_errors=["a", "b"], blockers=["x"]))
    assert decision.verdict is Verdict.ENV_NOT_READY
    assert decision.reasons == ["a", "b"]
    assert decision.human_eco == []
    assert decision.conditionals == []
    assert decision.not_run == []


def test_kill_rate_equal_to_threshold_passes():
    assert (
        arbitrate(Evidence(min_kill_rate=0.8, kill_rate=0.8, l1_passed=True)).verdict
        is Verdict.VERIFIED
    )


def test_required_self_test_without_result_is_unverified():
    decision = arbitrate(Evidence(min_kill_rate=1.0, kill_rate=None, l1_passed=True))
    assert decision.verdict is Verdict.UNVERIFIED_CHECKER


@pytest.mark.parametrize(
    "threshold, result", [(float("nan"), 1.0), (0.8, float("nan")), (0.8, float("inf")), (-0.1, 1.0)]
)
def test_invalid_mutation_rate_or_threshold_is_unverified(threshold, result):
    decision = arbitrate(Evidence(min_kill_rate=threshold, kill_rate=result, l1_passed=True))
    assert decision.verdict is Verdict.UNVERIFIED_CHECKER


def test_unverified_checker_keeps_blockers_visible():
    decision = arbitrate(
        Evidence(min_kill_rate=1.0, kill_rate=0.4, blockers=["DRC 报错 1"], l1_passed=True)
    )
    assert decision.verdict is Verdict.UNVERIFIED_CHECKER
    assert decision.reasons[0] == "DRC 报错 1"
    assert "UNVERIFIED_CHECKER" in decision.reasons[-1]


def test_blocked_wins_over_eco_and_keeps_eco_in_human_eco():
    decision = arbitrate(
        Evidence(
            blockers=["爬电距离不足"],
            eco_items=["重布 N1", "移动板框"],
            l1_passed=True,
        )
    )
    assert decision.verdict is Verdict.BLOCKED
    assert decision.reasons == ["爬电距离不足"]
    assert decision.human_eco == ["重布 N1", "移动板框"]
    for item in decision.human_eco:
        assert all(item not in reason for reason in decision.reasons)
    assert all(
        "[HUMAN_ECO]" not in text for text in [*decision.reasons, *decision.human_eco]
    )


def test_eco_alone_holds_for_human():
    decision = arbitrate(
        Evidence(eco_items=["移动板框"], conditionals=["仿真 HOLD"], l1_passed=True)
    )
    assert decision.verdict is Verdict.HOLD_FOR_HUMAN_ECO
    assert decision.reasons == []
    assert decision.human_eco == ["移动板框"]
    assert decision.conditionals == ["仿真 HOLD"]
    assert decision.not_run == []
    assert all("[HUMAN_ECO]" not in item for item in decision.human_eco)


def test_conditional_reports_conditionals():
    decision = arbitrate(
        Evidence(conditionals=["仿真 HOLD", "模型分歧"], l1_passed=True)
    )
    assert decision.verdict is Verdict.CONDITIONAL
    assert decision.reasons == []
    assert decision.human_eco == []
    assert decision.conditionals == ["仿真 HOLD", "模型分歧"]
    assert decision.not_run == []


def test_llm_opinion_cannot_override_red_card():
    # 模型意见只能作为灰区项进入，任何档位都不得将其升为 BLOCKED。
    decision = arbitrate(
        Evidence(blockers=["ERC 报错 1"], conditionals=["模型一致好评/分歧"], l1_passed=True)
    )
    assert decision.verdict is Verdict.BLOCKED
    assert decision.reasons == ["ERC 报错 1"]
    assert decision.human_eco == []
    assert decision.conditionals == ["模型一致好评/分歧"]
    assert decision.not_run == []


def test_missing_l1_pass_is_blocked():
    # 默认 l1_passed=False：未给出 L1 结果不得签发 VERIFIED。
    decision = arbitrate(Evidence())
    assert decision.verdict is Verdict.BLOCKED
    assert any(r.startswith("[L1]") for r in decision.reasons)
    assert decision.human_eco == []


def test_l1_not_pass_blocks_even_with_conditionals():
    decision = arbitrate(Evidence(l1_passed=False, conditionals=["STOCK_UNVERIFIED"]))
    assert decision.verdict is Verdict.BLOCKED
    assert any(r.startswith("[L1]") for r in decision.reasons)
    assert decision.human_eco == []
    assert decision.conditionals == ["STOCK_UNVERIFIED"]


def test_layer_error_is_a_blocker():
    decision = arbitrate(
        Evidence(l1_passed=True, layer_errors=["L2 ngspice 崩溃"], conditionals=["仿真 HOLD"])
    )
    assert decision.verdict is Verdict.BLOCKED
    assert decision.reasons == ["[LAYER_ERROR] L2 ngspice 崩溃"]
    assert decision.human_eco == []
    assert decision.conditionals == ["仿真 HOLD"]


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
    conditionals, not_run = ["c"], ["L2 ngspice 仿真"]
    decision = arbitrate(
        Evidence(
            blockers=blockers,
            eco_items=eco,
            layer_errors=errors,
            conditionals=conditionals,
            not_run=not_run,
            l1_passed=True,
        )
    )
    assert blockers == ["b"] and eco == ["e"] and errors == ["L3 崩溃"]
    assert conditionals == ["c"] and not_run == ["L2 ngspice 仿真"]
    eco.append("mutated")
    conditionals.append("mutated")
    not_run.append("mutated")
    assert decision.human_eco == ["e"]
    assert decision.conditionals == ["c"]
    assert decision.not_run == ["L2 ngspice 仿真"]


def test_not_run_alone_is_conditional():
    decision = arbitrate(
        Evidence(
            min_kill_rate=1.0,
            kill_rate=1.0,
            not_run=["L2 ngspice 仿真", "L5 I²R 估算"],
            l1_passed=True,
        )
    )
    assert decision.verdict is Verdict.CONDITIONAL
    assert decision.reasons == []
    assert decision.human_eco == []
    assert decision.conditionals == []
    assert decision.not_run == ["L2 ngspice 仿真", "L5 I²R 估算"]


def test_not_run_and_conditionals_without_blockers_is_conditional():
    conditionals = ["仿真 HOLD", "模型分歧"]
    not_run = ["L2 ngspice 仿真", "L5 I²R 估算"]
    decision = arbitrate(
        Evidence(
            min_kill_rate=1.0,
            kill_rate=1.0,
            conditionals=conditionals,
            not_run=not_run,
            l1_passed=True,
        )
    )
    assert decision.verdict is Verdict.CONDITIONAL
    assert decision.reasons == []
    assert decision.human_eco == []
    assert decision.conditionals == ["仿真 HOLD", "模型分歧"]
    assert decision.not_run == ["L2 ngspice 仿真", "L5 I²R 估算"]
    assert conditionals == ["仿真 HOLD", "模型分歧"]
    assert not_run == ["L2 ngspice 仿真", "L5 I²R 估算"]


def test_not_run_with_blockers_is_blocked_without_not_run_reasons():
    decision = arbitrate(
        Evidence(
            blockers=["ERC 报错 2"],
            not_run=["L2 ngspice 仿真"],
            l1_passed=True,
        )
    )
    assert decision.verdict is Verdict.BLOCKED
    assert decision.reasons == ["ERC 报错 2"]
    assert decision.human_eco == []
    assert decision.not_run == ["L2 ngspice 仿真"]
    assert all("[NOT_RUN]" not in r for r in decision.reasons)
    assert all("[NOT_RUN]" not in r for r in decision.not_run)


def test_not_run_empty_and_all_passed_is_verified():
    decision = arbitrate(
        Evidence(
            min_kill_rate=1.0,
            kill_rate=1.0,
            not_run=[],
            l1_passed=True,
        )
    )
    assert decision.verdict is Verdict.VERIFIED
    assert decision.reasons == []
    assert decision.human_eco == []
    assert decision.conditionals == []
    assert decision.not_run == []


def test_not_run_with_eco_holds_for_human():
    decision = arbitrate(
        Evidence(
            eco_items=["移动板框 J1"],
            not_run=["L2 ngspice 仿真"],
            l1_passed=True,
        )
    )
    assert decision.verdict is Verdict.HOLD_FOR_HUMAN_ECO
    assert decision.reasons == []
    assert decision.human_eco == ["移动板框 J1"]
    assert decision.not_run == ["L2 ngspice 仿真"]


def test_not_run_with_missing_kill_rate_is_unverified_checker():
    decision = arbitrate(
        Evidence(
            min_kill_rate=1.0,
            kill_rate=None,
            not_run=["L2 ngspice 仿真"],
            l1_passed=True,
        )
    )
    assert decision.verdict is Verdict.UNVERIFIED_CHECKER
    assert len(decision.reasons) == 1
    assert "UNVERIFIED_CHECKER" in decision.reasons[0]
    assert decision.human_eco == []
    assert decision.not_run == ["L2 ngspice 仿真"]
    assert all("[NOT_RUN]" not in r for r in decision.reasons)
    assert all("[NOT_RUN]" not in r for r in decision.not_run)


def test_decision_two_arg_construction_defaults_empty_lists():
    decision = Decision(Verdict.ENV_NOT_READY, ["x"])
    assert decision.verdict is Verdict.ENV_NOT_READY
    assert decision.reasons == ["x"]
    assert decision.human_eco == []
    assert decision.conditionals == []
    assert decision.not_run == []
    assert [f.name for f in dataclasses.fields(Decision)] == [
        "verdict",
        "reasons",
        "human_eco",
        "conditionals",
        "not_run",
    ]


@pytest.mark.parametrize(
    ("evidence", "expected_verdict"),
    [
        pytest.param(
            Evidence(
                env_errors=["doctor 失败"],
                conditionals=["仿真 HOLD", "模型分歧"],
                not_run=["L2 ngspice 仿真", "L5 I²R 估算"],
            ),
            Verdict.ENV_NOT_READY,
            id="env_not_ready",
        ),
        pytest.param(
            Evidence(
                min_kill_rate=1.0,
                kill_rate=0.5,
                blockers=["ERC 报错 1"],
                conditionals=["仿真 HOLD", "模型分歧"],
                not_run=["L2 ngspice 仿真", "L5 I²R 估算"],
                l1_passed=True,
            ),
            Verdict.UNVERIFIED_CHECKER,
            id="unverified_checker",
        ),
        pytest.param(
            Evidence(
                blockers=["ERC 报错 1"],
                conditionals=["仿真 HOLD", "模型分歧"],
                not_run=["L2 ngspice 仿真", "L5 I²R 估算"],
                l1_passed=True,
            ),
            Verdict.BLOCKED,
            id="blocked",
        ),
        pytest.param(
            Evidence(
                eco_items=["移动板框 J1"],
                conditionals=["仿真 HOLD", "模型分歧"],
                not_run=["L2 ngspice 仿真", "L5 I²R 估算"],
                l1_passed=True,
            ),
            Verdict.HOLD_FOR_HUMAN_ECO,
            id="hold_for_human_eco",
        ),
    ],
)
def test_higher_verdicts_preserve_conditionals_and_not_run_outside_reasons(
    evidence: Evidence, expected_verdict: Verdict
):
    decision = arbitrate(evidence)
    assert decision.verdict is expected_verdict
    if expected_verdict is Verdict.HOLD_FOR_HUMAN_ECO:
        assert decision.reasons == []
        assert decision.human_eco == ["移动板框 J1"]
    else:
        assert decision.reasons
        assert decision.human_eco == []
    assert decision.conditionals == ["仿真 HOLD", "模型分歧"]
    assert decision.not_run == ["L2 ngspice 仿真", "L5 I²R 估算"]
    for item in [*decision.human_eco, *decision.conditionals, *decision.not_run]:
        assert all(item not in reason for reason in decision.reasons)
    assert all(
        "[NOT_RUN]" not in text and "[HUMAN_ECO]" not in text
        for text in [
            *decision.reasons,
            *decision.human_eco,
            *decision.conditionals,
            *decision.not_run,
        ]
    )


@pytest.mark.parametrize(
    ("evidence", "expected_verdict", "expected_eco"),
    [
        pytest.param(
            Evidence(
                env_errors=["doctor 失败"],
                eco_items=["移动板框 J1", "重布 N1"],
            ),
            Verdict.ENV_NOT_READY,
            ["移动板框 J1", "重布 N1"],
            id="env_not_ready_preserves_eco",
        ),
        pytest.param(
            Evidence(
                min_kill_rate=1.0,
                kill_rate=0.5,
                blockers=["ERC 报错 1"],
                eco_items=["移动板框 J1", "重布 N1"],
                l1_passed=True,
            ),
            Verdict.UNVERIFIED_CHECKER,
            ["移动板框 J1", "重布 N1"],
            id="unverified_checker_preserves_eco",
        ),
        pytest.param(
            Evidence(
                blockers=["ERC 报错 1"],
                eco_items=["移动板框 J1", "重布 N1"],
                l1_passed=True,
            ),
            Verdict.BLOCKED,
            ["移动板框 J1", "重布 N1"],
            id="blocked_preserves_eco",
        ),
        pytest.param(
            Evidence(
                eco_items=["移动板框 J1", "重布 N1"],
                l1_passed=True,
            ),
            Verdict.HOLD_FOR_HUMAN_ECO,
            ["移动板框 J1", "重布 N1"],
            id="hold_preserves_eco",
        ),
        pytest.param(
            Evidence(
                conditionals=["仿真 HOLD"],
                eco_items=[],
                l1_passed=True,
            ),
            Verdict.CONDITIONAL,
            [],
            id="conditional_empty_eco",
        ),
        pytest.param(
            Evidence(
                eco_items=[],
                l1_passed=True,
            ),
            Verdict.VERIFIED,
            [],
            id="verified_empty_eco",
        ),
    ],
)
def test_human_eco_preserved_verbatim_across_all_verdicts(
    evidence: Evidence,
    expected_verdict: Verdict,
    expected_eco: list[str],
):
    decision = arbitrate(evidence)
    assert decision.verdict is expected_verdict
    assert decision.human_eco == expected_eco
    if expected_verdict in (
        Verdict.HOLD_FOR_HUMAN_ECO,
        Verdict.CONDITIONAL,
        Verdict.VERIFIED,
    ):
        assert decision.reasons == []
    else:
        assert decision.reasons
    for item in decision.human_eco:
        assert all(item not in reason for reason in decision.reasons)
    assert all(
        "[HUMAN_ECO]" not in text for text in [*decision.reasons, *decision.human_eco]
    )


@pytest.mark.parametrize(
    ("conditionals", "not_run"),
    [
        (["仿真 HOLD"], []),
        ([], ["L2 ngspice 仿真"]),
        (["仿真 HOLD"], ["L2 ngspice 仿真"]),
    ],
)
def test_conditional_always_has_empty_reasons(
    conditionals: list[str], not_run: list[str]
):
    decision = arbitrate(
        Evidence(
            conditionals=conditionals,
            not_run=not_run,
            l1_passed=True,
        )
    )
    assert decision.verdict is Verdict.CONDITIONAL
    assert decision.reasons == []
    assert decision.human_eco == []
    assert decision.conditionals == conditionals
    assert decision.not_run == not_run
    assert all(
        "[NOT_RUN]" not in text
        for text in [*decision.conditionals, *decision.not_run]
    )
