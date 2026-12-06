"""L4 电气间隙 / 沿面爬电几何层单元测试（不调用 lceda-pro，直接用 dict 构造 mil 坐标几何）。"""

import json
import math
from pathlib import Path
from typing import Any

import pytest
import yaml

from boardproof import l4

MM_TO_MIL = 1.0 / 0.0254

# 案例 1 实测采集的真实 PCB 几何（单块 PCB，坐标单位 mil）
CASE1_PCB_GEOMETRY_JSON = r'''
{"name": "PCB1", "uuid": "d4ce11ef0bae8c3b", "pads": [{"primitiveType": "Pad", "layer": 1, "padNumber": "2", "x": 439.4, "y": 450, "rotation": 0, "pad": ["RECT", 55.5, 53.1, 0], "net": "GND", "hole": null, "metallization": true, "specialPad": [], "primitiveId": "39eef6051f28a2b7e15"}, {"primitiveType": "Pad", "layer": 1, "padNumber": "1", "x": 360.6, "y": 450, "rotation": 0, "pad": ["RECT", 55.5, 53.1, 0], "net": "5V", "hole": null, "metallization": true, "specialPad": [], "primitiveId": "39eef6051f28a2b7e16"}, {"primitiveType": "Pad", "layer": 1, "padNumber": "2", "x": 1039.4, "y": 450, "rotation": 0, "pad": ["RECT", 55.5, 53.1, 0], "net": "GND", "hole": null, "metallization": true, "specialPad": [], "primitiveId": "0017abef81a91b2ee15"}, {"primitiveType": "Pad", "layer": 1, "padNumber": "1", "x": 960.6, "y": 450, "rotation": 0, "pad": ["RECT", 55.5, 53.1, 0], "net": "3V3", "hole": null, "metallization": true, "specialPad": [], "primitiveId": "0017abef81a91b2ee16"}, {"primitiveType": "Pad", "layer": 1, "padNumber": "2", "x": 670.5, "y": 220, "rotation": 0, "pad": ["RECT", 31.5, 31.5, 0], "net": "GND", "hole": null, "metallization": true, "specialPad": [], "primitiveId": "da6591d1e8e7cbdee15"}, {"primitiveType": "Pad", "layer": 1, "padNumber": "1", "x": 729.5, "y": 220, "rotation": 0, "pad": ["RECT", 31.5, 31.5, 0], "net": "LED_A", "hole": null, "metallization": true, "specialPad": [], "primitiveId": "da6591d1e8e7cbdee16"}, {"primitiveType": "Pad", "layer": 12, "padNumber": "1", "x": 100, "y": 450, "rotation": 0, "pad": ["RECT", 78.7, 78.7, 0], "net": "5V", "hole": ["ROUND", 47.244], "metallization": true, "specialPad": [], "primitiveId": "28c00d28b858531be10"}, {"primitiveType": "Pad", "layer": 12, "padNumber": "2", "x": 200, "y": 450, "rotation": 0, "pad": ["ELLIPSE", 78.7, 78.7], "net": "GND", "hole": ["ROUND", 47.244], "metallization": true, "specialPad": [], "primitiveId": "28c00d28b858531be11"}, {"primitiveType": "Pad", "layer": 1, "padNumber": "2", "x": 1029.7, "y": 220, "rotation": 0, "pad": ["RECT", 31.8, 34, 0], "net": "3V3", "hole": null, "metallization": true, "specialPad": [], "primitiveId": "789c0bb741b06b36e7"}, {"primitiveType": "Pad", "layer": 1, "padNumber": "1", "x": 970.3, "y": 220, "rotation": 0, "pad": ["RECT", 31.8, 34, 0], "net": "LED_A", "hole": null, "metallization": true, "specialPad": [], "primitiveId": "789c0bb741b06b36e8"}, {"primitiveType": "Pad", "layer": 1, "padNumber": "1", "x": 816.9, "y": 359.5, "rotation": 0, "pad": ["RECT", 98.4, 43.3, 0], "net": "GND", "hole": null, "metallization": true, "specialPad": [], "primitiveId": "fb7a569f0037ac54e8"}, {"primitiveType": "Pad", "layer": 1, "padNumber": "2", "x": 816.9, "y": 450, "rotation": 0, "pad": ["RECT", 98.4, 43.3, 0], "net": "3V3", "hole": null, "metallization": true, "specialPad": [], "primitiveId": "fb7a569f0037ac54e9"}, {"primitiveType": "Pad", "layer": 1, "padNumber": "3", "x": 816.9, "y": 540.6, "rotation": 0, "pad": ["RECT", 98.4, 43.3, 0], "net": "5V", "hole": null, "metallization": true, "specialPad": [], "primitiveId": "fb7a569f0037ac54e10"}, {"primitiveType": "Pad", "layer": 1, "padNumber": "4", "x": 583.1, "y": 450, "rotation": 0, "pad": ["RECT", 92.1, 141.7, 0], "net": "3V3", "hole": null, "metallization": true, "specialPad": [], "primitiveId": "fb7a569f0037ac54e11"}], "lines": [{"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 816.9279, "startY": 359.4491, "endX": 760.0781, "endY": 359.4491, "lineWidth": 10, "primitiveId": "22dbc317ead9db43"}, {"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 760.0781, "startY": 359.4491, "endX": 670.4683, "endY": 269.8393, "lineWidth": 10, "primitiveId": "13edf4c8c46956be"}, {"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 670.4683, "startY": 269.8393, "endX": 670.4683, "endY": 219.99940000000004, "lineWidth": 10, "primitiveId": "15a02ff5c8ce28da"}, {"primitiveType": "Line", "net": "LED_A", "layer": 1, "startX": 970.3375, "startY": 219.99940000000004, "endX": 729.5281, "endY": 219.99940000000004, "lineWidth": 10, "primitiveId": "3d212b3831918e1e"}, {"primitiveType": "Line", "net": "3V3", "layer": 1, "startX": 816.9279, "startY": 449.9989, "endX": 960.6276, "endY": 449.9989, "lineWidth": 10, "primitiveId": "b5e74e9934b5f115"}, {"primitiveType": "Line", "net": "3V3", "layer": 1, "startX": 816.9279, "startY": 449.9989, "endX": 583.0685, "endY": 449.9989, "lineWidth": 10, "primitiveId": "0e6e67cb964f6824"}, {"primitiveType": "Line", "net": "3V3", "layer": 1, "startX": 960.6276, "startY": 449.9989, "endX": 960.6276, "endY": 289.0293, "lineWidth": 10, "primitiveId": "c2f1538aa937005e"}, {"primitiveType": "Line", "net": "3V3", "layer": 1, "startX": 960.6276, "startY": 289.0293, "endX": 1029.6574, "endY": 219.99940000000004, "lineWidth": 10, "primitiveId": "1185632830d05909"}, {"primitiveType": "Line", "net": "5V", "layer": 1, "startX": 816.9279, "startY": 540.5486, "endX": 756.5581, "endY": 540.5486, "lineWidth": 10, "primitiveId": "763bb9ee95ea8d02"}, {"primitiveType": "Line", "net": "5V", "layer": 1, "startX": 756.5581, "startY": 540.5486, "endX": 749.4881, "endY": 547.6186, "lineWidth": 10, "primitiveId": "20cc0a9777dae7a0"}, {"primitiveType": "Line", "net": "5V", "layer": 1, "startX": 749.4881, "startY": 547.6186, "endX": 458.2488, "endY": 547.6186, "lineWidth": 10, "primitiveId": "f9195ea6503cd7a3"}, {"primitiveType": "Line", "net": "5V", "layer": 1, "startX": 458.2488, "startY": 547.6186, "endX": 360.6291, "endY": 449.9989, "lineWidth": 10, "primitiveId": "23bef2761c76e620"}, {"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 199.9995, "startY": 449.9989, "endX": 239.0194, "endY": 410.9789999999999, "lineWidth": 10, "primitiveId": "fede3a5ee93d285c"}, {"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 239.0194, "startY": 410.9789999999999, "endX": 400.349, "endY": 410.9789999999999, "lineWidth": 10, "primitiveId": "81c3677485b7e53f"}, {"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 400.349, "startY": 410.9789999999999, "endX": 439.3689, "endY": 449.9989, "lineWidth": 10, "primitiveId": "b3a2912da25aa4fc"}, {"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 439.3689, "startY": 449.9989, "endX": 669.3683, "endY": 219.99940000000004, "lineWidth": 10, "primitiveId": "81b06f4f657350bd"}, {"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 669.3683, "startY": 219.99940000000004, "endX": 670.4683, "endY": 219.99940000000004, "lineWidth": 10, "primitiveId": "8732ad2c430de3d9"}, {"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 670.4683, "startY": 219.99940000000004, "endX": 700.0182, "endY": 190.4495, "lineWidth": 10, "primitiveId": "343c7ccff109872b"}, {"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 700.0182, "startY": 190.4495, "endX": 1055.1673, "endY": 190.4495, "lineWidth": 10, "primitiveId": "76c96a26a60c578f"}, {"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 1055.1673, "startY": 190.4495, "endX": 1058.0773, "endY": 193.3595, "lineWidth": 10, "primitiveId": "9b823394e468d91e"}, {"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 1058.0773, "startY": 193.3595, "endX": 1058.0773, "endY": 431.2889, "lineWidth": 10, "primitiveId": "b7b8c82d57e9f1db"}, {"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 1058.0773, "startY": 431.2889, "endX": 1039.3674, "endY": 449.9989, "lineWidth": 10, "primitiveId": "dce4820b35abd4ef"}, {"primitiveType": "Line", "net": "5V", "layer": 1, "startX": 99.99970000000002, "startY": 449.9989, "endX": 152.6996, "endY": 502.6987, "lineWidth": 10, "primitiveId": "acda00b0867cf357"}, {"primitiveType": "Line", "net": "5V", "layer": 1, "startX": 152.6996, "startY": 502.6987, "endX": 307.9292, "endY": 502.6987, "lineWidth": 10, "primitiveId": "0c5a2f559886dae0"}, {"primitiveType": "Line", "net": "5V", "layer": 1, "startX": 307.9292, "startY": 502.6987, "endX": 360.6291, "endY": 449.9989, "lineWidth": 10, "primitiveId": "57f3cae101ea7279"}], "vias": [], "arcs": [], "polylines": [{"primitiveType": "Polyline", "net": null, "layer": 11, "polygon": {"polygon": [0, 0, "L", 0, 900, 1400, 900, 1400, 0, 0, 0]}, "lineWidth": 10, "primitiveId": "4182563ba02552c6"}], "fills": [], "pours": [], "poureds": [], "regions": []}
'''.strip()

CASE1_SPEC_PATH = (
    Path(__file__).resolve().parents[1]
    / "cases"
    / "case1_pwr_led"
    / "acceptance_spec.yaml"
)


def _rect_polyline_mm(
    x0_mm: float, y0_mm: float, x1_mm: float, y1_mm: float, *, layer: int = 11
) -> dict[str, Any]:
    """用毫米矩形生成 mil 坐标的闭合 Polyline 图元。"""
    x0, y0 = x0_mm * MM_TO_MIL, y0_mm * MM_TO_MIL
    x1, y1 = x1_mm * MM_TO_MIL, y1_mm * MM_TO_MIL
    return {
        "primitiveType": "Polyline",
        "net": None,
        "layer": layer,
        "polygon": {"polygon": [x0, y0, "L", x0, y1, x1, y1, x1, y0, x0, y0]},
        "lineWidth": 10,
    }


def _rect_pad_mm(
    cx_mm: float,
    cy_mm: float,
    w_mm: float,
    h_mm: float,
    net: str | None,
    *,
    layer: int = 1,
    rotation: float = 0.0,
) -> dict[str, Any]:
    """用毫米尺寸生成 mil 坐标的 RECT 焊盘图元。"""
    return {
        "primitiveType": "Pad",
        "layer": layer,
        "x": cx_mm * MM_TO_MIL,
        "y": cy_mm * MM_TO_MIL,
        "rotation": rotation,
        "pad": ["RECT", w_mm * MM_TO_MIL, h_mm * MM_TO_MIL, 0],
        "net": net,
        "hole": None,
        "metallization": True,
        "specialPad": [],
    }


def _make_two_pad_pcb(
    *,
    extra_polylines: list[dict[str, Any]] | None = None,
    extra_pads: list[dict[str, Any]] | None = None,
    extra_fills: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """构造 50mm×30mm 外框、两个 1.0mm×1.0mm 顶层 RECT 焊盘（边到边相距 4.00mm）。

    HV_NET 焊盘中心 (22.5, 15.0) mm，覆盖 x∈[22.0, 23.0], y∈[14.5, 15.5]；
    LV_NET 焊盘中心 (27.5, 15.0) mm，覆盖 x∈[27.0, 28.0], y∈[14.5, 15.5]。
    """
    pads = [
        _rect_pad_mm(22.5, 15.0, 1.0, 1.0, "HV_NET", layer=1),
        _rect_pad_mm(27.5, 15.0, 1.0, 1.0, "LV_NET", layer=1),
    ]
    if extra_pads:
        pads.extend(extra_pads)

    polylines = [_rect_polyline_mm(0.0, 0.0, 50.0, 30.0, layer=11)]
    if extra_polylines:
        polylines.extend(extra_polylines)

    return [
        {
            "name": "TEST_PCB",
            "uuid": "test-pcb-uuid",
            "pads": pads,
            "lines": [],
            "vias": [],
            "arcs": [],
            "polylines": polylines,
            "fills": list(extra_fills) if extra_fills else [],
            "pours": [],
            "poureds": [],
            "regions": [],
        }
    ]


def _write_spec(tmp_path: Path, data: dict[str, Any], name: str = "spec.yaml") -> Path:
    path = tmp_path / name
    # 测试用示例值，非任何标准数值
    path.write_text(
        "# 测试用示例值，非任何标准数值\n"
        + yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return path


def test_case1_real_geometry_pass_and_measurements():
    """案例 1 真实几何 + 案例 1 l4 段：PASS，且顶层异网间距与实测一致。"""
    case1_geom = [json.loads(CASE1_PCB_GEOMETRY_JSON)]
    res = l4.run(case1_geom, CASE1_SPEC_PATH, [])

    assert res.status == "PASS"
    assert res.reasons == []
    assert res.details["note"] == "仅一个电压组，无需隔离对"
    assert res.details["units"] == "mm"
    assert "不内置任何安规标准数值表" in res.details["disclaimer"]
    assert res.details["spec_path"] == str(CASE1_SPEC_PATH.resolve())
    assert isinstance(res.details["spec_sha256"], str) and len(res.details["spec_sha256"]) == 64

    layer1_rows = [row for row in res.details["net_pairs"] if row["layer"] == 1]
    assert len(layer1_rows) == 6
    # J1 两颗通孔焊盘位于层 12（5V 与 GND），同时映射至底层（层 2）产生 1 对记录
    layer2_rows = [row for row in res.details["net_pairs"] if row["layer"] == 2]
    assert len(layer2_rows) == 1

    by_pair = {(row["net_a"], row["net_b"]): row for row in layer1_rows}
    assert by_pair[("5V", "GND")]["clearance_mm"] == pytest.approx(0.190, abs=0.002)
    assert by_pair[("3V3", "GND")]["clearance_mm"] == pytest.approx(0.190, abs=0.002)
    assert by_pair[("GND", "LED_A")]["clearance_mm"] == pytest.approx(0.192, abs=0.002)
    assert by_pair[("3V3", "LED_A")]["clearance_mm"] == pytest.approx(0.348, abs=0.002)
    assert by_pair[("3V3", "5V")]["clearance_mm"] == pytest.approx(0.553, abs=0.002)
    assert by_pair[("5V", "LED_A")]["clearance_mm"] == pytest.approx(7.216, abs=0.002)

    for row in res.details["net_pairs"]:
        assert row["isolated"] is False
        assert row["creepage_mm"] == row["clearance_mm"]
        assert len(row["clearance_points"]) == 2
        assert len(row["creepage_path"]) == 2

    summary = res.details["geometry_summary"][0]
    assert summary["primitive_counts"]["pads"] == 14
    assert summary["primitive_counts"]["lines"] == 25
    assert summary["cutout_count"] == 0
    assert summary["ignored_slots"] == []


def test_synthetic_two_groups_pass_and_fail(tmp_path: Path):
    """合成两组一隔离对：边到边相距 4.00 mm，验证达标 PASS、等于阈值 PASS 与违规 FAIL。"""
    geom = _make_two_pad_pcb()

    # 测试用示例值，非任何标准数值：阈值 3.0 mm → PASS
    spec_pass = _write_spec(
        tmp_path,
        {
            "l4": {
                "groups": {"HV": ["HV_NET"], "LV": ["LV_NET"]},
                "pairs": [
                    {
                        "group_a": "HV",
                        "group_b": "LV",
                        "min_clearance_mm": 3.0,
                        "min_creepage_mm": 3.0,
                        "source": "测试用示例值，非任何标准数值",
                    }
                ],
            }
        },
        name="spec_pass.yaml",
    )
    res_pass = l4.run(geom, spec_pass, [])
    assert res_pass.status == "PASS"
    assert res_pass.reasons == []
    assert res_pass.details["note"] == "全部隔离对满足 spec 阈值"
    row = res_pass.details["net_pairs"][0]
    assert row["clearance_mm"] == pytest.approx(4.0, abs=0.01)
    assert row["creepage_mm"] == pytest.approx(4.0, abs=0.01)
    assert res_pass.details["pairs"][0]["status"] == "PASS"

    # 测试用示例值，非任何标准数值：阈值等于实测 4.0 mm → PASS
    spec_eq = _write_spec(
        tmp_path,
        {
            "l4": {
                "groups": {"HV": ["HV_NET"], "LV": ["LV_NET"]},
                "pairs": [
                    {
                        "group_a": "HV",
                        "group_b": "LV",
                        "min_clearance_mm": 4.0,
                        "min_creepage_mm": 4.0,
                        "source": "测试用示例值，非任何标准数值",
                    }
                ],
            }
        },
        name="spec_eq.yaml",
    )
    res_eq = l4.run(geom, spec_eq, [])
    assert res_eq.status == "PASS"

    # 测试用示例值，非任何标准数值：阈值 5.0 mm → FAIL
    spec_fail = _write_spec(
        tmp_path,
        {
            "l4": {
                "groups": {"HV": ["HV_NET"], "LV": ["LV_NET"]},
                "pairs": [
                    {
                        "group_a": "HV",
                        "group_b": "LV",
                        "min_clearance_mm": 5.0,
                        "min_creepage_mm": 5.0,
                        "source": "测试用示例值，非任何标准数值",
                    }
                ],
            }
        },
        name="spec_fail.yaml",
    )
    res_fail = l4.run(geom, spec_fail, [])
    assert res_fail.status == "FAIL"
    assert len(res_fail.reasons) == 2
    assert all(r.startswith("[L4] ") for r in res_fail.reasons)
    assert any("HV–LV" in r and "4.000" in r and "电气间隙" in r for r in res_fail.reasons)
    assert any("HV–LV" in r and "4.000" in r and "沿面爬电" in r for r in res_fail.reasons)
    assert res_fail.details["pairs"][0]["status"] == "FAIL"


def test_synthetic_cutout_increases_creepage_matching_analytical(tmp_path: Path):
    """合成挖槽（宽 2.0 mm、长 10.0 mm，居中且长边垂直连线）：沿面爬电绕槽端并与解析值一致。"""
    # 两焊盘中心 (22.5, 15.0) 与 (27.5, 15.0)，中点 (25.0, 15.0)
    # 挖槽宽 2.0 mm (x∈[24.0, 26.0])，长 10.0 mm (y∈[10.0, 20.0])
    slot = _rect_polyline_mm(24.0, 10.0, 26.0, 20.0, layer=11)
    geom = _make_two_pad_pcb(extra_polylines=[slot])

    # 测试用示例值，非任何标准数值
    min_creepage_req = 6.0
    spec = _write_spec(
        tmp_path,
        {
            "l4": {
                "groups": {"HV": ["HV_NET"], "LV": ["LV_NET"]},
                "pairs": [
                    {
                        "group_a": "HV",
                        "group_b": "LV",
                        "min_clearance_mm": 3.0,
                        "min_creepage_mm": min_creepage_req,
                        "source": "测试用示例值，非任何标准数值",
                    }
                ],
                "min_slot_width_mm": 1.0,
            }
        },
    )

    res = l4.run(geom, spec, [])
    row = res.details["net_pairs"][0]

    # 解析最短绕槽路径（上下对称）：
    # HV 焊盘右上角 (23.0, 15.5) -> 槽端左上角 (24.0, 20.0) -> 槽端右上角 (26.0, 20.0) -> LV 焊盘左上角 (27.0, 15.5)
    # 路径长度 = 两段斜边 hypot(24.0 - 23.0, 20.0 - 15.5) + 槽顶宽 (26.0 - 24.0)
    analytical_creepage_mm = 2.0 * math.hypot(24.0 - 23.0, 20.0 - 15.5) + (26.0 - 24.0)

    assert row["clearance_mm"] == pytest.approx(4.0, abs=0.01)
    assert row["creepage_mm"] is not None
    assert row["creepage_mm"] > 4.0
    assert row["creepage_mm"] == pytest.approx(analytical_creepage_mm, abs=0.01)
    assert row["isolated"] is False
    assert len(row["creepage_path"]) >= 4
    assert res.details["ignored_slots"] == []
    assert res.details["geometry_summary"][0]["effective_cutout_count"] == 1

    expected_status = "PASS" if analytical_creepage_mm >= min_creepage_req else "FAIL"
    assert res.status == expected_status


def test_narrow_slot_is_ignored_and_recorded(tmp_path: Path):
    """过窄挖槽（宽 0.3 mm < min_slot_width_mm 1.0 mm）：忽略挖槽并记入 ignored_slots。"""
    narrow_slot = _rect_polyline_mm(24.85, 10.0, 25.15, 20.0, layer=11)
    geom = _make_two_pad_pcb(extra_polylines=[narrow_slot])

    # 测试用示例值，非任何标准数值
    spec = _write_spec(
        tmp_path,
        {
            "l4": {
                "groups": {"HV": ["HV_NET"], "LV": ["LV_NET"]},
                "pairs": [
                    {
                        "group_a": "HV",
                        "group_b": "LV",
                        "min_clearance_mm": 3.0,
                        "min_creepage_mm": 3.0,
                        "source": "测试用示例值，非任何标准数值",
                    }
                ],
                "min_slot_width_mm": 1.0,
            }
        },
    )

    res = l4.run(geom, spec, [])
    row = res.details["net_pairs"][0]

    assert res.status == "PASS"
    assert row["clearance_mm"] == pytest.approx(4.0, abs=0.01)
    assert row["creepage_mm"] == pytest.approx(4.0, abs=0.01)
    assert row["creepage_mm"] == row["clearance_mm"]
    assert len(res.details["ignored_slots"]) == 1
    assert len(res.details["geometry_summary"][0]["ignored_slots"]) == 1
    assert res.details["geometry_summary"][0]["effective_cutout_count"] == 0


def test_error_cases(tmp_path: Path):
    """覆盖各类层错误：缺 l4 段、未定义组、空几何、采集错误、未归组网络、挖槽缺最小槽宽、铜层 fill。"""
    base_geom = _make_two_pad_pcb()
    valid_spec = _write_spec(
        tmp_path,
        {
            "l4": {
                "groups": {"HV": ["HV_NET"], "LV": ["LV_NET"]},
                "pairs": [],
            }
        },
        name="valid.yaml",
    )

    # 1. spec 缺 l4 段
    spec_no_l4 = _write_spec(tmp_path, {"schema_version": 1}, name="no_l4.yaml")
    res_no_l4 = l4.run(base_geom, spec_no_l4, [])
    assert res_no_l4.status == "ERROR"
    assert any(r.startswith("[L4] ") and "l4" in r for r in res_no_l4.reasons)

    # 2. pair 引用未定义组
    spec_undef = _write_spec(
        tmp_path,
        {
            "l4": {
                "groups": {"HV": ["HV_NET"], "LV": ["LV_NET"]},
                "pairs": [
                    {
                        "group_a": "HV",
                        "group_b": "MISSING_GRP",
                        "min_clearance_mm": 3.0,
                        "min_creepage_mm": 3.0,
                        "source": "测试用示例值，非任何标准数值",
                    }
                ],
            }
        },
        name="undef_grp.yaml",
    )
    res_undef = l4.run(base_geom, spec_undef, [])
    assert res_undef.status == "ERROR"
    assert any("MISSING_GRP" in r for r in res_undef.reasons)

    # 3. pcb_geometry 为空 / None（读不到 PCB 几何）
    for empty_val in ([], None):
        res_empty = l4.run(empty_val, valid_spec, [])
        assert res_empty.status == "ERROR"
        assert any("读不到 PCB 几何" in r for r in res_empty.reasons)

    # 4. geometry_errors 非空
    res_geom_err = l4.run(base_geom, valid_spec, ["采集 pads 失败：API 超时"])
    assert res_geom_err.status == "ERROR"
    assert any("采集 pads 失败" in r for r in res_geom_err.reasons)

    # 5. 网络未归入任何电压组
    geom_extra_net = _make_two_pad_pcb(
        extra_pads=[_rect_pad_mm(10.0, 10.0, 1.0, 1.0, "UNMAPPED_NET", layer=1)]
    )
    res_unmapped = l4.run(geom_extra_net, valid_spec, [])
    assert res_unmapped.status == "ERROR"
    assert any("UNMAPPED_NET" in r and "未归入任何电压组" in r for r in res_unmapped.reasons)

    # 6. 存在挖槽但 spec 缺 min_slot_width_mm
    slot = _rect_polyline_mm(24.0, 10.0, 26.0, 20.0, layer=11)
    geom_with_slot = _make_two_pad_pcb(extra_polylines=[slot])
    res_no_slot_w = l4.run(geom_with_slot, valid_spec, [])
    assert res_no_slot_w.status == "ERROR"
    assert any("min_slot_width_mm" in r for r in res_no_slot_w.reasons)

    # 7. 铜层存在暂不支持的 fill 图元
    geom_with_fill = _make_two_pad_pcb(
        extra_fills=[{"primitiveType": "Fill", "layer": 1, "net": "HV_NET"}]
    )
    res_fill = l4.run(geom_with_fill, valid_spec, [])
    assert res_fill.status == "ERROR"
    assert any("暂不支持的铜层图元" in r and "fill×1" in r for r in res_fill.reasons)


def test_explicit_empty_pairs_with_two_groups_pass(tmp_path: Path):
    """两个电压组且显式空 pairs：PASS，note 为「spec 显式声明无隔离对」。"""
    geom = _make_two_pad_pcb()
    spec = _write_spec(
        tmp_path,
        {
            "l4": {
                "groups": {"HV": ["HV_NET"], "LV": ["LV_NET"]},
                "pairs": [],
            }
        },
    )

    res = l4.run(geom, spec, [])
    assert res.status == "PASS"
    assert res.reasons == []
    assert res.details["note"] == "spec 显式声明无隔离对"
    assert len(res.details["net_pairs"]) == 1
    assert res.details["net_pairs"][0]["clearance_mm"] == pytest.approx(4.0, abs=0.01)
