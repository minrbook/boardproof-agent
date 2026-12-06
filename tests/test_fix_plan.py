"""fix_plan 模块单元测试与真实 L4/L5 端到端链路测试（不依赖 lceda-pro / ngspice）。"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

from boardproof import fix_plan, l4, l5
from boardproof.layers import format_layer, is_layer_id

MM_TO_MIL = 1.0 / 0.0254


def _rect_polyline_mm(
    x0_mm: float, y0_mm: float, x1_mm: float, y1_mm: float, *, layer: int = 11
) -> dict[str, Any]:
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
    net: str,
    *,
    layer: int = 1,
) -> dict[str, Any]:
    return {
        "primitiveType": "Pad",
        "layer": layer,
        "x": cx_mm * MM_TO_MIL,
        "y": cy_mm * MM_TO_MIL,
        "rotation": 0.0,
        "pad": ["RECT", w_mm * MM_TO_MIL, h_mm * MM_TO_MIL, 0],
        "net": net,
        "hole": None,
        "metallization": True,
        "specialPad": [],
    }


def _line_mm(
    x1_mm: float,
    y1_mm: float,
    x2_mm: float,
    y2_mm: float,
    width_mm: float,
    net: str,
    *,
    layer: int = 1,
) -> dict[str, Any]:
    return {
        "primitiveType": "Line",
        "net": net,
        "layer": layer,
        "startX": x1_mm * MM_TO_MIL,
        "startY": y1_mm * MM_TO_MIL,
        "endX": x2_mm * MM_TO_MIL,
        "endY": y2_mm * MM_TO_MIL,
        "lineWidth": width_mm * MM_TO_MIL,
    }


def _make_lv_hv_board_geometry() -> list[dict[str, Any]]:
    """构造合成 lv/hv 两组 PCB：边到边间隙 4.0mm，hv 走线宽 0.254mm（10mil）、长 50mm。"""
    return [
        {
            "name": "PCB_LV_HV",
            "uuid": "pcb-lv-hv-uuid",
            "pads": [
                # lv 焊盘中心 (15.0, 15.0)，1x1mm -> 右边缘 x = 15.5mm
                _rect_pad_mm(15.0, 15.0, 1.0, 1.0, "LV_NET", layer=1),
                # hv 焊盘中心 (20.0, 15.0)，1x1mm -> 左边缘 x = 19.5mm，边到边距离 4.0mm
                _rect_pad_mm(20.0, 15.0, 1.0, 1.0, "HV_NET", layer=1),
            ],
            "lines": [
                # lv 走线向左延伸 10mm，宽 0.254mm（10mil）
                _line_mm(5.0, 15.0, 15.0, 15.0, 0.254, "LV_NET", layer=1),
                # hv 走线向右延伸 50mm，宽 0.254mm（10mil），在 3A 下触发 L5 WARN
                _line_mm(20.0, 15.0, 70.0, 15.0, 0.254, "HV_NET", layer=1),
            ],
            "vias": [],
            "arcs": [],
            "polylines": [_rect_polyline_mm(0.0, 0.0, 80.0, 40.0, layer=11)],
            "fills": [],
            "pours": [],
            "poureds": [],
            "regions": [],
        }
    ]


def test_layers_helper_validation_and_format() -> None:
    """layers.is_layer_id 仅接受正整数 int，拒绝 bool/str/float/<=0/None。"""
    for valid in (1, 2, 11, 12, 15):
        assert is_layer_id(valid) is True
        assert format_layer(valid) == f"层 {valid}"

    for invalid in ("1", "F.Cu", True, False, 0, -1, 1.0, None, [1]):
        assert is_layer_id(invalid) is False
        with pytest.raises(ValueError):
            format_layer(invalid)


def test_l1_bom_and_pcb_drc_and_designator_split() -> None:
    """L1 BOM 缺立创编号、原理图 ERC 与 PCB DRC 候选生成及多位号拆分。"""
    layers = {
        "L1": {
            "status": "FAIL",
            "reasons": [
                "[L1] BOM 第 5 行（位号 R1）缺少立创编号（Supplier Part 为空）",
                "[L1] PCB「PCB1」DRC 未通过（state=failed，违规数=2，失败项=0，规则：Common）",
            ],
        }
    }
    items, errors = fix_plan.build_items(layers, ["bom_fill_supplier_part"])
    assert errors == []
    assert len(items) == 2

    planned, eco = fix_plan.split(items)
    assert len(planned) == 1
    assert planned[0].id == "FX01"
    assert planned[0].layer == "L1"
    assert planned[0].kind == "bom_fill_supplier_part"
    assert planned[0].target == {"designator": "R1", "bom_row": 5}
    assert planned[0].evidence_ref == "/layers/L1/reasons/0"
    assert planned[0].in_whitelist is True
    assert "R1" in planned[0].action

    assert len(eco) == 1
    assert eco[0].id == "FX02"
    assert eco[0].layer == "L1"
    assert eco[0].kind == "pcb_drc_fix"
    assert eco[0].target == {"pcb": "PCB1"}
    assert eco[0].evidence_ref == "/layers/L1/reasons/1"
    assert eco[0].in_whitelist is False
    assert "state=failed，违规数=2，失败项=0，规则：Common" in eco[0].action

    # 多位号 C1,C2 拆分为两项；原理图 ERC 与 PCB DRC 均正常映射，无错误
    layers_multi = {
        "L1": {
            "status": "FAIL",
            "reasons": [
                "[L1] BOM 第 8 行（位号 C1,C2）缺少立创编号（Supplier Part 为空）",
                "[L1] 原理图「SCH1」ERC 存在未连接引脚",
                "[L1] PCB「PCB2」DRC 未通过",
            ],
        }
    }
    multi_items, multi_errors = fix_plan.build_items(
        layers_multi, ["bom_fill_supplier_part"]
    )
    assert multi_errors == []
    assert [i.kind for i in multi_items] == [
        "bom_fill_supplier_part",
        "bom_fill_supplier_part",
        "sch_erc_fix",
        "pcb_drc_fix",
    ]
    assert [i.target for i in multi_items[:2]] == [
        {"designator": "C1", "bom_row": 8},
        {"designator": "C2", "bom_row": 8},
    ]
    assert multi_items[0].evidence_ref == "/layers/L1/reasons/0"
    assert multi_items[1].evidence_ref == "/layers/L1/reasons/0"
    assert multi_items[2].target == {"reason": "[L1] 原理图「SCH1」ERC 存在未连接引脚"}
    assert multi_items[2].action == "按官方原理图 ERC 报告人工修正：原理图「SCH1」ERC 存在未连接引脚"
    assert multi_items[3].action == "按官方 PCB DRC 报告人工修正 PCB「PCB2」的违规，改后重跑 verify"


def test_l1_unmapped_reason_fails_closed() -> None:
    """L1 FAIL 的 reason 无法映射到已知修复类别时必须失败闭合记错。"""
    layers = {
        "L1": {
            "status": "FAIL",
            "reasons": [
                "[L1] BOM 第 5 行（位号 R1）缺少立创编号（Supplier Part 为空）",
                "[L1] 未匹配的其他原因",
                "[L1] BOM 为空或未导出",
            ],
        }
    }
    items, errors = fix_plan.build_items(layers, ["bom_fill_supplier_part"])
    assert [i.kind for i in items] == ["bom_fill_supplier_part"]
    assert len(errors) == 2
    assert all(e.startswith("[FIX_PLAN]") for e in errors)
    assert any("未匹配的其他原因" in e for e in errors)
    assert any("BOM 为空或未导出" in e for e in errors)


def test_l2_voltage_and_current_assertions_pick_worst_value() -> None:
    """L2 多工况下每个失败断言只生成一项，并取偏离区间最远值。"""
    layers = {
        "L2": {
            "status": "FAIL",
            "points": [
                {
                    "vin_v": 12.0,
                    "assertions": [
                        {
                            "id": "VOUT_5V",
                            "net": "VOUT",
                            "low_v": 4.75,
                            "high_v": 5.25,
                            "op_v": 5.0,
                            "tran_min_v": 4.9,
                            "tran_max_v": 5.1,
                            "pass": True,
                        }
                    ],
                },
                {
                    "vin_v": 24.0,
                    "assertions": [
                        {
                            "id": "VOUT_5V",
                            "net": "VOUT",
                            "low_v": 4.75,
                            "high_v": 5.25,
                            "op_v": 5.3,
                            "tran_min_v": 4.5,
                            "tran_max_v": 5.6,
                            "pass": False,
                        }
                    ],
                },
            ],
        }
    }
    items, errors = fix_plan.build_items(layers, [])
    assert errors == []
    assert len(items) == 1
    item = items[0]
    assert item.layer == "L2"
    assert item.kind == "circuit_fix"
    assert item.evidence_ref == "/layers/L2/points"
    assert item.target == {
        "assertion": "VOUT_5V",
        "net": "VOUT",
        "worst_value": 5.6,
        "worst_vin_v": 24.0,
        "low": 4.75,
        "high": 5.25,
        "unit": "V",
    }
    assert "VOUT_5V" in item.action
    assert "网络 VOUT" in item.action
    assert "5.6 V" in item.action
    assert "Vin=24 V" in item.action


def test_l3_over_rated_and_over_derated_and_skip_pass_gray_or_unchecked() -> None:
    """L3 OVER_RATED 与 OVER_DERATED 按公式算 need；PASS / GRAY / UNCHECKED 不生成且不报错。"""
    layers = {
        "L3": {
            "status": "FAIL",
            "rows": [
                {
                    "designator": "R1",
                    "item": "功率",
                    "stress": 0.3,
                    "unit": "W",
                    "rated": 0.25,
                    "derated_limit": 0.125,
                    "factor": 0.5,
                    "status": "OVER_RATED",
                },
                {
                    "designator": "C1",
                    "item": "耐压",
                    "stress": 18.0,
                    "unit": "V",
                    "rated": 25.0,
                    "derated_limit": 15.0,
                    "factor": 0.6,
                    "status": "OVER_DERATED",
                },
                {
                    "designator": "R2",
                    "item": "功率",
                    "stress": 0.05,
                    "unit": "W",
                    "rated": 0.25,
                    "derated_limit": 0.125,
                    "factor": 0.5,
                    "status": "PASS",
                },
                {
                    "designator": "K1",
                    "item": "contact_current",
                    "stress": 3.0,
                    "unit": "A",
                    "rated": 10.0,
                    "derated_limit": 2.5,
                    "factor": 0.5,
                    "status": "GRAY",
                },
                {
                    "designator": "D1",
                    "item": "耐压",
                    "stress": None,
                    "unit": "V",
                    "rated": None,
                    "derated_limit": None,
                    "factor": 0.6,
                    "status": "UNCHECKED",
                },
            ],
        }
    }
    items, errors = fix_plan.build_items(layers, [])
    assert errors == []
    assert len(items) == 2

    assert items[0].kind == "part_replace_rating"
    assert items[0].evidence_ref == "/layers/L3/rows/0"
    assert items[0].target["designator"] == "R1"
    assert items[0].target["row_status"] == "OVER_RATED"
    assert items[0].target["need"] == pytest.approx(0.3)

    assert items[1].kind == "part_replace_rating"
    assert items[1].evidence_ref == "/layers/L3/rows/1"
    assert items[1].target["designator"] == "C1"
    assert items[1].target["row_status"] == "OVER_DERATED"
    assert items[1].target["need"] == pytest.approx(18.0 / 0.6)


def test_l4_clearance_only_and_both_and_skip_pass() -> None:
    """L4 仅电气间隙不足、两项均不足以及 PASS 过滤（层号统一使用 int）。"""
    layers = {
        "L4": {
            "status": "FAIL",
            "pairs": [
                {
                    "group_a": "PRI",
                    "group_b": "SEC",
                    "min_clearance_mm": 2.0,
                    "min_creepage_mm": 3.0,
                    "measured_min_clearance_mm": 1.25,
                    "measured_min_creepage_mm": 3.5,
                    "clearance_worst": {
                        "pcb": "PCB1",
                        "layer": 1,
                        "net_a": "AC_L",
                        "net_b": "GND",
                        "points": [[10.0, 20.0], [11.25, 20.0]],
                    },
                    "creepage_worst": None,
                    "status": "FAIL",
                },
                {
                    "group_a": "HV",
                    "group_b": "LV",
                    "min_clearance_mm": 2.5,
                    "min_creepage_mm": 4.0,
                    "measured_min_clearance_mm": 1.8,
                    "measured_min_creepage_mm": 3.1,
                    "clearance_worst": {
                        "pcb": "PCB1",
                        "layer": 2,
                        "net_a": "HV_BUS",
                        "net_b": "VCC_3V3",
                        "points": [[1.0, 2.0], [2.8, 2.0]],
                    },
                    "creepage_worst": {
                        "pcb": "PCB1",
                        "layer": 2,
                        "net_a": "HV_BUS",
                        "net_b": "VCC_3V3",
                        "path": [[1.0, 2.0], [2.0, 3.0], [3.5, 2.5]],
                    },
                    "status": "FAIL",
                },
                {
                    "group_a": "LV1",
                    "group_b": "LV2",
                    "min_clearance_mm": 0.5,
                    "min_creepage_mm": 0.8,
                    "measured_min_clearance_mm": 1.0,
                    "measured_min_creepage_mm": 1.2,
                    "clearance_worst": None,
                    "creepage_worst": None,
                    "status": "PASS",
                },
            ],
        }
    }
    items, errors = fix_plan.build_items(layers, [])
    assert errors == []
    assert len(items) == 2

    only_cl = items[0]
    assert only_cl.kind == "pcb_isolation_geometry"
    assert only_cl.evidence_ref == "/layers/L4/pairs/0"
    assert "电气间隙" in only_cl.action
    assert "沿面爬电" not in only_cl.action
    assert "层 1" in only_cl.action
    assert "?" not in only_cl.action
    assert only_cl.target["clearance"] is not None
    assert type(only_cl.target["clearance"]["layer"]) is int
    assert only_cl.target["clearance"]["layer"] == 1
    assert only_cl.target["creepage"] is None

    both = items[1]
    assert both.evidence_ref == "/layers/L4/pairs/1"
    assert "电气间隙" in both.action
    assert "沿面爬电" in both.action
    assert "层 2" in both.action
    assert "?" not in both.action
    assert "(1.000,2.000)->(3.500,2.500)" in both.action
    assert both.target["clearance"] is not None
    assert type(both.target["clearance"]["layer"]) is int
    assert both.target["clearance"]["layer"] == 2
    assert both.target["creepage"] is not None
    assert type(both.target["creepage"]["layer"]) is int
    assert both.target["creepage"]["layer"] == 2
    assert both.target["creepage"]["points"] == [[1.0, 2.0], [3.5, 2.5]]


def test_l5_trace_widen_formula_and_missing_thresholds_fail_closed() -> None:
    """L5 按公式精确计算所需线宽（int 层号）；门限缺失时失败闭合记错。"""
    current_a = 3.0
    nominal_v = 5.0
    length_mm = 120.0
    thickness_mm = 0.035
    rho_ohm_m = 1.68e-8
    max_drop_pct = 2.0
    max_j = 35.0

    w_j = current_a / (max_j * thickness_mm)
    w_drop = (
        current_a
        * rho_ohm_m
        * (length_mm / 1000.0)
        / ((max_drop_pct / 100.0) * nominal_v * (thickness_mm / 1000.0))
        * 1000.0
    )
    expected_need = max(w_j, w_drop)

    layers = {
        "L5": {
            "status": "WARN",
            "thresholds": {
                "max_drop_pct": max_drop_pct,
                "max_current_density_a_per_mm2": max_j,
            },
            "rows": [
                {
                    "net": "VCC_5V",
                    "layer": 1,
                    "current_a": current_a,
                    "nominal_v": nominal_v,
                    "length_mm": length_mm,
                    "min_width_mm": 0.5,
                    "thickness_mm": thickness_mm,
                    "rho_ohm_m": rho_ohm_m,
                    "drop_pct": 3.5,
                    "j_a_per_mm2": 171.4,
                    "status": "WARN",
                },
                {
                    "net": "SIG_1",
                    "layer": 1,
                    "current_a": 0.05,
                    "nominal_v": 3.3,
                    "length_mm": 20.0,
                    "min_width_mm": 0.25,
                    "thickness_mm": thickness_mm,
                    "rho_ohm_m": rho_ohm_m,
                    "drop_pct": 0.1,
                    "j_a_per_mm2": 5.7,
                    "status": "PASS",
                },
            ],
        }
    }
    items, errors = fix_plan.build_items(layers, [])
    assert errors == []
    assert len(items) == 1
    item = items[0]
    assert item.layer == "L5"
    assert item.kind == "trace_widen"
    assert item.evidence_ref == "/layers/L5/rows/0"
    assert type(item.target["layer"]) is int
    assert item.target["layer"] == 1
    assert item.target["need_width_mm"] == pytest.approx(expected_need, rel=1e-9)
    assert "层 1" in item.action
    assert "?" not in item.action

    # 门限缺失时失败闭合：不静默跳过，记 [FIX_PLAN] 错误
    layers_no_thresholds = {
        "L5": {
            "status": "WARN",
            "rows": layers["L5"]["rows"],
        }
    }
    no_th_items, no_th_errors = fix_plan.build_items(layers_no_thresholds, [])
    assert no_th_items == []
    assert len(no_th_errors) == 1
    assert no_th_errors[0].startswith("[FIX_PLAN]")
    assert "thresholds" in no_th_errors[0]


@pytest.mark.parametrize("bad_layer", ["1", "F.Cu", True, False, 0, -2, 1.0, None])
def test_l5_invalid_layer_fails_closed(bad_layer: Any) -> None:
    """L5 WARN 行层号不是正整数 int 时，不得兼容转换，必须记录 [FIX_PLAN] 错误。"""
    layers = {
        "L5": {
            "status": "WARN",
            "thresholds": {
                "max_drop_pct": 1.0,
                "max_current_density_a_per_mm2": 20.0,
            },
            "rows": [
                {
                    "net": "HV_NET",
                    "layer": bad_layer,
                    "current_a": 3.0,
                    "nominal_v": 24.0,
                    "length_mm": 50.0,
                    "min_width_mm": 0.254,
                    "thickness_mm": 0.035,
                    "rho_ohm_m": 1.7241e-8,
                    "status": "WARN",
                }
            ],
        }
    }
    items, errors = fix_plan.build_items(layers, [])
    assert items == []
    assert len(errors) == 1
    assert errors[0].startswith("[FIX_PLAN]")
    assert "层号非法" in errors[0]


@pytest.mark.parametrize(
    "missing_field",
    ["current_a", "nominal_v", "length_mm", "min_width_mm", "thickness_mm", "rho_ohm_m", "net"],
)
def test_l5_missing_field_fails_closed(missing_field: str) -> None:
    """L5 WARN 行缺少任一必需字段时失败闭合记错。"""
    row: dict[str, Any] = {
        "net": "HV_NET",
        "layer": 1,
        "current_a": 3.0,
        "nominal_v": 24.0,
        "length_mm": 50.0,
        "min_width_mm": 0.254,
        "thickness_mm": 0.035,
        "rho_ohm_m": 1.7241e-8,
        "status": "WARN",
    }
    row.pop(missing_field)
    layers = {
        "L5": {
            "status": "WARN",
            "thresholds": {
                "max_drop_pct": 1.0,
                "max_current_density_a_per_mm2": 20.0,
            },
            "rows": [row],
        }
    }
    items, errors = fix_plan.build_items(layers, [])
    assert items == []
    assert errors and all(e.startswith("[FIX_PLAN]") for e in errors)
    assert any(missing_field in e for e in errors)


@pytest.mark.parametrize(
    "mutator,expected_substr",
    [
        pytest.param(
            lambda p: p["clearance_worst"].pop("layer"),
            "layer",
            id="clearance_worst_missing_layer",
        ),
        pytest.param(
            lambda p: p["clearance_worst"].__setitem__("layer", "1"),
            "layer",
            id="clearance_worst_str_layer",
        ),
        pytest.param(
            lambda p: p["clearance_worst"].__setitem__("layer", True),
            "layer",
            id="clearance_worst_bool_layer",
        ),
        pytest.param(
            lambda p: p["clearance_worst"].__setitem__("layer", 0),
            "layer",
            id="clearance_worst_zero_layer",
        ),
        pytest.param(
            lambda p: p["clearance_worst"].__setitem__("layer", None),
            "layer",
            id="clearance_worst_none_layer",
        ),
        pytest.param(
            lambda p: p.__setitem__("clearance_worst", None),
            "clearance_worst",
            id="clearance_worst_is_none",
        ),
        pytest.param(
            lambda p: p["clearance_worst"].pop("net_a"),
            "net_a",
            id="clearance_worst_missing_net_a",
        ),
        pytest.param(
            lambda p: p["clearance_worst"].pop("points"),
            "points",
            id="clearance_worst_missing_points",
        ),
        pytest.param(
            lambda p: (
                p.__setitem__("measured_min_clearance_mm", None),
                p.__setitem__("measured_min_creepage_mm", None),
            ),
            "越限",
            id="pair_fail_missing_measured",
        ),
    ],
)
def test_l4_fail_closed_on_missing_or_invalid_fields(
    mutator: Any, expected_substr: str
) -> None:
    """L4 FAIL pair 缺层号、层号非法或缺 worst/measured 信息时必须失败闭合记错。"""
    pair: dict[str, Any] = {
        "group_a": "lv",
        "group_b": "hv",
        "min_clearance_mm": 6.0,
        "min_creepage_mm": 8.0,
        "measured_min_clearance_mm": 4.0,
        "measured_min_creepage_mm": 9.0,
        "clearance_worst": {
            "pcb": "PCB1",
            "layer": 1,
            "net_a": "LV_NET",
            "net_b": "HV_NET",
            "points": [[15.5, 15.0], [19.5, 15.0]],
        },
        "creepage_worst": None,
        "status": "FAIL",
    }
    mutator(pair)
    items, errors = fix_plan.build_items({"L4": {"status": "FAIL", "pairs": [pair]}}, [])
    assert items == []
    assert errors and all(e.startswith("[FIX_PLAN]") for e in errors)
    assert any(expected_substr in e for e in errors)


def test_l2_and_l3_missing_fields_fail_closed() -> None:
    """L2 失败断言缺字段与 L3 超限行缺字段均失败闭合记错。"""
    # L2 失败断言缺少 net/element 与实测值
    l2_bad = {
        "L2": {
            "status": "FAIL",
            "points": [
                {
                    "vin_v": 5.0,
                    "assertions": [
                        {"id": "A_NO_SUBJ", "pass": False},
                        {
                            "id": "A_NO_SAMPLES",
                            "net": "3V3",
                            "low_v": 3.0,
                            "high_v": 3.6,
                            "pass": False,
                        },
                    ],
                }
            ],
        }
    }
    items2, errors2 = fix_plan.build_items(l2_bad, [])
    assert items2 == []
    assert len(errors2) == 2
    assert all(e.startswith("[FIX_PLAN]") for e in errors2)

    # L3 OVER_RATED 缺 rated、OVER_DERATED 缺正数 factor
    l3_bad = {
        "L3": {
            "status": "FAIL",
            "rows": [
                {
                    "designator": "R1",
                    "item": "power",
                    "stress": 0.3,
                    "unit": "W",
                    "status": "OVER_RATED",
                },
                {
                    "designator": "C1",
                    "item": "voltage",
                    "stress": 18.0,
                    "rated": 25.0,
                    "unit": "V",
                    "factor": None,
                    "status": "OVER_DERATED",
                },
            ],
        }
    }
    items3, errors3 = fix_plan.build_items(l3_bad, [])
    assert items3 == []
    assert len(errors3) == 2
    assert any("rated" in e for e in errors3)
    assert any("factor" in e for e in errors3)


def test_skip_error_not_run_and_numbering_whitelist_render() -> None:
    """ERROR / NOT_RUN 层及 L6 不生成；编号连续、白名单标记与 render 格式正确。"""
    layers = {
        "L1": {
            "status": "FAIL",
            "reasons": [
                "[L1] BOM 第 2 行（位号 U1）缺少立创编号（Supplier Part 为空）",
            ],
        },
        "L2": {
            "status": "ERROR",
            "points": [
                {
                    "vin_v": 12.0,
                    "assertions": [
                        {
                            "id": "A1",
                            "net": "N1",
                            "low_v": 1.0,
                            "high_v": 2.0,
                            "op_v": 5.0,
                            "tran_min_v": 5.0,
                            "tran_max_v": 5.0,
                            "pass": False,
                        }
                    ],
                }
            ],
        },
        "L3": {
            "status": "WARN",
            "rows": [
                {
                    "designator": "C2",
                    "item": "耐压",
                    "stress": 12.0,
                    "unit": "V",
                    "rated": 16.0,
                    "derated_limit": 10.0,
                    "factor": 0.6,
                    "status": "OVER_DERATED",
                }
            ],
        },
        "L4": {
            "status": "NOT_RUN",
            "pairs": [
                {
                    "group_a": "A",
                    "group_b": "B",
                    "min_clearance_mm": 2.0,
                    "min_creepage_mm": 3.0,
                    "measured_min_clearance_mm": 0.5,
                    "measured_min_creepage_mm": 0.5,
                    "clearance_worst": None,
                    "creepage_worst": None,
                    "status": "FAIL",
                }
            ],
        },
        "L5": {
            "status": "WARN",
            "thresholds": {
                "max_drop_pct": 3.0,
                "max_current_density_a_per_mm2": 35.0,
            },
            "rows": [
                {
                    "net": "PWR",
                    "layer": 1,
                    "current_a": 2.0,
                    "nominal_v": 5.0,
                    "length_mm": 50.0,
                    "min_width_mm": 0.3,
                    "thickness_mm": 0.035,
                    "rho_ohm_m": 1.68e-8,
                    "drop_pct": 4.0,
                    "j_a_per_mm2": 190.0,
                    "status": "WARN",
                }
            ],
        },
        "L6": {"status": "FAIL", "reasons": ["[L6] 变异率不足"]},
    }

    items, errors = fix_plan.build_items(layers, ["bom_fill_supplier_part", "trace_widen"])
    assert errors == []
    assert [i.id for i in items] == ["FX01", "FX02", "FX03"]
    assert [i.layer for i in items] == ["L1", "L3", "L5"]
    assert [i.in_whitelist for i in items] == [True, False, True]
    assert fix_plan.render(items[0]) == f"[FIX_PLAN][L1] {items[0].action}"


def test_real_l4_l5_e2e_into_fix_plan_base_and_strict(tmp_path: Path) -> None:
    """端到端（不 mock 层结果）：真实 l4.run 与 l5.run 产出喂入 fix_plan.build_items/split。"""
    geom = _make_lv_hv_board_geometry()

    def _write_spec(filename: str, min_clr: float, min_crp: float) -> Path:
        doc = {
            "schema_version": 1,
            "l4": {
                "groups": {"lv": ["LV_NET"], "hv": ["HV_NET"]},
                "pairs": [
                    {
                        "group_a": "lv",
                        "group_b": "hv",
                        "min_clearance_mm": min_clr,
                        "min_creepage_mm": min_crp,
                        "source": "测试用示例值，非任何标准数值",
                    }
                ],
            },
            "l5": {
                "copper_thickness_mm": {1: 0.035, 2: 0.035},
                "nets": [
                    {
                        "net": "LV_NET",
                        "current_a": 0.05,
                        "nominal_v": 5.0,
                        "basis": "测试用示例值：低压小电流",
                    },
                    {
                        "net": "HV_NET",
                        "current_a": 3.0,
                        "nominal_v": 24.0,
                        "basis": "测试用示例值：3A 高压走线 0.254mm",
                    },
                ],
            },
        }
        path = tmp_path / filename
        path.write_text(
            yaml.safe_dump(doc, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        return path

    whitelist, _, wl_errors = fix_plan.load_whitelist()
    assert wl_errors == []

    # 1. 基础门限（间隙 2.0mm、爬电 2.5mm）：L4 PASS、L5 WARN -> 生成 trace_widen 进入 human_eco
    base_spec = _write_spec("spec_base.yaml", min_clr=2.0, min_crp=2.5)
    l4_base = l4.run(geom, base_spec, [])
    l5_base = l5.run(geom, base_spec, [])
    assert l4_base.status == "PASS"
    assert l5_base.status == "WARN"

    base_layers = {
        "L4": {
            "status": l4_base.status,
            "required": True,
            "name": "爬电/电气间隙",
            "reasons": list(l4_base.reasons),
            **l4_base.details,
        },
        "L5": {
            "status": l5_base.status,
            "required": True,
            "name": "I²R 估算",
            "reasons": list(l5_base.reasons),
            "conditionals": list(l5_base.conditionals),
            **l5_base.details,
        },
    }
    base_items, base_errors = fix_plan.build_items(base_layers, whitelist)
    assert base_errors == []
    planned, human_eco = fix_plan.split(base_items)
    assert planned == []
    assert len(human_eco) == 1
    tw = human_eco[0]
    assert tw.layer == "L5"
    assert tw.kind == "trace_widen"
    assert tw.target["net"] == "HV_NET"
    assert type(tw.target["layer"]) is int
    assert tw.target["layer"] == 1
    assert "层 1" in tw.action
    assert "?" not in tw.action

    # 2. 加严门限（间隙 6.0mm、爬电 8.0mm）：L4 FAIL、L5 WARN -> 生成 pcb_isolation_geometry 且文案含「层 1」
    strict_spec = _write_spec("spec_strict.yaml", min_clr=6.0, min_crp=8.0)
    l4_strict = l4.run(geom, strict_spec, [])
    assert l4_strict.status == "FAIL"

    strict_layers = {
        "L4": {
            "status": l4_strict.status,
            "required": True,
            "name": "爬电/电气间隙",
            "reasons": list(l4_strict.reasons),
            **l4_strict.details,
        },
        "L5": base_layers["L5"],
    }
    strict_items, strict_errors = fix_plan.build_items(strict_layers, whitelist)
    assert strict_errors == []
    strict_planned, strict_eco = fix_plan.split(strict_items)
    assert strict_planned == []
    assert [i.kind for i in strict_eco] == ["pcb_isolation_geometry", "trace_widen"]

    iso = strict_eco[0]
    assert iso.layer == "L4"
    assert "层 1" in iso.action
    assert "?" not in iso.action
    assert type(iso.target["clearance"]["layer"]) is int
    assert iso.target["clearance"]["layer"] == 1
    assert type(iso.target["creepage"]["layer"]) is int
    assert iso.target["creepage"]["layer"] == 1


def test_fix_plan_source_and_actions_contain_no_question_mark_placeholder() -> None:
    """fix_plan.py 源码与所有生成的 action 文本均不得包含「层 ?」或「?」占位。"""
    source = Path(fix_plan.__file__).read_text(encoding="utf-8")
    assert "层 ?" not in source
    assert '"?"' not in source
    assert "'?'" not in source

    layers = {
        "L1": {
            "status": "FAIL",
            "reasons": [
                "[L1] BOM 第 5 行（位号 R1）缺少立创编号（Supplier Part 为空）",
                "[L1] 原理图「SCH1/P1」存在 1 条 ERC/DRC 违规（FloatingPin(error)）",
                "[L1] PCB「PCB1」DRC 未通过（state=failed，违规数=1，失败项=1，规则：Clearance）",
            ],
        },
        "L2": {
            "status": "FAIL",
            "points": [
                {
                    "vin_v": 5.0,
                    "assertions": [
                        {
                            "id": "V_3V3",
                            "net": "3V3",
                            "low_v": 3.135,
                            "high_v": 3.465,
                            "op_v": 3.95,
                            "tran_min_v": 3.95,
                            "tran_max_v": 3.95,
                            "pass": False,
                        }
                    ],
                }
            ],
        },
        "L3": {
            "status": "FAIL",
            "rows": [
                {
                    "designator": "C1",
                    "item": "voltage",
                    "stress": 5.25,
                    "unit": "V",
                    "rated": 4.0,
                    "derated_limit": 2.4,
                    "factor": 0.6,
                    "status": "OVER_RATED",
                }
            ],
        },
        "L4": {
            "status": "FAIL",
            "pairs": [
                {
                    "group_a": "lv",
                    "group_b": "hv",
                    "min_clearance_mm": 6.0,
                    "min_creepage_mm": 8.0,
                    "measured_min_clearance_mm": 4.0,
                    "measured_min_creepage_mm": 4.0,
                    "clearance_worst": {
                        "pcb": "PCB1",
                        "layer": 1,
                        "net_a": "LV_NET",
                        "net_b": "HV_NET",
                        "points": [[15.5, 15.0], [19.5, 15.0]],
                    },
                    "creepage_worst": {
                        "pcb": "PCB1",
                        "layer": 1,
                        "net_a": "LV_NET",
                        "net_b": "HV_NET",
                        "path": [[15.5, 15.0], [19.5, 15.0]],
                    },
                    "status": "FAIL",
                }
            ],
        },
        "L5": {
            "status": "WARN",
            "thresholds": {
                "max_drop_pct": 1.0,
                "max_current_density_a_per_mm2": 20.0,
            },
            "rows": [
                {
                    "net": "HV_NET",
                    "layer": 1,
                    "current_a": 3.0,
                    "nominal_v": 24.0,
                    "length_mm": 50.0,
                    "min_width_mm": 0.254,
                    "thickness_mm": 0.035,
                    "rho_ohm_m": 1.7241e-8,
                    "status": "WARN",
                }
            ],
        },
    }
    items, errors = fix_plan.build_items(layers, ["bom_fill_supplier_part"])
    assert errors == []
    assert len(items) == 7
    assert {item.kind for item in items} == set(fix_plan.KNOWN_KINDS)
    for item in items:
        assert "层 ?" not in item.action
        assert "?" not in item.action


def test_load_whitelist_validation_cases(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """load_whitelist 覆盖合法、空列表、缺段、未知 kind、重复、非列表、缺 source。"""

    def _use_yaml(filename: str, content: str) -> tuple[list[str], str | None, list[str]]:
        path = tmp_path / filename
        path.write_text(content, encoding="utf-8")
        monkeypatch.setattr(fix_plan, "profile_path", lambda _name: path)
        return fix_plan.load_whitelist("desktop")

    # 合法
    wl, src, errs = _use_yaml(
        "ok.yaml",
        'fix_plan:\n  whitelist: [bom_fill_supplier_part]\n  source: "实测来源"\n',
    )
    assert errs == []
    assert wl == ["bom_fill_supplier_part"]
    assert src == "实测来源"

    # 空列表合法
    wl, src, errs = _use_yaml(
        "empty.yaml",
        'fix_plan:\n  whitelist: []\n  source: "全部越界"\n',
    )
    assert errs == []
    assert wl == []
    assert src == "全部越界"

    # 缺段
    wl, src, errs = _use_yaml("missing.yaml", "derating:\n  resistor: 0.5\n")
    assert wl == [] and src is None and errs and errs[0].startswith("[FIX_PLAN]")

    # 未知 kind
    wl, src, errs = _use_yaml(
        "unknown.yaml",
        'fix_plan:\n  whitelist: [no_such_kind]\n  source: "来源"\n',
    )
    assert wl == [] and src is None and errs and errs[0].startswith("[FIX_PLAN]")

    # 重复
    wl, src, errs = _use_yaml(
        "dup.yaml",
        'fix_plan:\n  whitelist: [bom_fill_supplier_part, bom_fill_supplier_part]\n  source: "来源"\n',
    )
    assert wl == [] and src is None and errs and errs[0].startswith("[FIX_PLAN]")

    # 非列表
    wl, src, errs = _use_yaml(
        "not_list.yaml",
        'fix_plan:\n  whitelist: bom_fill_supplier_part\n  source: "来源"\n',
    )
    assert wl == [] and src is None and errs and errs[0].startswith("[FIX_PLAN]")

    # source 缺失
    wl, src, errs = _use_yaml(
        "no_source.yaml",
        "fix_plan:\n  whitelist: [bom_fill_supplier_part]\n",
    )
    assert wl == [] and src is None and errs and errs[0].startswith("[FIX_PLAN]")


@pytest.mark.parametrize("profile_name", ["desktop", "strict"])
def test_load_whitelist_real_profiles(profile_name: str) -> None:
    """真实 desktop / strict profile 均能加载且白名单为 bom_fill_supplier_part。"""
    wl, source, errors = fix_plan.load_whitelist(profile_name)
    assert errors == []
    assert wl == ["bom_fill_supplier_part"]
    assert isinstance(source, str) and source.strip() != ""


def test_plan_record_disabled_and_enabled() -> None:
    """plan_record(False, ...) 与 plan_record(True, ...) 输出结构正确。"""
    disabled = fix_plan.plan_record(False, [], None, [], [], [])
    assert disabled == {"enabled": False, "note": "未启用 --fix-plan"}

    item_plan = fix_plan.FixItem(
        id="FX01",
        layer="L1",
        kind="bom_fill_supplier_part",
        target={"designator": "R1", "bom_row": 5},
        action="补填立创编号",
        evidence_ref="/layers/L1/reasons/0",
        in_whitelist=True,
    )
    item_eco = fix_plan.FixItem(
        id="FX02",
        layer="L1",
        kind="pcb_drc_fix",
        target={"pcb": "PCB1"},
        action="修正 DRC",
        evidence_ref="/layers/L1/reasons/1",
        in_whitelist=False,
    )
    enabled = fix_plan.plan_record(
        True,
        ["bom_fill_supplier_part"],
        "测试来源",
        [item_plan],
        [item_eco],
        [],
    )
    assert enabled == {
        "enabled": True,
        "note": fix_plan.NOTE,
        "profile": fix_plan.PROFILE_NAME,
        "whitelist": ["bom_fill_supplier_part"],
        "whitelist_source": "测试来源",
        "planned": [fix_plan.to_dict(item_plan)],
        "human_eco": [fix_plan.to_dict(item_eco)],
        "errors": [],
    }


def test_build_items_does_not_mutate_input_layers() -> None:
    """build_items 只读输入 layers，不修改任何内容且不写文件。"""
    layers = {
        "L1": {
            "status": "FAIL",
            "reasons": [
                "[L1] BOM 第 5 行（位号 R1）缺少立创编号（Supplier Part 为空）",
                "[L1] PCB「PCB1」DRC 未通过（state=failed）",
            ],
        },
        "L3": {
            "status": "WARN",
            "rows": [
                {
                    "designator": "C1",
                    "item": "耐压",
                    "stress": 12.0,
                    "unit": "V",
                    "rated": 16.0,
                    "derated_limit": 10.0,
                    "factor": 0.6,
                    "status": "OVER_DERATED",
                }
            ],
        },
    }
    snapshot = copy.deepcopy(layers)
    items, errors = fix_plan.build_items(layers, ["bom_fill_supplier_part"])
    assert errors == []
    planned, eco = fix_plan.split(items)
    _ = [fix_plan.render(i) for i in items]
    _ = fix_plan.plan_record(True, ["bom_fill_supplier_part"], "来源", planned, eco, errors)
    assert layers == snapshot
