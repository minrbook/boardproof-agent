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
        "R1" in c
        and "power" in c
        and "超过降额限" in c
        and "但未超过额定" in c
        and "是降额限的 1.3 倍" in c
        and "额定应力比 0.80" in c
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
    assert any(
        "C1" in r and "voltage" in r and "超过额定" in r and "是额定的 1.2 倍" in r
        for r in res.reasons
    )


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
        "R1" in r
        and "power" in r
        and "超过降额限" in r
        and "是降额限的 1.3 倍" in r
        and "profile=strict" in r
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
            if any(k in obj for k in ("factor", "factor_t", "value", "t1_c")):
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


def _make_relay_board_fixture() -> tuple[dict[str, Any], dict[str, Any], L2Result]:
    """构造含二极管 D2（diode）、继电器 K1（relay）与隔离负载连接器 J2（connector + operating）的 L3 测试夹具。"""
    enet = {
        "version": "2.0.0",
        "components": {
            "gge_d2": {
                "props": {
                    "Designator": "D2",
                    # 故意放立创库属性以验证 diode 只读 spec（立创库属性名为 None）
                    "Forward Current": "999A",
                },
                "pinInfoMap": {
                    "1": {"name": "A", "number": "1", "net": "GND"},
                    "2": {"name": "K", "number": "2", "net": "5V"},
                },
            },
            "gge_k1": {
                "props": {"Designator": "K1"},
                "pinInfoMap": {
                    "1": {"name": "COIL+", "number": "1", "net": "5V"},
                    "2": {"name": "COIL-", "number": "2", "net": "GND"},
                    "3": {"name": "COM", "number": "3", "net": "HV_COM"},
                    "4": {"name": "NO", "number": "4", "net": "HV_NO"},
                },
            },
            "gge_j2": {
                "props": {
                    "Designator": "J2",
                    "Operating Temperature": "-40℃~+105℃",
                    "Voltage Rating (Max)": "250V",
                    "Current Rating": "10A",
                },
                "pinInfoMap": {
                    "1": {"name": "1", "number": "1", "net": "HV_COM"},
                    "2": {"name": "2", "number": "2", "net": "HV_NO"},
                },
            },
        },
    }
    spec = {
        "schema_version": 1,
        "l3": {
            "parts": {
                "D2": {
                    "category": "diode",
                    "ratings": {
                        "vr_max_v": {"value": 100, "source": "测试用示例值"},
                        "if_max_a": {"value": 0.2, "source": "测试用示例值"},
                        "pd_max_w": {"value": 0.5, "source": "测试用示例值"},
                        "tj_max_c": {"value": 150, "source": "测试用示例值"},
                        "theta_ja_c_per_w": {"value": 250, "source": "测试用示例值"},
                    },
                },
                "K1": {
                    "category": "relay",
                    "ratings": {
                        "contact_current_a": {"value": 10, "source": "测试用示例值"},
                        "contact_voltage_dc_v": {"value": 30, "source": "测试用示例值"},
                        "coil_voltage_max_v": {"value": 6.5, "source": "测试用示例值"},
                    },
                    "operating": {
                        "contact_current_a": {
                            "value": 3.0,
                            "source": "测试用示例值（3A 阻性负载）",
                        },
                        "contact_voltage_v": {
                            "value": 24.0,
                            "source": "测试用示例值（24V DC 负载）",
                        },
                    },
                },
                "J2": {
                    "category": "connector",
                    "ratings": {
                        "current_a": {"value": 10, "source": "测试用示例值"},
                        "voltage_working_v": {"value": 250, "source": "测试用示例值"},
                        "dwv_v": {"value": 500, "source": "测试用示例值"},
                        "temp_max_c": {"value": 105, "source": "测试用示例值"},
                    },
                    "operating": {
                        "voltage_v": {
                            "value": 24.0,
                            "source": "测试用示例值（24V DC 负载）",
                        },
                        "current_a": {
                            "value": 3.0,
                            "source": "测试用示例值（3A 阻性负载）",
                        },
                    },
                },
            }
        },
    }
    points = [
        {
            "vin_v": vin,
            "op": {
                # 注意 HV_COM / HV_NO 不在 L2 nodes 中
                "nodes": {"5V": vin, "GND": 0.0},
                "elements": {
                    "D2": {"v": -vin, "i": -1e-12, "p": vin * 1e-12},
                    "K1": {
                        "v": vin,
                        "i": vin / 125.0,
                        "p": vin * vin / 125.0,
                        "kind": "relay_coil",
                    },
                },
                "supply": {"net": "5V", "v": vin, "i": vin / 125.0},
            },
        }
        for vin in (4.75, 5.0, 5.25)
    ]
    l2_res = L2Result(
        status="PASS",
        reasons=[],
        details={
            "models": [
                {"designator": "D2", "kind": "diode_vf", "params": {}},
                {"designator": "K1", "kind": "relay_coil", "params": {"coil_resistance_ohm": 125.0}},
                {"designator": "J2", "kind": "port", "params": {}},
            ],
            "points": points,
        },
    )
    return enet, spec, l2_res


def _write_spec_doc(tmp_path: Path, doc: dict[str, Any], name: str = "spec.yaml") -> Path:
    path = tmp_path / name
    path.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path


def test_l3_diode_relay_and_connector_operating_pass_with_surge_unchecked(tmp_path: Path):
    """验证 diode、relay、connector operating 正常判定，以及 diode.surge_current 未检灰区行。"""
    enet, spec, l2_res = _make_relay_board_fixture()
    spec_path = _write_spec_doc(tmp_path, spec)

    res = l3.run(json.dumps(enet, ensure_ascii=False), spec_path, l2_res)

    assert res.status == "WARN"
    assert res.reasons == []
    # 仅 D2 surge_current 为未检灰区项
    expected_surge_msg = (
        "[L3] D2 浪涌/续流电流未检：L2 只做稳态工作点，不仿真开关瞬态"
        "（NASA S1 Table 4 Surge Current 0.50）"
    )
    assert res.conditionals == [expected_surge_msg]
    assert any(
        u["designator"] == "D2" and u["item"] == "surge_current" and u["reason"] == expected_surge_msg
        for u in res.details["unchecked"]
    )

    # 1. diode 各项判定与只读 spec（忽略立创库 999A）
    assert res.details["ratings"]["D2"]["if_max_a"]["from"] == "spec"
    d2_vr = find_row(res, "D2", "reverse_voltage")
    assert d2_vr["status"] == "PASS"
    assert d2_vr["stress"] == pytest.approx(5.25)
    assert d2_vr["derated_limit"] == pytest.approx(70.0)
    assert d2_vr["worst_vin_v"] == pytest.approx(5.25)
    assert d2_vr["stress_source"] == l3._STRESS_SOURCE
    assert d2_vr["profile_source"]["reason"]

    d2_if = find_row(res, "D2", "forward_current")
    assert d2_if["status"] == "PASS"
    assert d2_if["stress"] == 0.0
    assert d2_if["rated"] == pytest.approx(0.2)
    assert d2_if["derated_limit"] == pytest.approx(0.1)

    d2_pd = find_row(res, "D2", "power")
    assert d2_pd["status"] == "PASS"
    assert d2_pd["derated_limit"] == pytest.approx(0.25)

    d2_tj = find_row(res, "D2", "junction_temperature")
    assert d2_tj["status"] == "PASS"
    # min(0.8*150=120, 125, 150-40=110) = 110
    assert d2_tj["derated_limit"] == pytest.approx(110.0)
    assert d2_tj["rated"] == pytest.approx(150.0)
    assert d2_tj["stress"] == pytest.approx(40.0, abs=1e-6)

    d2_surge = find_row(res, "D2", "surge_current")
    assert d2_surge["status"] == "UNCHECKED"
    assert d2_surge["profile_source"]["document"] == "NASA/TP—2003–212242"
    assert d2_surge["profile_source"]["reason"]

    # 2. relay T×R×L 限值与 operating 覆盖
    k1_cc = find_row(res, "K1", "contact_current")
    assert k1_cc["status"] == "PASS"
    assert k1_cc["factor_t"] == pytest.approx(0.85)
    assert k1_cc["factor_r"] == pytest.approx(0.85)
    assert k1_cc["factor_l"] == pytest.approx(0.8)
    assert k1_cc["factor"] == pytest.approx(0.85 * 0.85 * 0.8)
    assert k1_cc["derated_limit"] == pytest.approx(10.0 * 0.85 * 0.85 * 0.8)
    assert k1_cc["worst_vin_v"] is None
    assert k1_cc["stress_source"] == "spec operating：测试用示例值（3A 阻性负载）"
    assert k1_cc["profile_source"]["reason_t"]
    assert k1_cc["profile_source"]["reason_r"]
    assert k1_cc["profile_source"]["reason_l"]

    k1_cv = find_row(res, "K1", "contact_voltage")
    assert k1_cv["status"] == "PASS"
    assert k1_cv["stress"] == pytest.approx(24.0)
    assert k1_cv["derated_limit"] == pytest.approx(30.0)
    assert k1_cv["worst_vin_v"] is None
    assert k1_cv["stress_source"] == "spec operating：测试用示例值（24V DC 负载）"
    assert k1_cv["profile_source"]["reason"]

    k1_coil = find_row(res, "K1", "coil_voltage")
    assert k1_coil["status"] == "PASS"
    assert k1_coil["stress"] == pytest.approx(5.25)
    assert k1_coil["derated_limit"] == pytest.approx(6.5)
    assert k1_coil["worst_vin_v"] == pytest.approx(5.25)
    assert k1_coil["stress_source"] == l3._STRESS_SOURCE

    # 3. connector operating 覆盖（隔离侧网络不在 L2 nodes 中不报错）
    j2_v = find_row(res, "J2", "voltage")
    assert j2_v["status"] == "PASS"
    assert j2_v["stress"] == pytest.approx(24.0)
    assert j2_v["worst_vin_v"] is None
    assert j2_v["stress_source"] == "spec operating：测试用示例值（24V DC 负载）"

    j2_i = find_row(res, "J2", "current")
    assert j2_i["status"] == "PASS"
    assert j2_i["stress"] == pytest.approx(3.0)
    assert j2_i["worst_vin_v"] is None
    assert j2_i["stress_source"] == "spec operating：测试用示例值（3A 阻性负载）"

    j2_t = find_row(res, "J2", "temperature")
    assert j2_t["status"] == "PASS"
    assert j2_t["stress"] == pytest.approx(40.0)
    assert j2_t["worst_vin_v"] == pytest.approx(4.75)


def test_l3_diode_missing_thermal_is_unchecked_and_gray_over_rated(tmp_path: Path):
    """diode 缺热参数记未检；超降额与超额定正确判定并含倍数。"""
    enet, spec, l2_res = _make_relay_board_fixture()
    del spec["l3"]["parts"]["D2"]["ratings"]["tj_max_c"]
    del spec["l3"]["parts"]["D2"]["ratings"]["theta_ja_c_per_w"]
    # 反向电压 80V：超过 0.70×100=70V 降额限但未超 100V 额定 -> GRAY
    l2_res.details["points"][-1]["op"]["elements"]["D2"]["v"] = -80.0
    spec_path = _write_spec_doc(tmp_path, spec)

    res = l3.run(json.dumps(enet, ensure_ascii=False), spec_path, l2_res)
    assert res.status == "WARN"
    assert any("D2 结温未检" in c for c in res.conditionals)
    assert any(
        u["designator"] == "D2" and u["item"] == "junction_temperature"
        for u in res.details["unchecked"]
    )
    d2_vr = find_row(res, "D2", "reverse_voltage")
    assert d2_vr["status"] == "GRAY"
    assert any(
        "D2" in c and "reverse_voltage" in c and "是降额限的 1.1 倍" in c and "额定应力比 0.80" in c
        for c in res.conditionals
    )


def test_l3_relay_gray_zone_ratio_and_negative_coil_v_abs(tmp_path: Path):
    """relay 触点电流超 T×R×L 降额限但未超额定时判 GRAY 且写出倍数；线圈电压取绝对值。"""
    enet, spec, l2_res = _make_relay_board_fixture()
    # rated=10, derated=5.78, stress=7.0 -> ratio=1.211 (1.2 倍), rated ratio=0.70
    spec["l3"]["parts"]["K1"]["operating"]["contact_current_a"]["value"] = 7.0
    # 线圈电压反号 -5.25V 应取绝对值 5.25V
    for pt in l2_res.details["points"]:
        pt["op"]["elements"]["K1"]["v"] = -pt["op"]["elements"]["K1"]["v"]
    spec_path = _write_spec_doc(tmp_path, spec)

    res = l3.run(json.dumps(enet, ensure_ascii=False), spec_path, l2_res)
    assert res.status == "WARN"
    k1_cc = find_row(res, "K1", "contact_current")
    assert k1_cc["status"] == "GRAY"
    assert any(
        "K1" in c
        and "contact_current" in c
        and "是降额限的 1.2 倍" in c
        and "额定应力比 0.70" in c
        for c in res.conditionals
    )
    k1_coil = find_row(res, "K1", "coil_voltage")
    assert k1_coil["stress"] == pytest.approx(5.25)
    assert k1_coil["status"] == "PASS"


@pytest.mark.parametrize(
    ("case", "expected_substr"),
    [
        ("relay_missing_operating", "operating.contact_current_a"),
        ("relay_missing_contact_voltage", "operating.contact_voltage_v"),
        ("relay_negative_operating", "有限非负数"),
        ("relay_empty_operating_source", "非空字符串"),
        ("relay_missing_in_l2", "relay_coil"),
        ("relay_wrong_l2_kind", "relay_coil"),
        ("connector_without_operating_missing_l2_net", "不在 L2 工作点 nodes 中"),
    ],
)
def test_l3_relay_and_operating_errors(
    tmp_path: Path, case: str, expected_substr: str
):
    enet, spec, l2_res = _make_relay_board_fixture()
    if case == "relay_missing_operating":
        del spec["l3"]["parts"]["K1"]["operating"]
    elif case == "relay_missing_contact_voltage":
        del spec["l3"]["parts"]["K1"]["operating"]["contact_voltage_v"]
    elif case == "relay_negative_operating":
        spec["l3"]["parts"]["K1"]["operating"]["contact_current_a"]["value"] = -1
    elif case == "relay_empty_operating_source":
        spec["l3"]["parts"]["K1"]["operating"]["contact_current_a"]["source"] = "  "
    elif case == "relay_missing_in_l2":
        for pt in l2_res.details["points"]:
            del pt["op"]["elements"]["K1"]
    elif case == "relay_wrong_l2_kind":
        for pt in l2_res.details["points"]:
            pt["op"]["elements"]["K1"]["kind"] = "R"
    elif case == "connector_without_operating_missing_l2_net":
        del spec["l3"]["parts"]["J2"]["operating"]

    spec_path = _write_spec_doc(tmp_path, spec, name=f"{case}.yaml")
    res = l3.run(json.dumps(enet, ensure_ascii=False), spec_path, l2_res)

    assert res.status == "ERROR"
    assert res.reasons
    assert all(r.startswith("[L3] ") for r in res.reasons)
    assert any(expected_substr in r for r in res.reasons)


def test_l3_connector_partial_operating_and_diode_if_missing_error(tmp_path: Path):
    """连接器仅给 operating.voltage_v 时电流回落现有逻辑；diode.junction_temperature.if_missing=error 时缺热参数报 ERROR。"""
    enet, spec, l2_res = _make_relay_board_fixture()
    # J2 仅提供 voltage_v，不提供 current_a -> 电压走 operating、电流按现有逻辑记未检，且不报 L2 nodes 缺失
    del spec["l3"]["parts"]["J2"]["operating"]["current_a"]
    spec_path = _write_spec_doc(tmp_path, spec, name="partial_op.yaml")
    res = l3.run(json.dumps(enet, ensure_ascii=False), spec_path, l2_res)
    assert res.status == "WARN"
    j2_v = find_row(res, "J2", "voltage")
    assert j2_v["worst_vin_v"] is None
    assert j2_v["stress_source"] == "spec operating：测试用示例值（24V DC 负载）"
    assert any(
        u["designator"] == "J2" and u["item"] == "current"
        for u in res.details["unchecked"]
    )

    # profile diode.junction_temperature.if_missing=error 且缺 tj_max_c -> ERROR
    prof_doc = yaml.safe_load(l3.profile_path("desktop").read_text(encoding="utf-8"))
    prof_doc["diode"]["junction_temperature"]["if_missing"] = "error"
    custom_prof = tmp_path / "prof_err.yaml"
    custom_prof.write_text(
        yaml.safe_dump(prof_doc, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    del spec["l3"]["parts"]["D2"]["ratings"]["tj_max_c"]
    spec_path2 = _write_spec_doc(tmp_path, spec, name="missing_tj.yaml")
    res_err = l3.run(
        json.dumps(enet, ensure_ascii=False), spec_path2, l2_res, profile_path=custom_prof
    )
    assert res_err.status == "ERROR"
    assert any("tj_max_c" in r for r in res_err.reasons)

    # profile relay.contact_current 缺 reason_t -> profile 校验报 ERROR
    prof_bad = yaml.safe_load(l3.profile_path("desktop").read_text(encoding="utf-8"))
    prof_bad["relay"]["contact_current"]["reason_t"] = "  "
    bad_prof_path = tmp_path / "prof_bad_relay.yaml"
    bad_prof_path.write_text(
        yaml.safe_dump(prof_bad, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    res_bad_prof = l3.run(
        json.dumps(enet, ensure_ascii=False), spec_path, l2_res, profile_path=bad_prof_path
    )
    assert res_bad_prof.status == "ERROR"
    assert any("relay.contact_current.reason_t" in r for r in res_bad_prof.reasons)
