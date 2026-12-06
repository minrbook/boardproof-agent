"""L5 走线 I²R 直流物理估算单元测试。"""

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from boardproof import l3, l5
from boardproof.verdict_arbiter import Evidence, Verdict, arbitrate

try:
    from test_verify_with_stub_lceda import CASE1_PCB_GEOMETRY_JSON
except ImportError:
    from tests.test_verify_with_stub_lceda import CASE1_PCB_GEOMETRY_JSON

REPO_ROOT = Path(__file__).resolve().parents[1]
CASE1_SPEC_PATH = REPO_ROOT / "cases" / "case1_pwr_led" / "acceptance_spec.yaml"


def _write_profile_with_ambient(
    tmp_path: Path, ambient_c: float, *, filename: str = "profile_test.yaml"
) -> Path:
    """在 desktop.yaml 基础上生成临时 profile，并将环境温度改为测试用示例值。"""
    doc = yaml.safe_load(l3.profile_path("desktop").read_text(encoding="utf-8"))
    doc["ambient_c"]["value"] = ambient_c
    doc["ambient_c"]["source"]["note"] = "测试用示例值"
    out = tmp_path / filename
    out.write_text(
        "# 测试用示例值：仅用于 L5 单元测试\n"
        + yaml.safe_dump(doc, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return out


def _write_spec(
    tmp_path: Path, doc: dict[str, Any], *, filename: str = "acceptance_spec.yaml"
) -> Path:
    out = tmp_path / filename
    out.write_text(
        yaml.safe_dump(doc, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return out


def _make_single_trace_pcb(
    *,
    net: str = "PWR",
    layer: int = 1,
    length_mil: float = 1968.503937,
    width_mil: float = 10.0,
) -> list[dict[str, Any]]:
    return [
        {
            "name": "PCB_TEST",
            "uuid": "test-pcb-1",
            "pads": [
                {
                    "primitiveType": "Pad",
                    "layer": layer,
                    "x": 0.0,
                    "y": 0.0,
                    "net": net,
                }
            ],
            "lines": [
                {
                    "primitiveType": "Line",
                    "net": net,
                    "layer": layer,
                    "startX": 0.0,
                    "startY": 0.0,
                    "endX": length_mil,
                    "endY": 0.0,
                    "lineWidth": width_mil,
                }
            ],
            "vias": [],
            "arcs": [],
            "polylines": [],
            "fills": [],
            "pours": [],
            "poureds": [],
            "regions": [],
        }
    ]


def test_l5_numerical_single_trace_warn_at_20c(tmp_path: Path):
    """20°C 下 1oz（0.035mm）、宽 10mil、长 50mm、3A 走线应准确计算并触发双预警。"""
    profile_20c = _write_profile_with_ambient(tmp_path, 20, filename="profile_20c.yaml")
    spec_path = _write_spec(
        tmp_path,
        {
            "schema_version": 1,
            "l5": {
                "copper_thickness_mm": {1: 0.035},
                "nets": [
                    {
                        "net": "PWR",
                        "current_a": 3.0,
                        "nominal_v": 5.0,
                        "basis": "测试用示例值：3A 直流负载",
                    }
                ],
            },
        },
    )
    pcb_geometry = _make_single_trace_pcb(
        net="PWR", layer=1, length_mil=1968.503937, width_mil=10.0
    )

    res = l5.run(pcb_geometry, spec_path, [], profile_path=profile_20c)

    assert res.status == "WARN"
    assert res.reasons == res.conditionals
    assert len(res.conditionals) == 2
    assert any(
        "[L5] 网络 PWR 层 1 压降估算" in msg
        and "超过预警门限 1%" in msg
        and "是门限的 5.8 倍" in msg
        for msg in res.conditionals
    )
    assert any(
        "[L5] 网络 PWR 层 1 电流密度估算" in msg
        and "超过预警门限 20 A/mm²" in msg
        and "是门限的 16.9 倍" in msg
        for msg in res.conditionals
    )

    assert res.details["ambient_c"] == 20.0
    assert res.details["note"] == l5.L5_NOTE
    assert res.details["spec_path"] == str(spec_path.resolve())
    assert isinstance(res.details["spec_sha256"], str) and len(res.details["spec_sha256"]) == 64
    assert res.details["profile_path"] == str(profile_20c.resolve())
    assert (
        isinstance(res.details["profile_sha256"], str)
        and len(res.details["profile_sha256"]) == 64
    )
    assert res.details["constants"]["rho20_ohm_m"] == l5.COPPER_RHO20_OHM_M
    assert res.details["constants"]["alpha_per_c"] == l5.COPPER_ALPHA_PER_C
    assert "NBS Handbook 100" in res.details["constants"]["source"]

    rows = res.details["rows"]
    assert len(rows) == 1
    row = rows[0]
    assert row["net"] == "PWR"
    assert row["layer"] == 1
    assert row["segment_count"] == 1
    assert row["status"] == "WARN"
    assert row["length_mm"] == pytest.approx(50.0, rel=1e-6)
    assert row["min_width_mm"] == pytest.approx(0.254, rel=1e-9)
    assert row["thickness_mm"] == pytest.approx(0.035, rel=1e-9)
    assert row["area_mm2"] == pytest.approx(0.00889, rel=1e-9)
    assert row["r_ohm"] == pytest.approx(0.096966, rel=0.01)
    assert row["drop_v"] == pytest.approx(0.29090, rel=0.01)
    assert row["drop_ratio"] == pytest.approx(row["drop_pct"] / 1.0, rel=1e-9)
    assert row["power_w"] == pytest.approx(0.87270, rel=0.01)
    assert row["j_a_per_mm2"] == pytest.approx(337.46, rel=0.01)
    assert row["j_ratio"] == pytest.approx(row["j_a_per_mm2"] / 20.0, rel=1e-9)


def test_l5_warn_ratio_below_ten_keeps_one_decimal(tmp_path: Path):
    """倍数小于 10 时同样保留 1 位小数（如 1.3 倍）。"""
    spec_path = _write_spec(
        tmp_path,
        {
            "schema_version": 1,
            "l5": {
                "copper_thickness_mm": {1: 0.035},
                "nets": [
                    {
                        "net": "HV_COM",
                        "current_a": 3.0,
                        "nominal_v": 24.0,
                        "basis": "测试用示例值：24V/3A 走线",
                    }
                ],
            },
        },
    )
    # 40°C 下 50mm×10mil×0.035mm，drop_v≈0.3138V，24V 对应 drop_pct≈1.31%，drop_ratio≈1.31
    pcb_geometry = _make_single_trace_pcb(
        net="HV_COM", layer=1, length_mil=1968.503937, width_mil=10.0
    )

    res = l5.run(pcb_geometry, spec_path, [])
    assert res.status == "WARN"
    row = res.details["rows"][0]
    assert row["drop_ratio"] == pytest.approx(row["drop_pct"] / 1.0, rel=1e-9)
    assert row["j_ratio"] == pytest.approx(row["j_a_per_mm2"] / 20.0, rel=1e-9)
    assert any(
        "[L5] 网络 HV_COM 层 1 压降估算" in msg
        and "超过预警门限 1%，是门限的 1.3 倍" in msg
        for msg in res.conditionals
    )
    assert any(
        "[L5] 网络 HV_COM 层 1 电流密度估算 337.46 A/mm² 超过预警门限 20 A/mm²，是门限的 16.9 倍"
        == msg
        for msg in res.conditionals
    )


def test_l5_temperature_scaling_20c_to_40c(tmp_path: Path):
    """同一几何在 40°C 下的电阻应为 20°C 时的 (1 + 0.00393 × 20) 倍。"""
    profile_20c = _write_profile_with_ambient(tmp_path, 20, filename="profile_20c.yaml")
    spec_path = _write_spec(
        tmp_path,
        {
            "schema_version": 1,
            "l5": {
                "copper_thickness_mm": {1: 0.035},
                "nets": [
                    {
                        "net": "PWR",
                        "current_a": 3.0,
                        "nominal_v": 5.0,
                        "basis": "测试用示例值：温度系数验证",
                    }
                ],
            },
        },
    )
    pcb_geometry = _make_single_trace_pcb(
        net="PWR", layer=1, length_mil=1968.503937, width_mil=10.0
    )

    res_20 = l5.run(pcb_geometry, spec_path, [], profile_path=profile_20c)
    res_40 = l5.run(pcb_geometry, spec_path, [])

    assert res_20.details["ambient_c"] == 20.0
    assert res_40.details["ambient_c"] == 40.0
    r_20 = res_20.details["rows"][0]["r_ohm"]
    r_40 = res_40.details["rows"][0]["r_ohm"]
    assert r_40 == pytest.approx(r_20 * (1.0 + 0.00393 * 20.0), rel=1e-9)


def test_l5_boundary_current_density_equal_threshold_passes(tmp_path: Path):
    """电流密度恰好等于预警门限时不算超限，应判 PASS。"""
    # 宽 39.0625 mil = 0.9921875 mm（127/128），厚 0.03125 mm（1/32），
    # 截面积 = 127/4096 = 0.031005859375 mm²；电流 0.6201171875 A 使 J 精确等于 20.0 A/mm²。
    pcb_geometry = _make_single_trace_pcb(
        net="PWR", layer=1, length_mil=100.0, width_mil=39.0625
    )
    spec_equal = _write_spec(
        tmp_path,
        {
            "schema_version": 1,
            "l5": {
                "copper_thickness_mm": {1: 0.03125},
                "nets": [
                    {
                        "net": "PWR",
                        "current_a": 0.6201171875,
                        "nominal_v": 5.0,
                        "basis": "测试用示例值：电流密度恰好等于 20 A/mm² 边界",
                    }
                ],
            },
        },
        filename="spec_equal.yaml",
    )

    res_equal = l5.run(pcb_geometry, spec_equal, [])
    assert res_equal.status == "PASS"
    assert res_equal.reasons == []
    assert res_equal.conditionals == []
    assert res_equal.details["rows"][0]["j_a_per_mm2"] == 20.0
    assert res_equal.details["rows"][0]["status"] == "PASS"

    spec_over = _write_spec(
        tmp_path,
        {
            "schema_version": 1,
            "l5": {
                "copper_thickness_mm": {1: 0.03125},
                "nets": [
                    {
                        "net": "PWR",
                        "current_a": 0.6202,
                        "nominal_v": 5.0,
                        "basis": "测试用示例值：电流密度略高于 20 A/mm² 边界",
                    }
                ],
            },
        },
        filename="spec_over.yaml",
    )
    res_over = l5.run(pcb_geometry, spec_over, [])
    assert res_over.status == "WARN"
    assert len(res_over.conditionals) == 1
    assert "电流密度估算" in res_over.conditionals[0]


def test_l5_case1_real_geometry_passes():
    """案例 1 实测几何 + 案例 spec + 内置 desktop profile 应全通过且数值符合预期。"""
    pcb_geometry = [json.loads(CASE1_PCB_GEOMETRY_JSON)]

    res = l5.run(pcb_geometry, CASE1_SPEC_PATH, [])

    assert res.status == "PASS"
    assert res.reasons == []
    assert res.conditionals == []
    assert res.details["ambient_c"] == 40.0
    assert res.details["note"] == l5.L5_NOTE

    rows = res.details["rows"]
    assert len(rows) == 4
    assert {row["net"] for row in rows} == {"5V", "GND", "3V3", "LED_A"}
    assert all(row["layer"] == 1 and row["status"] == "PASS" for row in rows)

    by_net = {row["net"]: row for row in rows}
    row_5v = by_net["5V"]
    assert row_5v["length_mm"] == pytest.approx(20.42, abs=0.05)
    assert row_5v["min_width_mm"] == pytest.approx(0.254, abs=1e-6)
    assert row_5v["drop_pct"] < 0.01


@pytest.mark.parametrize(
    ("case", "expected_substr"),
    [
        pytest.param("spec_missing_l5", "l5", id="spec_missing_l5"),
        pytest.param(
            "spec_missing_copper_thickness",
            "copper_thickness_mm",
            id="spec_missing_copper_thickness",
        ),
        pytest.param("unknown_net_name", "不存在", id="unknown_net_name"),
        pytest.param(
            "missing_layer_thickness",
            "copper_thickness_mm",
            id="missing_layer_thickness",
        ),
        pytest.param("copper_layer_arc", "暂不支持", id="copper_layer_arc"),
        pytest.param(
            "geometry_errors_non_empty",
            "几何采集存在错误",
            id="geometry_errors_non_empty",
        ),
        pytest.param("profile_missing_l5", "l5", id="profile_missing_l5"),
    ],
)
def test_l5_errors_fail_closed(tmp_path: Path, case: str, expected_substr: str):
    """各类输入缺失、非法或暂不支持场景均必须失败闭合返回 ERROR。"""
    pcb = json.loads(CASE1_PCB_GEOMETRY_JSON)
    spec_doc = yaml.safe_load(CASE1_SPEC_PATH.read_text(encoding="utf-8"))
    geometry_errors: list[str] = []
    profile_path: Path | None = None

    if case == "spec_missing_l5":
        spec_doc.pop("l5", None)
    elif case == "spec_missing_copper_thickness":
        spec_doc["l5"].pop("copper_thickness_mm", None)
    elif case == "unknown_net_name":
        spec_doc["l5"]["nets"][0]["net"] = "NO_SUCH_NET"
    elif case == "missing_layer_thickness":
        spec_doc["l5"]["copper_thickness_mm"] = {1: 0.035}
        for line in pcb["lines"]:
            if line["net"] == "5V":
                line["layer"] = 2
                break
    elif case == "copper_layer_arc":
        pcb["arcs"].append(
            {
                "primitiveType": "Arc",
                "net": "5V",
                "layer": 1,
                "startX": 0,
                "startY": 0,
                "endX": 100,
                "endY": 100,
                "lineWidth": 10,
            }
        )
    elif case == "geometry_errors_non_empty":
        geometry_errors = ["导出 PCB 几何失败：未找到 PCB 文档"]
    elif case == "profile_missing_l5":
        prof_doc = yaml.safe_load(l3.profile_path("desktop").read_text(encoding="utf-8"))
        prof_doc.pop("l5", None)
        profile_path = tmp_path / "profile_no_l5.yaml"
        profile_path.write_text(
            yaml.safe_dump(prof_doc, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )

    spec_path = _write_spec(tmp_path, spec_doc, filename=f"{case}_spec.yaml")
    res = l5.run([pcb], spec_path, geometry_errors, profile_path=profile_path)

    assert res.status == "ERROR"
    assert res.conditionals == []
    assert res.reasons
    assert all(reason.startswith("[L5]") for reason in res.reasons)
    assert any(expected_substr in reason for reason in res.reasons)


def test_l5_warn_arbitrates_to_conditional_not_blocked(tmp_path: Path):
    """L5 WARN 进入仲裁后应判为 CONDITIONAL，而非 BLOCKED。"""
    profile_20c = _write_profile_with_ambient(tmp_path, 20, filename="profile_20c.yaml")
    spec_path = _write_spec(
        tmp_path,
        {
            "schema_version": 1,
            "l5": {
                "copper_thickness_mm": {1: 0.035},
                "nets": [
                    {
                        "net": "PWR",
                        "current_a": 3.0,
                        "nominal_v": 5.0,
                        "basis": "测试用示例值：仲裁验证",
                    }
                ],
            },
        },
    )
    pcb_geometry = _make_single_trace_pcb(
        net="PWR", layer=1, length_mil=1968.503937, width_mil=10.0
    )

    res = l5.run(pcb_geometry, spec_path, [], profile_path=profile_20c)
    assert res.status == "WARN"

    decision = arbitrate(
        Evidence(l1_passed=True, conditionals=list(res.conditionals))
    )
    assert decision.verdict is Verdict.CONDITIONAL
    assert decision.verdict is not Verdict.BLOCKED
    assert decision.reasons == []
    assert decision.conditionals == res.conditionals
