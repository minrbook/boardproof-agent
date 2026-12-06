"""L3 降额层单元测试（不依赖 ngspice，直接以案例 1 实测工作点构造 L2Result）。"""

import copy
import json
import math
from pathlib import Path
from typing import Any

import pytest
import yaml

from boardproof import l3
from boardproof.l2 import L2Result

REPO_CASE1_SPEC = (
    Path(__file__).resolve().parents[1]
    / "cases"
    / "case1_pwr_led"
    / "acceptance_spec.yaml"
)


def make_case1_enet_dict() -> dict[str, Any]:
    """按案例 1 真实 .enet 立创库属性与引脚网络构造网表对象。"""
    return {
        "version": "2.0.0",
        "components": {
            "gge1": {
                "props": {
                    "Designator": "J1",
                    "Operating Temperature": "-40℃~+105℃",
                    "Voltage Rating (Max)": "250V",
                    "Current Rating": "3A",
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
                    "Temperature Coefficient": "X5R",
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
                    "Operating Temperature": "-40℃~+125℃@(Tj)",
                    "standby current": "10mA",
                    "Voltage Dropout": "1.3V@(1A)",
                    "Output Current": "1A",
                    "Output Voltage": "3.3V",
                    "Voltage - Supply": "18V",
                    "Manufacturer Part": "AMS1117-3.3",
                    "Supplier Part": "C2891839",
                },
                "pinInfoMap": {
                    "1": {"name": "GND", "number": "1", "net": "GND"},
                    "2": {"name": "VOUT", "number": "2", "net": "3V3"},
                    "3": {"name": "VIN", "number": "3", "net": "5V"},
                    "4": {"name": "VOUT", "number": "4", "net": "3V3"},
                },
            },
            "gge4": {
                "props": {
                    "Designator": "C2",
                    "Temperature Coefficient": "X5R",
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
                    "Operating Temperature": "-40℃~+85℃",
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
                    "Operating Temperature": "-55℃~+155℃",
                    "Voltage-Supply(Max)": "75V",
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


def make_case1_l2_result() -> L2Result:
    """以案例 1 三组 Vin 工况实测数值构造 L2Result。"""
    point_specs = [
        (4.75, 0.001300156),
        (5.0, 0.001300164),
        (5.25, 0.001300172),
    ]
    points: list[dict[str, Any]] = []
    for vin, d1_i in point_specs:
        d1_v = 2.000006
        r1_v = -1.299994
        r1_i = -0.001299994
        u1_iout = 0.001299994
        points.append(
            {
                "vin_v": vin,
                "op": {
                    "nodes": {
                        "3V3": 3.3,
                        "5V": vin,
                        "GND": 0.0,
                        "LED_A": d1_v,
                    },
                    "elements": {
                        "C1": {"v": vin, "i": 0.0, "p": 0.0},
                        "C2": {"v": 3.3, "i": 0.0, "p": 0.0},
                        "D1": {"v": d1_v, "i": d1_i, "p": d1_v * d1_i},
                        "R1": {"v": r1_v, "i": r1_i, "p": abs(r1_v * r1_i)},
                        "U1": {
                            "v_in": vin,
                            "v_out": 3.3,
                            "i_out": u1_iout,
                            "i_in": u1_iout,
                            "p": (vin - 3.3) * u1_iout,
                        },
                    },
                    "supply": {"net": "5V", "v": vin, "i": 0.00129999},
                },
            }
        )

    models = [
        {"designator": "C1", "kind": "builtin_c", "params": {"value_raw": "10uF", "value": 1e-5}},
        {"designator": "C2", "kind": "builtin_c", "params": {"value_raw": "10uF", "value": 1e-5}},
        {"designator": "D1", "kind": "diode_vf", "params": {"vf_v": 2.0}},
        {"designator": "J1", "kind": "port", "params": {}},
        {"designator": "R1", "kind": "builtin_r", "params": {"value_raw": "1kΩ", "value": 1000.0}},
        {"designator": "U1", "kind": "ideal_ldo", "params": {"vset_v": 3.3, "vdropout_v": 1.3}},
    ]
    return L2Result(status="PASS", reasons=[], details={"models": models, "points": points})


def write_case1_spec(tmp_path: Path, mutate=None) -> Path:
    """将案例 1 的 acceptance_spec.yaml 写入 tmp_path，可选对解析后的字典做原地修改。"""
    spec_text = REPO_CASE1_SPEC.read_text(encoding="utf-8")
    spec_path = tmp_path / "acceptance_spec.yaml"
    if mutate is None:
        spec_path.write_text(spec_text, encoding="utf-8")
        return spec_path
    doc = yaml.safe_load(spec_text)
    # 解除 C1/C2 共享字典引用，避免修改一处误改另一处
    doc = copy.deepcopy(doc)
    mutate(doc)
    spec_path.write_text(
        yaml.safe_dump(doc, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return spec_path


def find_row(result: l3.L3Result, designator: str, item: str) -> dict[str, Any]:
    matches = [
        r
        for r in result.details["rows"]
        if r["designator"] == designator and r["item"] == item
    ]
    assert len(matches) == 1, f"期望找到唯一行 ({designator}, {item})，实际 {len(matches)} 条"
    return matches[0]


def test_case1_desktop_warn_d1_unchecked_and_values(tmp_path: Path):
    enet_text = json.dumps(make_case1_enet_dict(), ensure_ascii=False)
    spec_path = write_case1_spec(tmp_path)
    l2_res = make_case1_l2_result()

    res = l3.run(enet_text, spec_path, l2_res)

    assert res.status == "WARN"
    assert res.reasons == []
    assert len(res.conditionals) == 1
    assert res.conditionals[0].startswith("[L3] ")
    assert "D1 结温未检" in res.conditionals[0]
    assert "tj_max_c" in res.conditionals[0] and "theta_ja_c_per_w" in res.conditionals[0]

    r1_pwr = find_row(res, "R1", "power")
    assert r1_pwr["status"] == "PASS"
    assert r1_pwr["ratio_to_rated"] == pytest.approx(0.0169, rel=1e-2)

    u1_tj = find_row(res, "U1", "junction_temperature")
    expected_u1_tj = 40.0 + (1.95 * 0.001299994 + 5.25 * 0.01) * 120.0
    assert u1_tj["status"] == "PASS"
    assert u1_tj["stress"] == pytest.approx(expected_u1_tj, rel=1e-4)
    assert u1_tj["stress"] == pytest.approx(46.6, abs=0.1)
    assert "pd_w" in u1_tj and "Iq_max" in u1_tj["note"]

    c1_v = find_row(res, "C1", "voltage")
    assert c1_v["rated"] == 25.0
    assert res.details["ratings"]["C1"]["voltage_v"]["from"] == "lcsc_attr"

    c1_amb = find_row(res, "C1", "ambient")
    assert c1_amb["rated"] == 85.0
    assert res.details["ratings"]["C1"]["temp_max_c"]["from"] == "spec"

    j1_v = find_row(res, "J1", "voltage")
    assert j1_v["derated_limit"] == 125.0
    assert j1_v["rated"] == 250.0

    j1_i = find_row(res, "J1", "current")
    assert j1_i["stress"] == pytest.approx(0.0013, rel=1e-2)
    assert j1_i["rated"] == 3.0
    assert res.details["ratings"]["J1"]["current_a"]["from"] == "lcsc_attr"

    d1_if = find_row(res, "D1", "forward_current")
    assert d1_if["rated"] == pytest.approx(0.02)
    assert res.details["ratings"]["D1"]["if_max_a"]["from"] == "lcsc_attr"
    assert any(
        "D1" in note and "if_max_a" in note and "20mA" in note and "不一致" in note
        for note in res.details["rating_notes"]
    )
    assert res.details["profile"]["name"] == "desktop"
    assert res.details["stress_source"] == "L2 .op（各工况点取最差值）"


def test_pure_pass_with_fictional_d1_thermal_ratings(tmp_path: Path):
    enet_text = json.dumps(make_case1_enet_dict(), ensure_ascii=False)

    def add_fictional_d1_thermal(doc: dict[str, Any]) -> None:
        # 测试用虚构值：仅用于覆盖全项 PASS（无未检项）路径，非 KT-0603R 手册真实参数
        d1_ratings = doc["l3"]["parts"]["D1"]["ratings"]
        d1_ratings["tj_max_c"] = {
            "value": 125,
            "source": {"document": "测试虚构值", "location": "仅覆盖 PASS 路径"},
        }
        d1_ratings["theta_ja_c_per_w"] = {
            "value": 200,
            "source": {"document": "测试虚构值", "location": "仅覆盖 PASS 路径"},
        }

    spec_path = write_case1_spec(tmp_path, mutate=add_fictional_d1_thermal)
    res = l3.run(enet_text, spec_path, make_case1_l2_result())

    assert res.status == "PASS"
    assert res.reasons == []
    assert res.conditionals == []
    assert res.details["unchecked"] == []
    d1_tj = find_row(res, "D1", "junction_temperature")
    assert d1_tj["status"] == "PASS"
    assert d1_tj["derated_limit"] == pytest.approx(85.0)


def test_desktop_gray_zone_r1_power(tmp_path: Path):
    enet_text = json.dumps(make_case1_enet_dict(), ensure_ascii=False)
    spec_path = write_case1_spec(tmp_path)
    l2_res = make_case1_l2_result()
    # 将 R1 工作点功耗改为 0.08 W（1kΩ 对应 v≈-8.944 V，i≈-8.944 mA），处于降额限 0.06 W 与额定 0.1 W 之间
    p_w = 0.08
    v_r = -math.sqrt(p_w * 1000.0)
    i_r = v_r / 1000.0
    l2_res.details["points"][-1]["op"]["elements"]["R1"] = {"v": v_r, "i": i_r, "p": p_w}

    res = l3.run(enet_text, spec_path, l2_res)

    assert res.status == "WARN"
    assert res.reasons == []
    r1_pwr = find_row(res, "R1", "power")
    assert r1_pwr["status"] == "GRAY"
    assert any(
        "R1" in c and "power" in c and "超过降额限" in c and "但未超过额定" in c
        for c in res.conditionals
    )


def test_over_rated_blocks_c1_voltage(tmp_path: Path):
    enet_text = json.dumps(make_case1_enet_dict(), ensure_ascii=False)
    spec_path = write_case1_spec(tmp_path)
    l2_res = make_case1_l2_result()
    l2_res.details["points"][-1]["op"]["elements"]["C1"]["v"] = 30.0

    res = l3.run(enet_text, spec_path, l2_res)

    assert res.status == "FAIL"
    c1_v = find_row(res, "C1", "voltage")
    assert c1_v["status"] == "OVER_RATED"
    assert any("C1" in r and "voltage" in r and "超过额定" in r for r in res.reasons)


def test_missing_rating_in_enet_and_spec_is_error(tmp_path: Path):
    enet = make_case1_enet_dict()
    enet["components"]["gge6"]["props"].pop("Power(Watts)")
    enet_text = json.dumps(enet, ensure_ascii=False)

    def drop_r1_power(doc: dict[str, Any]) -> None:
        doc["l3"]["parts"]["R1"]["ratings"].pop("power_w")

    spec_path = write_case1_spec(tmp_path, mutate=drop_r1_power)
    res = l3.run(enet_text, spec_path, make_case1_l2_result())

    assert res.status == "ERROR"
    assert any("缺少额定值 power_w" in r for r in res.reasons)


def test_fallback_to_spec_when_lcsc_attr_missing(tmp_path: Path):
    enet = make_case1_enet_dict()
    enet["components"]["gge6"]["props"].pop("Power(Watts)")
    enet_text = json.dumps(enet, ensure_ascii=False)
    spec_path = write_case1_spec(tmp_path)

    res = l3.run(enet_text, spec_path, make_case1_l2_result())

    assert res.status == "WARN"
    assert res.details["ratings"]["R1"]["power_w"]["from"] == "spec"
    assert res.details["ratings"]["R1"]["power_w"]["value"] == pytest.approx(0.1)


def test_strict_profile_case1_hard_condition_and_desktop_skipped_rules(tmp_path: Path):
    enet_text = json.dumps(make_case1_enet_dict(), ensure_ascii=False)
    spec_path = write_case1_spec(tmp_path)
    l2_res = make_case1_l2_result()

    strict_res = l3.run(enet_text, spec_path, l2_res, profile_path=l3.profile_path("strict"))
    assert strict_res.status == "FAIL"
    assert any("C1" in r and "100V" in r for r in strict_res.reasons)
    assert any("C2" in r and "100V" in r for r in strict_res.reasons)
    assert any("J1" in c and "触点电流未检" in c for c in strict_res.conditionals)
    assert any(
        u["designator"] == "J1" and u["item"] == "current"
        for u in strict_res.details["unchecked"]
    )

    desktop_res = l3.run(enet_text, spec_path, l2_res)
    assert desktop_res.status == "WARN"
    assert all("100V" not in r for r in desktop_res.reasons)
    assert all("100V" not in c for c in desktop_res.conditionals)
    assert any(
        s["rule"] == "low_voltage_min_rating" and s.get("desktop_choice")
        for s in desktop_res.details["skipped_rules"]
    )


def test_strict_profile_blocks_gray_zone_r1_power(tmp_path: Path):
    enet_text = json.dumps(make_case1_enet_dict(), ensure_ascii=False)
    spec_path = write_case1_spec(tmp_path)
    l2_res = make_case1_l2_result()
    p_w = 0.08
    v_r = -math.sqrt(p_w * 1000.0)
    i_r = v_r / 1000.0
    l2_res.details["points"][-1]["op"]["elements"]["R1"] = {"v": v_r, "i": i_r, "p": p_w}

    res = l3.run(enet_text, spec_path, l2_res, profile_path=l3.profile_path("strict"))

    assert res.status == "FAIL"
    r1_pwr = find_row(res, "R1", "power")
    assert r1_pwr["status"] == "OVER_DERATED"
    assert any(
        "R1" in r and "power" in r and "超过降额限" in r and "profile=strict" in r
        for r in res.reasons
    )


def test_precondition_errors(tmp_path: Path):
    enet_text = json.dumps(make_case1_enet_dict(), ensure_ascii=False)
    spec_path = write_case1_spec(tmp_path)

    # 1. 上游 L2 ERROR
    l2_err = L2Result(status="ERROR", reasons=["[L2] 仿真失败"], details={})
    res_l2_err = l3.run(enet_text, spec_path, l2_err)
    assert res_l2_err.status == "ERROR"
    assert any("上游 L2 未产出完整工作点" in r for r in res_l2_err.reasons)

    # 2. 缺类别映射
    spec_missing_cat = write_case1_spec(
        tmp_path / "no_cat",
        mutate=lambda doc: doc["l3"]["parts"].pop("R1"),
    ) if False else None
    (tmp_path / "no_cat").mkdir()
    spec_missing_cat = write_case1_spec(
        tmp_path / "no_cat",
        mutate=lambda doc: doc["l3"]["parts"].pop("R1"),
    )
    res_no_cat = l3.run(enet_text, spec_missing_cat, make_case1_l2_result())
    assert res_no_cat.status == "ERROR"
    assert any("R1" in r and "缺少降额类别映射" in r for r in res_no_cat.reasons)

    # 3. spec 无 l3 段
    (tmp_path / "no_l3").mkdir()
    spec_no_l3 = write_case1_spec(
        tmp_path / "no_l3",
        mutate=lambda doc: doc.pop("l3"),
    )
    res_no_l3 = l3.run(enet_text, spec_no_l3, make_case1_l2_result())
    assert res_no_l3.status == "ERROR"
    assert any("缺少 l3 段" in r for r in res_no_l3.reasons)


def test_profiles_source_completeness_and_desktop_choices():
    def _walk_dicts(node: Any, path: str = ""):
        if isinstance(node, dict):
            yield path, node
            for k, v in node.items():
                sub = f"{path}.{k}" if path else str(k)
                yield from _walk_dicts(v, sub)
        elif isinstance(node, list):
            for idx, item in enumerate(node):
                yield from _walk_dicts(item, f"{path}[{idx}]")

    for name in ("desktop", "strict"):
        p = l3.profile_path(name)
        assert p.is_file(), f"缺少 profile 文件：{p}"
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
        assert isinstance(data, dict)
        assert data["name"] == name

        checked_count = 0
        for path, obj in _walk_dicts(data):
            # l5 段为 L5 预警门限、fix_plan 段为修复白名单（均非 NASA 出处），不在本测试范围
            if path in ("l5", "fix_plan") or path.startswith(("l5.", "fix_plan.")):
                continue
            if any(k in obj for k in ("factor", "value", "t1_c")):
                checked_count += 1
                src = obj.get("source")
                assert isinstance(src, dict), f"{name}:{path} 缺少 source"
                assert isinstance(src.get("document"), str) and src["document"].strip(), (
                    f"{name}:{path} 缺少 source.document"
                )
                assert isinstance(src.get("table"), str) and src["table"].strip(), (
                    f"{name}:{path} 缺少 source.table"
                )
                pdf_page = src.get("pdf_page")
                assert isinstance(pdf_page, int) and not isinstance(pdf_page, bool), (
                    f"{name}:{path} 的 source.pdf_page 必须为整数"
                )
        assert checked_count > 0

        if name == "strict":
            for path, obj in _walk_dicts(data):
                assert "desktop_choice" not in obj, f"strict 不应含 desktop_choice：{path}"

    desktop = yaml.safe_load(l3.profile_path("desktop").read_text(encoding="utf-8"))
    deviation_entries = {
        "boundary": desktop["boundary_note"],
        "ambient_c": desktop["ambient_c"],
        "capacitor.low_voltage_min_rating": desktop["capacitor"]["low_voltage_min_rating"],
        "led": desktop["led"],
        "linear_regulator.input_voltage": desktop["linear_regulator"]["input_voltage"],
        "connector.voltage": desktop["connector"]["voltage"],
        "connector.current": desktop["connector"]["current"],
    }
    for label, entry in deviation_entries.items():
        choice = entry.get("desktop_choice")
        assert isinstance(choice, str) and choice.strip(), (
            f"desktop 偏离项 {label} 缺少非空 desktop_choice"
        )
