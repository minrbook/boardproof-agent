"""L7 模型预测台账测试（模型回复为测试替身，不调用真实模型）。"""

import json

import pytest
from test_verify_with_stub_lceda import install_stub_lceda, make_eprj2, make_raw

from boardproof import l7, llm
from boardproof.cli import main
from boardproof.l2 import L2Result
from boardproof.verdict_arbiter import Verdict
from boardproof.verify import run_verify


def _l2_result() -> L2Result:
    op = {
        "supply": {"net": "5V", "v": 5.0, "i": 0.003},
        "nodes": {"5V": 5.0, "GND": 0.0, "LED_A": 2.0},
        "elements": {
            "C1": {"v": 5.0, "i": 0.0, "p": 0.0, "note": "直流稳态"},
            "R1": {"v": 3.0, "i": 0.003, "p": 0.009},
        },
    }
    return L2Result(
        "PASS",
        [],
        {
            "netlist": "R1 n_5v n_led_a 1000",
            "node_map": {"5V": "n_5v", "GND": "0", "LED_A": "n_led_a"},
            "points": [{"vin_v": 5.0, "op": op}],
        },
    )


@pytest.fixture
def spec(tmp_path):
    path = tmp_path / "spec.yaml"
    path.write_text(
        "l7:\n  tolerance_pct: 10\n  abs_floor_v: 0.05\n  abs_floor_a: 1.0e-4\n",
        encoding="utf-8",
    )
    return path


def _answering(values, concerns=()):
    def ask(label, prompt):
        predictions = [{"id": k, "value": v} for k, v in values[label].items()]
        text = json.dumps({"predictions": predictions, "concerns": list(concerns)})
        return llm.Reply(f"```json\n{text}\n```", label, "stub")

    return ask


def test_questions_skip_supply_ground_and_capacitor():
    questions = l7.build_questions(_l2_result())
    assert [(q["quantity"], q["target"]) for q in questions] == [
        ("voltage", "LED_A"),
        ("current", "R1"),
    ]


def test_prompt_does_not_leak_simulated_values():
    result = _l2_result()
    result.details["points"][0]["op"]["nodes"]["LED_A"] = 1.234567
    prompt = l7.build_prompt(result, l7.build_questions(result))
    assert "1.234567" not in prompt
    assert "simulated" not in prompt


def test_all_match_passes_without_conditionals(spec):
    ask = _answering({"a:m": {"q1": 2.1, "q2": 0.0031}})
    result = l7.run(_l2_result(), spec, ["a:m"], ask)
    assert result.status == "PASS"
    assert result.conditionals == []
    assert {q["consensus"] for q in result.details["questions"]} == {"ALL_MATCH"}


def test_simulation_overrules_model_consensus(spec):
    wrong = {"q1": 3.3, "q2": 0.003}
    result = l7.run(_l2_result(), spec, ["a:m", "b:m"], _answering({"a:m": wrong, "b:m": wrong}))
    assert result.status == "WARN"
    assert result.details["questions"][0]["consensus"] == "ALL_WRONG"
    assert len(result.conditionals) == 2


def test_sign_flip_is_reported_separately(spec):
    # 数值相符、方向相反：不计入不符，单独列出，仍需人工看一眼
    ask = _answering({"a:m": {"q1": 2.0, "q2": -0.003}})
    result = l7.run(_l2_result(), spec, ["a:m"], ask)
    assert result.details["questions"][1]["answers"]["a:m"]["verdict"] == "SIGN_FLIP"
    assert result.details["models"][0]["sign_flipped"] == 1
    assert any("方向相反" in item for item in result.conditionals)
    assert "↔" in l7.render_markdown(result)


def test_split_unanswered_and_concerns(spec):
    ask = _answering({"a:m": {"q1": 2.0}, "b:m": {"q1": 4.0}}, concerns=["缺少反接保护"])
    result = l7.run(_l2_result(), spec, ["a:m", "b:m"], ask)
    first, second = result.details["questions"]
    assert first["consensus"] == "SPLIT"
    assert second["consensus"] == "NO_ANSWER"
    assert any("疑点" in item for item in result.conditionals)


def test_model_failure_is_conditional_only(spec):
    def ask(label, prompt):
        raise llm.ModelError("不可用")

    result = l7.run(_l2_result(), spec, ["a:m"], ask)
    assert result.status == "ERROR"
    assert result.conditionals == ["[L7] a:m 调用或解析失败：不可用"]
    assert "失败" in l7.render_markdown(result)


def test_empty_model_list_is_an_error_not_a_ledger(spec):
    result = l7.run(_l2_result(), spec, [])
    assert result.status == "ERROR"
    assert "未指定模型" in result.conditionals[0]


def test_missing_spec_section(tmp_path):
    path = tmp_path / "spec.yaml"
    path.write_text("l2: {}\n", encoding="utf-8")
    result = l7.run(_l2_result(), path, ["a:m"], _answering({}))
    assert result.status == "ERROR"
    assert "l7" in result.conditionals[0]


@pytest.mark.parametrize("reply", ["没有 JSON", '{"concerns": []}'])
def test_bad_reply_rejected(reply):
    with pytest.raises(ValueError):
        l7.parse_reply(reply)


@pytest.mark.parametrize("spec_text", ["claude", "unknown:m", "bl:"])
def test_bad_model_spec(spec_text):
    with pytest.raises(llm.ModelError):
        llm.ask(spec_text, "x")


def test_review_cli_writes_ledger(tmp_path, spec, monkeypatch, capsys):
    monkeypatch.setattr("boardproof.cli.l2.run", lambda *args: _l2_result())
    netlist = tmp_path / "n.enet"
    netlist.write_text("{}", encoding="utf-8")
    out = tmp_path / "out"
    # 未知通道：模型失败，仍写出台账，退出码 1
    with pytest.raises(SystemExit) as exc:
        main(["review", "--netlist", str(netlist), "--spec", str(spec),
              "--models", "none:m", "--out", str(out)])
    assert exc.value.code == 1
    ledger = json.loads((out / "l7_ledger.json").read_text(encoding="utf-8"))
    assert ledger["models"][0]["status"] == "FAILED"
    assert "不是放行结论" in capsys.readouterr().out


def test_verify_with_failing_model_stays_conditional(tmp_path, monkeypatch):
    install_stub_lceda(tmp_path, monkeypatch, raw=make_raw())

    decision, pack_path = run_verify(
        make_eprj2(tmp_path), tmp_path / "out", models=["none:m"]
    )

    layer = json.loads(pack_path.read_text(encoding="utf-8"))["layers"]["L7"]
    assert decision.verdict is Verdict.CONDITIONAL
    assert decision.reasons == []
    assert any(item.startswith("[L7]") for item in decision.conditionals)
    assert layer["status"] == "ERROR"
    assert layer["required"] is False


def test_prompt_states_sign_convention_by_netlist_order():
    result = _l2_result()
    prompt = l7.build_prompt(result, l7.build_questions(result))
    assert "网表中该元件行的第一个节点流向第二个节点" in prompt
    assert "不要按直觉的电流方向取正" in prompt
