"""fix_plan 模块单元测试（纯 Python，不依赖 lceda-pro / ngspice）。"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from boardproof import fix_plan


def test_l1_bom_and_pcb_drc_and_designator_split() -> None:
    """L1 BOM 缺立创编号与 PCB DRC 候选生成、白名单分流及多位号拆分。"""
    layers = {
        "L1": {
            "status": "FAIL",
            "reasons": [
                "[L1] BOM 第 5 行（位号 R1）缺少立创编号（Supplier Part 为空）",
                "[L1] PCB「PCB1」DRC 未通过（state=failed，违规数=2，失败项=0，规则：Common）",
            ],
        }
    }
    items = fix_plan.build_items(layers, ["bom_fill_supplier_part"])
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

    # 多位号 C1,C2 拆分为两项；同时验证原理图 ERC 与未匹配原因处理
    layers_multi = {
        "L1": {
            "status": "FAIL",
            "reasons": [
                "[L1] BOM 第 8 行（位号 C1,C2）缺少立创编号（Supplier Part 为空）",
                "[L1] 原理图「SCH1」ERC 存在未连接引脚",
                "[L1] PCB「PCB2」DRC 未通过",
                "[L1] 未匹配的其他原因",
            ],
        }
    }
    multi_items = fix_plan.build_items(layers_multi, ["bom_fill_supplier_part"])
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
    items = fix_plan.build_items(layers, [])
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


def test_l3_over_rated_and_over_derated_and_skip_pass_or_unchecked() -> None:
    """L3 OVER_RATED 与 OVER_DERATED 按公式算 need；PASS 与 unchecked 不生成。"""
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
                    "designator": "D1",
                    "item": "耐压",
                    "stress": 12.0,
                    "unit": "V",
                    "rated": None,
                    "derated_limit": None,
                    "factor": 0.6,
                    "status": "unchecked",
                },
            ],
        }
    }
    items = fix_plan.build_items(layers, [])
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
    """L4 仅电气间隙不足、两项均不足以及 PASS 过滤。"""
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
                        "layer": "F.Cu",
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
                        "layer": "B.Cu",
                        "net_a": "HV_BUS",
                        "net_b": "VCC_3V3",
                        "points": [[1.0, 2.0], [2.8, 2.0]],
                    },
                    "creepage_worst": {
                        "pcb": "PCB1",
                        "layer": "B.Cu",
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
    items = fix_plan.build_items(layers, [])
    assert len(items) == 2

    only_cl = items[0]
    assert only_cl.kind == "pcb_isolation_geometry"
    assert only_cl.evidence_ref == "/layers/L4/pairs/0"
    assert "电气间隙" in only_cl.action
    assert "沿面爬电" not in only_cl.action
    assert only_cl.target["clearance"] is not None
    assert only_cl.target["creepage"] is None

    both = items[1]
    assert both.evidence_ref == "/layers/L4/pairs/1"
    assert "电气间隙" in both.action
    assert "沿面爬电" in both.action
    assert "(1.000,2.000)->(3.500,2.500)" in both.action
    assert both.target["clearance"] is not None
    assert both.target["creepage"] is not None
    assert both.target["creepage"]["points"] == [[1.0, 2.0], [3.5, 2.5]]


def test_l5_trace_widen_formula_and_missing_thresholds() -> None:
    """L5 按公式精确计算所需线宽，门限缺失时不生成候选。"""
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
                    "layer": "F.Cu",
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
                    "layer": "F.Cu",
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
    items = fix_plan.build_items(layers, [])
    assert len(items) == 1
    item = items[0]
    assert item.layer == "L5"
    assert item.kind == "trace_widen"
    assert item.evidence_ref == "/layers/L5/rows/0"
    assert item.target["need_width_mm"] == pytest.approx(expected_need, rel=1e-9)

    # 门限缺失时不生成
    layers_no_thresholds = {
        "L5": {
            "status": "WARN",
            "rows": layers["L5"]["rows"],
        }
    }
    assert fix_plan.build_items(layers_no_thresholds, []) == []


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
                    "layer": "F.Cu",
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

    items = fix_plan.build_items(layers, ["bom_fill_supplier_part", "trace_widen"])
    assert [i.id for i in items] == ["FX01", "FX02", "FX03"]
    assert [i.layer for i in items] == ["L1", "L3", "L5"]
    assert [i.in_whitelist for i in items] == [True, False, True]
    assert fix_plan.render(items[0]) == f"[FIX_PLAN][L1] {items[0].action}"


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
    items = fix_plan.build_items(layers, ["bom_fill_supplier_part"])
    planned, eco = fix_plan.split(items)
    _ = [fix_plan.render(i) for i in items]
    _ = fix_plan.plan_record(True, ["bom_fill_supplier_part"], "来源", planned, eco, [])
    assert layers == snapshot
