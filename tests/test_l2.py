"""L2 ngspice 批处理仿真层测试（真实调用本机 ngspice，不依赖 lceda-pro）。"""

import copy
import json
from pathlib import Path
import subprocess
from typing import Any

import pytest
import yaml

from boardproof import l2

# 案例 1 实测精简 .enet 网表
CASE1_ENET: dict[str, Any] = {
    "version": "2.0.0",
    "components": {
        "gge1": {
            "props": {
                "Designator": "J1",
                "Name": "={Manufacturer Part}",
                "Manufacturer Part": "PZ254V-11-02P",
                "Supplier Part": "C492401",
            },
            "pinInfoMap": {
                "1": {"name": "1", "number": "1", "net": "5V"},
                "2": {"name": "2", "number": "2", "net": "GND"},
            },
        },
        "gge2": {
            "props": {
                "Designator": "C1",
                "Name": "={Value}",
                "Voltage Rating": "25V",
                "Value": "10uF",
                "Manufacturer Part": "CL21A106KAYNNNE",
                "Supplier Part": "C15850",
            },
            "pinInfoMap": {
                "1": {"name": "1", "number": "1", "net": "5V"},
                "2": {"name": "2", "number": "2", "net": "GND"},
            },
        },
        "gge3": {
            "props": {
                "Designator": "U1",
                "Name": "={Manufacturer Part}",
                "Voltage Dropout": "1.3V@(1A)",
                "Output Voltage": "3.3V",
                "Manufacturer Part": "AMS1117-3.3",
                "Supplier Part": "C2891839",
            },
            "pinInfoMap": {
                "1": {"name": "ADJ(GND)", "number": "1", "net": "GND"},
                "2": {"name": "VOUT", "number": "2", "net": "3V3"},
                "3": {"name": "VIN", "number": "3", "net": "5V"},
                "4": {"name": "VOUT", "number": "4", "net": "3V3"},
            },
        },
        "gge4": {
            "props": {
                "Designator": "C2",
                "Name": "={Value}",
                "Voltage Rating": "25V",
                "Value": "10uF",
                "Manufacturer Part": "CL21A106KAYNNNE",
                "Supplier Part": "C15850",
            },
            "pinInfoMap": {
                "1": {"name": "1", "number": "1", "net": "3V3"},
                "2": {"name": "2", "number": "2", "net": "GND"},
            },
        },
        "gge5": {
            "props": {
                "Designator": "D1",
                "Name": "={Manufacturer Part}",
                "Forward Current": "20mA",
                "Power(Watts)": "40mW",
                "Voltage - Forward(Vf)": "1.8V~2.4V",
                "Manufacturer Part": "KT-0603R",
                "Supplier Part": "C2286",
            },
            "pinInfoMap": {
                "1": {"name": "A", "number": "1", "net": "LED_A"},
                "2": {"name": "K", "number": "2", "net": "GND"},
            },
        },
        "gge6": {
            "props": {
                "Designator": "R1",
                "Name": "={Value}",
                "Power(Watts)": "100mW",
                "Value": "1kΩ",
                "Manufacturer Part": "0603WAF1001T5E",
                "Supplier Part": "C21190",
            },
            "pinInfoMap": {
                "1": {"name": "1", "number": "1", "net": "LED_A"},
                "2": {"name": "2", "number": "2", "net": "3V3"},
            },
        },
    },
}

CASE1_SPEC_YAML = """
schema_version: 1
l2:
  supply:
    net: 5V
    ground_net: GND
    vin_points_v: [4.75, 5.0, 5.25]
  tran:
    step_s: 1.0e-6
    stop_s: 1.0e-3
    note: 瞬态从 .op 工作点起跑，不含上电过程
  ngspice_timeout_s: 60
  assertions:
    - id: V_3V3
      net: 3V3
      nominal_v: 3.3
      tolerance_pct: 5
      source: 用户设定
  models:
    J1:
      kind: port
      note: 输入连接器，仿真中由 supply 理想直流电压源代替
    U1:
      kind: ideal_ldo
      pins: {in: "3", out: ["2", "4"], gnd: "1"}
      vset_v: 3.3
      vdropout_v: 1.3
      ideal: true
      note: 理想行为级 LDO（自写），输出 = min(Vset, Vin − Vdropout)
      source:
        document: AMS1117 数据手册
        value: 1.3V
    D1:
      kind: diode_vf
      pins: {anode: "1", cathode: "2"}
      vf_v: 2.0
      at_current_a: 1.3e-3
      n: 2
      generic: true
      note: 通用二极管模型，参数为通用/理想设定，不引用厂商数据
""".lstrip()


def _write_spec(tmp_path: Path, data: dict[str, Any] | str = CASE1_SPEC_YAML) -> Path:
    spec_path = tmp_path / "acceptance_spec.yaml"
    if isinstance(data, str):
        spec_path.write_text(data, encoding="utf-8")
    else:
        spec_path.write_text(
            yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
    return spec_path


def _case1_spec_dict() -> dict[str, Any]:
    return yaml.safe_load(CASE1_SPEC_YAML)


def test_l2_case1_pass_with_real_ngspice(tmp_path: Path):
    spec_path = _write_spec(tmp_path)
    enet_text = json.dumps(CASE1_ENET, ensure_ascii=False)

    res = l2.run(enet_text, spec_path)

    assert res.status == "PASS"
    assert res.reasons == []
    assert res.details["spec_path"] == str(spec_path)
    assert isinstance(res.details["spec_sha256"], str)
    assert len(res.details["spec_sha256"]) == 64
    assert res.details["ngspice_version"] is not None
    assert "ngspice" in res.details["ngspice_version"].lower()
    assert res.details["note"] == "瞬态从 .op 工作点起跑，不含上电过程"

    netlist = res.details["netlist"]
    assert isinstance(netlist, str)
    assert ".subckt IDEAL_LDO" in netlist
    assert ".model DLED_D1" in netlist
    assert "VIN " not in netlist
    assert ".control" not in netlist

    assert res.details["node_map"] == {
        "3V3": "n_3v3",
        "5V": "n_5v",
        "GND": "0",
        "LED_A": "n_led_a",
    }
    models_by_desig = {item["designator"]: item for item in res.details["models"]}
    assert set(models_by_desig.keys()) == {"J1", "C1", "U1", "C2", "D1", "R1"}
    assert models_by_desig["R1"]["kind"] == "builtin_r"
    assert models_by_desig["C1"]["kind"] == "builtin_c"
    assert models_by_desig["U1"]["ideal"] is True
    assert models_by_desig["D1"]["generic"] is True

    points = res.details["points"]
    assert [pt["vin_v"] for pt in points] == [4.75, 5.0, 5.25]
    for pt in points:
        assert len(pt["assertions"]) == 1
        a = pt["assertions"][0]
        assert a["id"] == "V_3V3"
        assert a["pass"] is True
        assert a["op_v"] == pytest.approx(3.3, abs=1e-4)
        assert a["low_v"] <= a["tran_min_v"] <= a["high_v"]
        assert a["low_v"] <= a["tran_max_v"] <= a["high_v"]
        assert pt["tran"]["V_3V3"]["min_v"] == a["tran_min_v"]
        assert pt["tran"]["V_3V3"]["max_v"] == a["tran_max_v"]

        elements = pt["op"]["elements"]
        assert set(elements.keys()) == {"R1", "C1", "C2", "D1", "U1"}
        assert "J1" not in elements
        assert abs(elements["D1"]["i"] - 1.3e-3) / 1.3e-3 < 0.01
        assert elements["D1"]["v"] == pytest.approx(2.0, abs=0.02)
        assert elements["D1"]["p"] == pytest.approx(
            elements["D1"]["v"] * elements["D1"]["i"], rel=1e-6
        )
        assert elements["C1"]["i"] == 0.0
        assert elements["C1"]["p"] == 0.0
        assert elements["C2"]["i"] == 0.0
        assert elements["C2"]["p"] == 0.0
        assert elements["R1"]["p"] > 0
        assert elements["U1"]["v_in"] == pytest.approx(pt["vin_v"], abs=1e-4)
        assert elements["U1"]["v_out"] == pytest.approx(3.3, abs=1e-4)
        assert elements["U1"]["i_in"] == elements["U1"]["i_out"]
        assert elements["U1"]["i_out"] == pytest.approx(1.3e-3, rel=0.01)
        supply = pt["op"]["supply"]
        assert supply["net"] == "5V"
        assert supply["v"] == pt["vin_v"]
        assert supply["i"] == pytest.approx(1.3e-3, rel=0.01)


def test_l2_dropout_out_of_tolerance_fails(tmp_path: Path):
    spec = _case1_spec_dict()
    spec["l2"]["models"]["U1"]["vdropout_v"] = 2.0
    spec_path = _write_spec(tmp_path, spec)

    res = l2.run(json.dumps(CASE1_ENET, ensure_ascii=False), spec_path)

    assert res.status == "FAIL"
    assert res.reasons
    assert all(r.startswith("[L2] ") for r in res.reasons)
    assert any("Vin=4.75" in r for r in res.reasons)
    pt_475 = res.details["points"][0]
    assert pt_475["vin_v"] == 4.75
    assert pt_475["assertions"][0]["pass"] is False
    assert pt_475["assertions"][0]["op_v"] == pytest.approx(2.75, abs=1e-4)


def test_l2_missing_meas_output_is_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    spec_path = _write_spec(tmp_path)
    real_run = l2._run_ngspice

    def strip_meas(deck_text: str, timeout_s: float) -> tuple[int, str]:
        code, out = real_run(deck_text, timeout_s)
        filtered = "\n".join(
            line
            for line in out.splitlines()
            if "v_3v3_min" not in line.lower() and "v_3v3_max" not in line.lower()
        )
        return code, filtered

    monkeypatch.setattr(l2, "_run_ngspice", strip_meas)
    res = l2.run(json.dumps(CASE1_ENET, ensure_ascii=False), spec_path)

    assert res.status == "ERROR"
    assert res.reasons
    assert all(r.startswith("[L2] ") for r in res.reasons)
    assert any("v_3v3_min" in r for r in res.reasons)
    assert "log_tail" in res.details["points"][0]


@pytest.mark.parametrize("missing_mode", ["none", "not_exist"])
def test_l2_missing_spec_is_error(tmp_path: Path, missing_mode: str):
    spec_path = None if missing_mode == "none" else tmp_path / "no_such_spec.yaml"
    res = l2.run(json.dumps(CASE1_ENET, ensure_ascii=False), spec_path)

    assert res.status == "ERROR"
    assert res.reasons
    assert all(r.startswith("[L2] ") for r in res.reasons)
    assert any("缺少 acceptance_spec" in r for r in res.reasons)


def test_l2_missing_model_mapping_is_error(tmp_path: Path):
    spec = _case1_spec_dict()
    del spec["l2"]["models"]["U1"]
    spec_path = _write_spec(tmp_path, spec)

    res = l2.run(json.dumps(CASE1_ENET, ensure_ascii=False), spec_path)

    assert res.status == "ERROR"
    assert res.reasons
    assert all(r.startswith("[L2] ") for r in res.reasons)
    assert any("U1" in r and "缺少模型映射" in r for r in res.reasons)


def test_l2_ngspice_timeout_is_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    spec_path = _write_spec(tmp_path)

    def raise_timeout(deck_text: str, timeout_s: float) -> tuple[int, str]:
        raise subprocess.TimeoutExpired(
            cmd=["ngspice", "-b", "deck.cir"],
            timeout=timeout_s,
            output="partial ngspice log",
        )

    monkeypatch.setattr(l2, "_run_ngspice", raise_timeout)
    res = l2.run(json.dumps(CASE1_ENET, ensure_ascii=False), spec_path)

    assert res.status == "ERROR"
    assert res.reasons
    assert all(r.startswith("[L2] ") for r in res.reasons)
    assert any("超时" in r for r in res.reasons)
    assert res.details["points"][0]["log_tail"] == "partial ngspice log"


@pytest.mark.parametrize(
    "fatal_line",
    [
        "doAnalyses: TRAN:  Timestep too small; time = 1.2e-05",
        "Warning: singular matrix: check nodes n_3v3",
        "Error: circuit failed to converge",
    ],
)
def test_l2_non_convergence_log_is_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fatal_line: str
):
    spec_path = _write_spec(tmp_path)
    monkeypatch.setattr(
        l2,
        "_run_ngspice",
        lambda deck_text, timeout_s: (0, f"Circuit: test\n{fatal_line}\n"),
    )

    res = l2.run(json.dumps(CASE1_ENET, ensure_ascii=False), spec_path)

    assert res.status == "ERROR"
    assert res.reasons
    assert all(r.startswith("[L2] ") for r in res.reasons)
    assert any(fatal_line in r for r in res.reasons)
    assert fatal_line in res.details["points"][0]["log_tail"]


def test_l2_unparseable_passive_value_is_error(tmp_path: Path):
    spec_path = _write_spec(tmp_path)
    bad_enet = copy.deepcopy(CASE1_ENET)
    bad_enet["components"]["gge6"]["props"]["Value"] = "TBD"

    res = l2.run(json.dumps(bad_enet, ensure_ascii=False), spec_path)

    assert res.status == "ERROR"
    assert res.reasons
    assert all(r.startswith("[L2] ") for r in res.reasons)
    assert any("R1" in r and "Value" in r for r in res.reasons)


@pytest.mark.parametrize("assertions_val", [None, []])
def test_l2_spec_missing_assertions_is_error(
    tmp_path: Path, assertions_val: Any
):
    spec = _case1_spec_dict()
    if assertions_val is None:
        del spec["l2"]["assertions"]
    else:
        spec["l2"]["assertions"] = assertions_val
    spec_path = _write_spec(tmp_path, spec)

    res = l2.run(json.dumps(CASE1_ENET, ensure_ascii=False), spec_path)

    assert res.status == "ERROR"
    assert res.reasons
    assert all(r.startswith("[L2] ") for r in res.reasons)
    assert any("assertions" in r for r in res.reasons)


def test_l2_ldo_out_pins_different_nets_is_error(tmp_path: Path):
    spec_path = _write_spec(tmp_path)
    bad_enet = copy.deepcopy(CASE1_ENET)
    bad_enet["components"]["gge3"]["pinInfoMap"]["4"]["net"] = "OTHER_NET"

    res = l2.run(json.dumps(bad_enet, ensure_ascii=False), spec_path)

    assert res.status == "ERROR"
    assert res.reasons
    assert any("U1" in r and "同一网络" in r for r in res.reasons)


def test_l2_enet_errors_non_empty_is_error(tmp_path: Path):
    spec_path = _write_spec(tmp_path)
    res = l2.run(None, spec_path, enet_errors=["导出网表超时"])

    assert res.status == "ERROR"
    assert res.reasons
    assert any("导出网表超时" in r for r in res.reasons)
