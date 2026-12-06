"""L6 clearance_shrink 变异自证单元测试：合成几何验证 L4 隔离检查自证能力。"""

import copy
import math
from pathlib import Path
from typing import Any

import pytest
import yaml

from boardproof import l4, l6
from boardproof.verdict_arbiter import Evidence, Verdict, arbitrate
from test_l4 import MM_TO_MIL, _rect_pad_mm, _rect_polyline_mm
from test_l6 import CASE1_SPEC_PATH, _make_case1_raw
from test_verify_with_stub_lceda import CASE1_SPEC_YAML


def _ellipse_pad_mm(
    cx_mm: float,
    cy_mm: float,
    w_mm: float,
    h_mm: float,
    net: str | None,
    *,
    layer: int = 1,
    rotation: float = 0.0,
) -> dict[str, Any]:
    return {
        "primitiveType": "Pad",
        "layer": layer,
        "x": cx_mm * MM_TO_MIL,
        "y": cy_mm * MM_TO_MIL,
        "rotation": rotation,
        "pad": ["ELLIPSE", w_mm * MM_TO_MIL, h_mm * MM_TO_MIL],
        "net": net,
        "hole": None,
        "metallization": True,
        "specialPad": [],
    }


def _oval_pad_mm(
    cx_mm: float,
    cy_mm: float,
    w_mm: float,
    h_mm: float,
    net: str | None,
    *,
    layer: int = 12,
    rotation: float = 0.0,
) -> dict[str, Any]:
    return {
        "primitiveType": "Pad",
        "layer": layer,
        "x": cx_mm * MM_TO_MIL,
        "y": cy_mm * MM_TO_MIL,
        "rotation": rotation,
        "pad": ["OVAL", w_mm * MM_TO_MIL, h_mm * MM_TO_MIL],
        "net": net,
        "hole": ["ROUND", 0.8 * MM_TO_MIL] if layer == 12 else None,
        "metallization": True,
        "specialPad": [],
    }


def _line_mm(
    x1_mm: float,
    y1_mm: float,
    x2_mm: float,
    y2_mm: float,
    width_mm: float,
    net: str | None,
    *,
    layer: int = 1,
) -> dict[str, Any]:
    return {
        "primitiveType": "Line",
        "layer": layer,
        "startX": x1_mm * MM_TO_MIL,
        "startY": y1_mm * MM_TO_MIL,
        "endX": x2_mm * MM_TO_MIL,
        "endY": y2_mm * MM_TO_MIL,
        "lineWidth": width_mm * MM_TO_MIL,
        "net": net,
    }


def _via_mm(
    cx_mm: float,
    cy_mm: float,
    diameter_mm: float,
    net: str | None,
) -> dict[str, Any]:
    return {
        "primitiveType": "Via",
        "layer": 12,
        "x": cx_mm * MM_TO_MIL,
        "y": cy_mm * MM_TO_MIL,
        "diameter": diameter_mm * MM_TO_MIL,
        "net": net,
    }


def _make_pcb(
    name: str,
    *,
    pads: list[dict[str, Any]],
    lines: list[dict[str, Any]] | None = None,
    vias: list[dict[str, Any]] | None = None,
    width_mm: float = 60.0,
    height_mm: float = 40.0,
) -> dict[str, Any]:
    return {
        "name": name,
        "uuid": f"uuid-{name.lower()}",
        "pads": list(pads),
        "lines": list(lines) if lines else [],
        "vias": list(vias) if vias else [],
        "arcs": [],
        "polylines": [_rect_polyline_mm(0.0, 0.0, width_mm, height_mm, layer=11)],
        "fills": [],
        "pours": [],
        "poureds": [],
        "regions": [],
    }


def _make_two_group_pcb_simple(
    gap_mm: float = 4.0,
    *,
    name: str = "PCB1",
) -> dict[str, Any]:
    """构造两组单层合成 PCB：lv (LV_A) 与 hv (HV_A, HV_B) 边到边最小间隙精确为 gap_mm。

    - LV_A 焊盘中心 (10.0, 15.0)，宽 2.0×2.0mm -> 右边缘 x = 11.0mm
    - HV_A 焊盘中心 (11.0 + gap_mm + 1.0, 15.0)，宽 2.0×2.0mm -> 左边缘 x = 11.0 + gap_mm
    - HV_A 走线连向右方，HV_B 焊盘与过孔位于更右侧，不早于 HV_A 接触 LV_A。
    """
    hv_a_cx = 11.0 + gap_mm + 1.0
    pads = [
        _rect_pad_mm(10.0, 15.0, 2.0, 2.0, "LV_A", layer=1),
        _rect_pad_mm(hv_a_cx, 15.0, 2.0, 2.0, "HV_A", layer=1),
        _rect_pad_mm(hv_a_cx + 6.0, 15.0, 2.0, 2.0, "HV_B", layer=1),
    ]
    lines = [
        _line_mm(hv_a_cx, 15.0, hv_a_cx + 3.0, 15.0, 0.5, "HV_A", layer=1),
    ]
    vias = [
        _via_mm(hv_a_cx + 6.0, 20.0, 1.0, "HV_B"),
    ]
    return _make_pcb(name, pads=pads, lines=lines, vias=vias)


def _write_two_group_spec(
    tmp_path: Path,
    *,
    groups: dict[str, list[str]] | None = None,
    pairs: list[dict[str, Any]] | None = None,
    mutants: list[dict[str, Any]] | None = None,
    min_kill_rate: float = 1.0,
    filename: str = "spec.yaml",
) -> Path:
    doc = yaml.safe_load(CASE1_SPEC_YAML)
    doc["l4"] = {
        "groups": groups
        if groups is not None
        else {"lv": ["LV_A"], "hv": ["HV_A", "HV_B"]},
        "pairs": pairs
        if pairs is not None
        else [
            {
                "group_a": "lv",
                "group_b": "hv",
                "min_clearance_mm": 2.0,
                "min_creepage_mm": 2.5,
                "source": "测试用示例值，非任何标准数值",
            }
        ],
    }
    doc["l6"] = {
        "min_kill_rate": min_kill_rate,
        "mutants": mutants
        if mutants is not None
        else [
            {
                "id": "M3_CLEARANCE_SHRINK",
                "category": "clearance_shrink",
                "summary": "把负载侧（hv）铜皮整体平移靠近低压侧，使 lv–hv 最小间距缩到 1.0mm",
                "target": {"group_a": "lv", "group_b": "hv", "to_mm": 1.0},
                "expected_layer": "L4",
            }
        ],
    }
    spec_file = tmp_path / filename
    spec_file.write_text(
        yaml.safe_dump(doc, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return spec_file


def test_clearance_shrink_normal_caught_by_l4_and_evidence_recorded(tmp_path: Path):
    """正常平移后 L4 报 FAIL 被抓到，记录完整证据，且原始 raw 不被修改。"""
    spec_file = _write_two_group_spec(tmp_path)
    raw = _make_case1_raw(pcb_geometry=[_make_two_group_pcb_simple(gap_mm=4.0)])
    raw_before = copy.deepcopy(raw)

    result = l6.run(raw, spec_file, lambda: "hash_fixed")

    assert raw == raw_before
    assert "clearance_shrink" in l6.VALID_CATEGORIES
    assert "clearance_shrink 在内存中平移 PCB 几何" in l6.SCOPE_NOTE
    assert "clearance_shrink 在内存中平移 PCB 几何" in result.details["note"]

    assert result.status == "PASS"
    assert result.reasons == []
    assert result.conditionals == []
    assert result.kill_rate == 1.0
    assert result.details["counts"] == {
        "total": 1,
        "valid": 1,
        "killed": 1,
        "not_applicable": 0,
        "invalid": 0,
    }

    m3 = result.details["mutants"][0]
    assert m3["id"] == "M3_CLEARANCE_SHRINK"
    assert m3["status"] == "KILLED"
    assert m3["killed"] is True
    assert m3["caught_by_layer_error_only"] is False
    assert m3["not_applicable_reason"] is None
    assert m3["invalid_reason"] is None

    l4_hits = [hit for hit in m3["caught_by"] if hit["layer"] == "L4"]
    assert len(l4_hits) == 1
    assert l4_hits[0]["kind"] == "rule"
    assert any("1.000 mm" in r and "电气间隙" in r for r in l4_hits[0]["reasons"])

    ev = m3["evidence"]
    assert ev is not None
    assert ev["d_before_mm"] == pytest.approx(4.0, abs=1e-4)
    assert ev["to_mm"] == pytest.approx(1.0, abs=1e-6)
    assert ev["shift_mm"] == pytest.approx(3.0, abs=1e-4)
    assert ev["direction"][0] == pytest.approx(-1.0, abs=1e-5)
    assert ev["direction"][1] == pytest.approx(0.0, abs=1e-5)
    assert ev["shifted_nets"] == ["HV_A", "HV_B"]
    assert ev["shifted_primitive_count"] == 4
    assert ev["shifted_primitives_by_type"] == {"pads": 2, "lines": 1, "vias": 1}
    assert len(ev["pcbs"]) == 1
    assert ev["pcbs"][0]["pcb"] == "PCB1"
    assert ev["pcbs"][0]["layer"] == 1


def test_clearance_shrink_recomputed_l4_distance_matches_to_mm_diagonal_multilayer(
    tmp_path: Path,
):
    """含旋转焊盘、椭圆/跑道通孔焊盘、双层走线与过孔的斜向布局：平移后 L4 重算最小间距 ≈ to_mm（容差 0.01mm）。"""
    # 构造斜向 3-4-5 几何：
    # - LV_TOP：圆焊盘中心 (10.0, 10.0)，半径 1.0mm
    # - HV_TOP：圆焊盘中心 (13.0, 14.0)，半径 1.0mm -> 中心距 5.0mm，边到边距离 3.0mm，单位向量 (-0.6, -0.8)
    # - 额外加入：顶层旋转 RECT 焊盘、层 12 OVAL 通孔焊盘、底层 ELLIPSE 焊盘、顶/底层走线、过孔（位于更远处）
    #   确保层 12 焊盘与过孔只平移一次、形状/旋转/网络不变。
    pcb = _make_pcb(
        "DIAG_PCB",
        pads=[
            _ellipse_pad_mm(10.0, 10.0, 2.0, 2.0, "LV_TOP", layer=1),
            _rect_pad_mm(10.0, 10.0, 2.0, 2.0, "LV_BOT", layer=2, rotation=30.0),
            _ellipse_pad_mm(13.0, 14.0, 2.0, 2.0, "HV_TOP", layer=1),
            _rect_pad_mm(25.0, 25.0, 3.0, 1.5, "HV_TOP", layer=1, rotation=45.0),
            _oval_pad_mm(28.0, 26.0, 3.0, 1.6, "HV_MIX", layer=12, rotation=20.0),
            _ellipse_pad_mm(22.0, 24.0, 2.0, 1.2, "HV_MIX", layer=2, rotation=15.0),
        ],
        lines=[
            _line_mm(13.0, 14.0, 25.0, 25.0, 0.5, "HV_TOP", layer=1),
            _line_mm(22.0, 24.0, 28.0, 26.0, 0.6, "HV_MIX", layer=2),
        ],
        vias=[
            _via_mm(24.0, 22.0, 1.2, "HV_MIX"),
        ],
    )
    spec_file = _write_two_group_spec(
        tmp_path,
        groups={"lv": ["LV_TOP", "LV_BOT"], "hv": ["HV_TOP", "HV_MIX"]},
        pairs=[
            {
                "group_a": "lv",
                "group_b": "hv",
                "min_clearance_mm": 2.0,
                "min_creepage_mm": 2.0,
                "source": "测试用示例值，非任何标准数值",
            }
        ],
        mutants=[
            {
                "id": "M3_DIAG",
                "category": "clearance_shrink",
                "summary": "斜向缩小 lv–hv 间距到 0.75mm",
                "target": {"group_a": "lv", "group_b": "hv", "to_mm": 0.75},
                "expected_layer": "L4",
            }
        ],
    )

    l4_before = l4.run([pcb], spec_file, [])
    assert l4_before.status == "PASS"
    assert l4_before.details["pairs"][0]["measured_min_clearance_mm"] == pytest.approx(
        3.0, abs=0.01
    )

    l4_spec, _, _, l4_errs = l4._load_spec(spec_file)
    assert l4_spec is not None and not l4_errs

    raw_copy = _make_case1_raw(pcb_geometry=[copy.deepcopy(pcb)])
    outcome = l6._apply_clearance_shrink(
        raw_copy,
        {"group_a": "lv", "group_b": "hv", "to_mm": 0.75},
        l4_spec,
    )
    assert outcome.status == "APPLIED"
    assert outcome.evidence is not None
    assert outcome.evidence["d_before_mm"] == pytest.approx(3.0, abs=0.01)
    assert outcome.evidence["shift_mm"] == pytest.approx(2.25, abs=0.01)
    ux, uy = outcome.evidence["direction"]
    assert math.hypot(ux, uy) == pytest.approx(1.0, abs=1e-5)
    # 128 边形近似圆（quad_segs=32）在 53.13° 附近的最近顶点方向与解析 (-0.6, -0.8) 偏差 < 0.01
    assert ux == pytest.approx(-0.6, abs=0.01)
    assert uy == pytest.approx(-0.8, abs=0.01)
    assert outcome.evidence["shifted_nets"] == ["HV_MIX", "HV_TOP"]
    # hv 图元：4 个焊盘（含 layer 12 通孔焊盘仅计一次）+ 2 条走线 + 1 个过孔 = 7
    assert outcome.evidence["shifted_primitive_count"] == 7
    assert outcome.evidence["shifted_primitives_by_type"] == {
        "pads": 4,
        "lines": 2,
        "vias": 1,
    }

    # 用 L4 重新计算平移后的最小间隙，容差 0.01mm
    l4_after = l4.run(raw_copy["pcb_geometry"], spec_file, [])
    assert l4_after.status == "FAIL"
    assert l4_after.details["pairs"][0]["measured_min_clearance_mm"] == pytest.approx(
        0.75, abs=0.01
    )

    # 校验只平移坐标、不改网络/形状/旋转/宽度，且 lv 组与板框原封不动
    mutated_pcb = raw_copy["pcb_geometry"][0]
    assert mutated_pcb["polylines"] == pcb["polylines"]
    for idx in (0, 1):
        assert mutated_pcb["pads"][idx] == pcb["pads"][idx]
    shift_mm = outcome.evidence["shift_mm"]
    dx_expected_mil = (ux * shift_mm) / l4.MIL_TO_MM
    dy_expected_mil = (uy * shift_mm) / l4.MIL_TO_MM
    for idx in (2, 3, 4, 5):
        orig = pcb["pads"][idx]
        shifted = mutated_pcb["pads"][idx]
        assert shifted["net"] == orig["net"]
        assert shifted["pad"] == orig["pad"]
        assert shifted["rotation"] == orig["rotation"]
        assert shifted["layer"] == orig["layer"]
        assert shifted["x"] - orig["x"] == pytest.approx(dx_expected_mil, abs=0.1)
        assert shifted["y"] - orig["y"] == pytest.approx(dy_expected_mil, abs=0.1)
    for orig_line, shifted_line in zip(pcb["lines"], mutated_pcb["lines"]):
        assert shifted_line["net"] == orig_line["net"]
        assert shifted_line["lineWidth"] == orig_line["lineWidth"]
        assert shifted_line["startX"] - orig_line["startX"] == pytest.approx(
            dx_expected_mil, abs=0.1
        )
        assert shifted_line["startY"] - orig_line["startY"] == pytest.approx(
            dy_expected_mil, abs=0.1
        )
        assert shifted_line["endX"] - orig_line["endX"] == pytest.approx(
            dx_expected_mil, abs=0.1
        )
        assert shifted_line["endY"] - orig_line["endY"] == pytest.approx(
            dy_expected_mil, abs=0.1
        )
    for orig_via, shifted_via in zip(pcb["vias"], mutated_pcb["vias"]):
        assert shifted_via["net"] == orig_via["net"]
        assert shifted_via["diameter"] == orig_via["diameter"]
        assert shifted_via["x"] - orig_via["x"] == pytest.approx(dx_expected_mil, abs=0.1)
        assert shifted_via["y"] - orig_via["y"] == pytest.approx(dy_expected_mil, abs=0.1)


def test_clearance_shrink_bottom_layer_governs_and_recomputed_clearance_exact(
    tmp_path: Path,
):
    """底层间距小于顶层时，以底层最小间隙为准平移，使平移后双层全局最小间隙 ≈ to_mm。"""
    pcb = _make_pcb(
        "BOT_GOV_PCB",
        pads=[
            # 顶层间距 6.0mm（x∈[9,11] 与 x∈[17,19]）
            _rect_pad_mm(10.0, 15.0, 2.0, 2.0, "LV_A", layer=1),
            _rect_pad_mm(18.0, 15.0, 2.0, 2.0, "HV_A", layer=1),
            # 底层间距 3.0mm（x∈[9,11] 与 x∈[14,16]）
            _rect_pad_mm(10.0, 15.0, 2.0, 2.0, "LV_A", layer=2),
            _rect_pad_mm(15.0, 15.0, 2.0, 2.0, "HV_A", layer=2),
        ],
    )
    spec_file = _write_two_group_spec(
        tmp_path,
        groups={"lv": ["LV_A"], "hv": ["HV_A"]},
        pairs=[
            {
                "group_a": "lv",
                "group_b": "hv",
                "min_clearance_mm": 2.0,
                "min_creepage_mm": 2.0,
                "source": "测试用示例值，非任何标准数值",
            }
        ],
        mutants=[
            {
                "id": "M3_BOT",
                "category": "clearance_shrink",
                "summary": "底层主导缩到 1.0mm",
                "target": {"group_a": "lv", "group_b": "hv", "to_mm": 1.0},
                "expected_layer": "L4",
            }
        ],
    )
    l4_spec, _, _, _ = l4._load_spec(spec_file)
    raw_copy = _make_case1_raw(pcb_geometry=[copy.deepcopy(pcb)])
    outcome = l6._apply_clearance_shrink(
        raw_copy,
        {"group_a": "lv", "group_b": "hv", "to_mm": 1.0},
        l4_spec,
    )
    assert outcome.status == "APPLIED"
    assert outcome.evidence is not None
    assert outcome.evidence["d_before_mm"] == pytest.approx(3.0, abs=1e-4)
    assert outcome.evidence["shift_mm"] == pytest.approx(2.0, abs=1e-4)
    assert outcome.evidence["pcbs"][0]["layer"] == 2

    l4_after = l4.run(raw_copy["pcb_geometry"], spec_file, [])
    assert l4_after.status == "FAIL"
    assert l4_after.details["pairs"][0]["measured_min_clearance_mm"] == pytest.approx(
        1.0, abs=0.01
    )


def test_clearance_shrink_multi_pcb_independent_shift(tmp_path: Path):
    """多块 PCB 各自独立计算最近点并平移，平移后每块 PCB 间距均 ≈ to_mm。"""
    # PCB1：沿 X 方向间距 5.0mm
    pcb1 = _make_two_group_pcb_simple(gap_mm=5.0, name="PCB1")
    # PCB2：沿 Y 方向间距 3.0mm（LV_A 在 y∈[9,11]，HV_A 在 y∈[14,16]）
    pcb2 = _make_pcb(
        "PCB2",
        pads=[
            _rect_pad_mm(20.0, 10.0, 2.0, 2.0, "LV_A", layer=1),
            _rect_pad_mm(20.0, 15.0, 2.0, 2.0, "HV_A", layer=1),
            _rect_pad_mm(30.0, 25.0, 2.0, 2.0, "HV_B", layer=1),
        ],
    )
    spec_file = _write_two_group_spec(tmp_path)
    l4_spec, _, _, _ = l4._load_spec(spec_file)

    raw_copy = _make_case1_raw(pcb_geometry=[copy.deepcopy(pcb1), copy.deepcopy(pcb2)])
    outcome = l6._apply_clearance_shrink(
        raw_copy,
        {"group_a": "lv", "group_b": "hv", "to_mm": 1.0},
        l4_spec,
    )
    assert outcome.status == "APPLIED"
    assert outcome.evidence is not None
    assert len(outcome.evidence["pcbs"]) == 2
    by_pcb = {item["pcb"]: item for item in outcome.evidence["pcbs"]}
    assert by_pcb["PCB1"]["d_before_mm"] == pytest.approx(5.0, abs=1e-4)
    assert by_pcb["PCB1"]["shift_mm"] == pytest.approx(4.0, abs=1e-4)
    assert by_pcb["PCB1"]["direction"] == [pytest.approx(-1.0, abs=1e-5), pytest.approx(0.0, abs=1e-5)]
    assert by_pcb["PCB2"]["d_before_mm"] == pytest.approx(3.0, abs=1e-4)
    assert by_pcb["PCB2"]["shift_mm"] == pytest.approx(2.0, abs=1e-4)
    assert by_pcb["PCB2"]["direction"] == [pytest.approx(0.0, abs=1e-5), pytest.approx(-1.0, abs=1e-5)]
    assert outcome.evidence["shifted_primitive_count"] == 4 + 2

    # 两块 PCB 分别由 L4 验证间距均 ≈ 1.0mm
    l4_after = l4.run(raw_copy["pcb_geometry"], spec_file, [])
    assert l4_after.status == "FAIL"
    for pcb_name in ("PCB1", "PCB2"):
        pcb_clrs = [
            row["clearance_mm"]
            for row in l4_after.details["net_pairs"]
            if row["pcb"] == pcb_name
            and {row["group_a"], row["group_b"]} == {"lv", "hv"}
        ]
        assert min(pcb_clrs) == pytest.approx(1.0, abs=0.01)

    # 完整 L6 流程通过
    res = l6.run(
        _make_case1_raw(pcb_geometry=[pcb1, pcb2]),
        spec_file,
        lambda: "hash_fixed",
    )
    assert res.status == "PASS"
    assert res.kill_rate == 1.0
    assert res.details["mutants"][0]["status"] == "KILLED"


@pytest.mark.parametrize("gap_mm", [1.0, 0.8], ids=["d_eq_to_mm", "d_lt_to_mm"])
def test_clearance_shrink_not_applicable_when_d_le_to_mm(tmp_path: Path, gap_mm: float):
    """实测间距 d <= to_mm 时，变异判 NOT_APPLICABLE 且不计入击杀率分母。"""
    spec_file = _write_two_group_spec(
        tmp_path,
        pairs=[
            {
                "group_a": "lv",
                "group_b": "hv",
                "min_clearance_mm": 0.5,
                "min_creepage_mm": 0.5,
                "source": "测试用示例值，非任何标准数值",
            }
        ],
        mutants=[
            {
                "id": "M3_CLEARANCE_SHRINK",
                "category": "clearance_shrink",
                "summary": "尝试将已 <= 1.0mm 的间距缩到 1.0mm",
                "target": {"group_a": "lv", "group_b": "hv", "to_mm": 1.0},
                "expected_layer": "L4",
            },
            {
                "id": "M4_BOM_NO_LCSC",
                "category": "bom_clear_lcsc",
                "summary": "去掉 R1 的立创编号",
                "target": {"designator": "R1"},
                "expected_layer": "L1",
            },
        ],
    )
    raw = _make_case1_raw(pcb_geometry=[_make_two_group_pcb_simple(gap_mm=gap_mm)])

    result = l6.run(raw, spec_file, lambda: "hash_fixed")

    assert result.status == "PASS"
    assert result.conditionals == []
    assert result.kill_rate == 1.0
    assert result.details["counts"] == {
        "total": 2,
        "valid": 1,
        "killed": 1,
        "not_applicable": 1,
        "invalid": 0,
    }
    by_id = {item["id"]: item for item in result.details["mutants"]}
    m3 = by_id["M3_CLEARANCE_SHRINK"]
    assert m3["status"] == "NOT_APPLICABLE"
    assert m3["killed"] is False
    assert m3["layers"] is None
    assert m3["invalid_reason"] is None
    assert m3["not_applicable_reason"]
    assert "不大于" in m3["not_applicable_reason"]
    assert "1.0000" in m3["not_applicable_reason"]
    assert m3["evidence"]["d_before_mm"] == pytest.approx(gap_mm, abs=1e-4)
    assert m3["evidence"]["to_mm"] == pytest.approx(1.0, abs=1e-6)
    assert m3["evidence"]["shift_mm"] == 0.0
    assert m3["evidence"]["shifted_primitive_count"] == 0


def test_clearance_shrink_pair_order_independent(tmp_path: Path):
    """target.group_a/group_b 顺序与 l4.pairs 相反时仍合法，且平移 target.group_b。"""
    spec_file = _write_two_group_spec(
        tmp_path,
        pairs=[
            {
                "group_a": "lv",
                "group_b": "hv",
                "min_clearance_mm": 2.0,
                "min_creepage_mm": 2.0,
                "source": "测试用示例值，非任何标准数值",
            }
        ],
        mutants=[
            {
                "id": "M3_REVERSED",
                "category": "clearance_shrink",
                "summary": "顺序反写：把 lv 移向 hv",
                "target": {"group_a": "hv", "group_b": "lv", "to_mm": 1.0},
                "expected_layer": "L4",
            }
        ],
    )
    raw = _make_case1_raw(pcb_geometry=[_make_two_group_pcb_simple(gap_mm=4.0)])

    result = l6.run(raw, spec_file, lambda: "hash_fixed")

    assert result.status == "PASS"
    assert result.kill_rate == 1.0
    m3 = result.details["mutants"][0]
    assert m3["status"] == "KILLED"
    ev = m3["evidence"]
    # lv 在左侧、hv 在右侧，把 lv 移向 hv 的方向向量为 (+1, 0)
    assert ev["direction"][0] == pytest.approx(1.0, abs=1e-5)
    assert ev["direction"][1] == pytest.approx(0.0, abs=1e-5)
    assert ev["shifted_nets"] == ["LV_A"]
    assert ev["shifted_primitive_count"] == 1


@pytest.mark.parametrize(
    ("spec_mutator", "expected_snippet"),
    [
        pytest.param(
            lambda doc: doc["l6"]["mutants"][0]["target"].__setitem__(
                "group_a", "no_such_group"
            ),
            "group_a",
            id="unknown_group_a",
        ),
        pytest.param(
            lambda doc: doc["l6"]["mutants"][0]["target"].__setitem__(
                "group_b", "no_such_group"
            ),
            "group_b",
            id="unknown_group_b",
        ),
        pytest.param(
            lambda doc: doc["l6"]["mutants"][0]["target"].__setitem__("group_b", "lv"),
            "不能相同",
            id="same_group",
        ),
        pytest.param(
            lambda doc: doc["l4"].__setitem__("pairs", []),
            "l4.pairs",
            id="pair_missing_in_l4_pairs",
        ),
        pytest.param(
            lambda doc: (
                doc["l4"]["groups"].__setitem__("mid", ["MID_A"]),
                doc["l4"].__setitem__(
                    "pairs",
                    [
                        {
                            "group_a": "lv",
                            "group_b": "mid",
                            "min_clearance_mm": 2.0,
                            "min_creepage_mm": 2.0,
                            "source": "测试用示例值",
                        }
                    ],
                ),
            ),
            "l4.pairs",
            id="pair_not_matching_l4_pairs",
        ),
        pytest.param(
            lambda doc: doc["l6"]["mutants"][0]["target"].__setitem__("to_mm", 0),
            "to_mm",
            id="to_mm_zero",
        ),
        pytest.param(
            lambda doc: doc["l6"]["mutants"][0]["target"].__setitem__("to_mm", -0.5),
            "to_mm",
            id="to_mm_negative",
        ),
        pytest.param(
            lambda doc: doc["l6"]["mutants"][0]["target"].__setitem__("to_mm", True),
            "to_mm",
            id="to_mm_bool",
        ),
        pytest.param(
            lambda doc: doc["l6"]["mutants"][0]["target"].__setitem__(
                "to_mm", float("inf")
            ),
            "to_mm",
            id="to_mm_inf",
        ),
        pytest.param(
            lambda doc: doc["l6"]["mutants"][0]["target"].pop("to_mm"),
            "to_mm",
            id="to_mm_missing",
        ),
        pytest.param(
            lambda doc: doc.pop("l4"),
            "l4",
            id="missing_l4_section",
        ),
    ],
)
def test_clearance_shrink_invalid_spec_returns_l6_error(
    tmp_path: Path, spec_mutator: Any, expected_snippet: str
):
    """组名不在 l4.groups、配对不在 l4.pairs、to_mm 非正有限数或缺 l4 段时均报 L6 ERROR。"""
    base_spec = _write_two_group_spec(tmp_path, filename="base.yaml")
    doc = yaml.safe_load(base_spec.read_text(encoding="utf-8"))
    spec_mutator(doc)
    bad_spec = tmp_path / "bad_spec.yaml"
    bad_spec.write_text(
        yaml.safe_dump(doc, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )

    raw = _make_case1_raw(pcb_geometry=[_make_two_group_pcb_simple(gap_mm=4.0)])
    result = l6.run(raw, bad_spec, lambda: "hash_fixed")

    assert result.status == "ERROR"
    assert result.reasons
    assert any(
        reason.startswith("[L6] ") and expected_snippet in reason
        for reason in result.reasons
    )


def test_clearance_shrink_disabled_l4_survives_and_arbitrates_unverified_checker(
    tmp_path: Path,
):
    """屏蔽 L4 检查器时 clearance_shrink 变异逃逸，触发 UNVERIFIED_CHECKER。"""
    spec_file = _write_two_group_spec(tmp_path)
    raw = _make_case1_raw(pcb_geometry=[_make_two_group_pcb_simple(gap_mm=4.0)])

    result = l6.run(
        raw,
        spec_file,
        lambda: "hash_fixed",
        _disabled_layers=frozenset({"L4"}),
    )

    assert result.status == "FAIL"
    assert result.kill_rate == 0.0
    m3 = result.details["mutants"][0]
    assert m3["status"] == "SURVIVED"
    assert m3["killed"] is False
    assert m3["evidence"]["shift_mm"] == pytest.approx(3.0, abs=1e-4)

    decision = arbitrate(
        Evidence(
            l1_passed=True,
            min_kill_rate=result.min_kill_rate,
            kill_rate=result.kill_rate,
        )
    )
    assert decision.verdict is Verdict.UNVERIFIED_CHECKER


def test_clearance_shrink_baseline_already_fail_still_killed_when_shrunk(
    tmp_path: Path,
):
    """基线 L4 已 FAIL（如加严门限 6mm 而实测 4mm），缩到 1.0mm 后产生新违规仍能被 L4 抓到。"""
    spec_file = _write_two_group_spec(
        tmp_path,
        pairs=[
            {
                "group_a": "lv",
                "group_b": "hv",
                "min_clearance_mm": 6.0,
                "min_creepage_mm": 8.0,
                "source": "测试用示例值，非任何标准数值",
            }
        ],
    )
    raw = _make_case1_raw(pcb_geometry=[_make_two_group_pcb_simple(gap_mm=4.0)])

    result = l6.run(raw, spec_file, lambda: "hash_fixed")

    assert result.details["baseline"]["L4"]["status"] == "FAIL"
    assert result.status == "PASS"
    assert result.kill_rate == 1.0
    m3 = result.details["mutants"][0]
    assert m3["status"] == "KILLED"
    assert any(hit["layer"] == "L4" and hit["kind"] == "rule" for hit in m3["caught_by"])


def test_case1_m3_not_applicable_remains_compatible():
    """案例 1 spec 中 M3 声明为 not_applicable（单电压组），加入 clearance_shrink 后保持兼容。"""
    result = l6.run(_make_case1_raw(), CASE1_SPEC_PATH, lambda: "hash_fixed")

    assert result.status == "PASS"
    assert result.kill_rate == 1.0
    by_id = {item["id"]: item for item in result.details["mutants"]}
    assert by_id["M3_CLEARANCE_SHRINK"]["status"] == "NOT_APPLICABLE"
    assert by_id["M3_CLEARANCE_SHRINK"]["evidence"] is None


def test_clearance_shrink_no_same_layer_copper_is_not_applicable(tmp_path: Path):
    """两组铜皮分处顶层与底层（无同层共面铜皮）时，变异判 NOT_APPLICABLE。"""
    pcb = _make_pcb(
        "SPLIT_LAYER_PCB",
        pads=[
            _rect_pad_mm(10.0, 15.0, 2.0, 2.0, "LV_A", layer=1),
            _rect_pad_mm(20.0, 15.0, 2.0, 2.0, "HV_A", layer=2),
            _rect_pad_mm(30.0, 15.0, 2.0, 2.0, "HV_B", layer=2),
        ],
    )
    spec_file = _write_two_group_spec(
        tmp_path,
        mutants=[
            {
                "id": "M3_CLEARANCE_SHRINK",
                "category": "clearance_shrink",
                "summary": "无同层共面铜皮时尝试缩间距",
                "target": {"group_a": "lv", "group_b": "hv", "to_mm": 1.0},
                "expected_layer": "L4",
            },
            {
                "id": "M4_BOM_NO_LCSC",
                "category": "bom_clear_lcsc",
                "summary": "去掉 R1 的立创编号",
                "target": {"designator": "R1"},
                "expected_layer": "L1",
            },
        ],
    )
    res = l6.run(_make_case1_raw(pcb_geometry=[pcb]), spec_file, lambda: "hash_fixed")

    assert res.status == "PASS"
    assert res.kill_rate == 1.0
    by_id = {item["id"]: item for item in res.details["mutants"]}
    m3 = by_id["M3_CLEARANCE_SHRINK"]
    assert m3["status"] == "NOT_APPLICABLE"
    assert m3["not_applicable_reason"] and "无同层共面铜皮" in m3["not_applicable_reason"]


def test_clearance_shrink_exact_rect_diagonal_direction_and_multi_pcb_na(tmp_path: Path):
    """直角焊盘斜向顶点（3-4-5 三角形）方向向量精确为 (-0.6, -0.8)；多板中任一板 d <= to_mm 时判 NOT_APPLICABLE。"""
    # LV_A 右上角 (11.0, 11.0)，HV_A 左下角 (14.0, 15.0) -> 精确距离 5.0mm，方向 (-0.6, -0.8)
    diag_pcb = _make_pcb(
        "RECT_DIAG",
        pads=[
            _rect_pad_mm(10.0, 10.0, 2.0, 2.0, "LV_A", layer=1),
            _rect_pad_mm(15.0, 16.0, 2.0, 2.0, "HV_A", layer=1),
            _rect_pad_mm(25.0, 25.0, 2.0, 2.0, "HV_B", layer=1),
        ],
    )
    spec_file = _write_two_group_spec(tmp_path)
    l4_spec, _, _, _ = l4._load_spec(spec_file)
    raw_copy = _make_case1_raw(pcb_geometry=[copy.deepcopy(diag_pcb)])
    outcome = l6._apply_clearance_shrink(
        raw_copy,
        {"group_a": "lv", "group_b": "hv", "to_mm": 1.0},
        l4_spec,
    )
    assert outcome.status == "APPLIED"
    assert outcome.evidence is not None
    assert outcome.evidence["d_before_mm"] == pytest.approx(5.0, abs=1e-5)
    assert outcome.evidence["shift_mm"] == pytest.approx(4.0, abs=1e-5)
    assert outcome.evidence["direction"] == [
        pytest.approx(-0.6, abs=1e-5),
        pytest.approx(-0.8, abs=1e-5),
    ]
    l4_after = l4.run(raw_copy["pcb_geometry"], spec_file, [])
    assert l4_after.details["pairs"][0]["measured_min_clearance_mm"] == pytest.approx(
        1.0, abs=0.01
    )

    # 多板：PCB1 间距 5.0mm，PCB2 间距 0.8mm <= 1.0mm -> NOT_APPLICABLE
    narrow_pcb = _make_two_group_pcb_simple(gap_mm=0.8, name="NARROW_PCB")
    na_outcome = l6._apply_clearance_shrink(
        _make_case1_raw(pcb_geometry=[copy.deepcopy(diag_pcb), narrow_pcb]),
        {"group_a": "lv", "group_b": "hv", "to_mm": 1.0},
        l4_spec,
    )
    assert na_outcome.status == "NOT_APPLICABLE"
    assert na_outcome.reason and "不大于" in na_outcome.reason
    assert na_outcome.evidence["d_before_mm"] == pytest.approx(0.8, abs=1e-4)


