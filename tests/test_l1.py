# 测试 L1 证据层纯判定逻辑（l1.judge），不涉及子进程调用。

import base64
from collections.abc import Sequence
from typing import Any

import pytest

from boardproof import l1

DEFAULT_BOM_HEADER = ("No.", "Designator", "Quantity", "Footprint", "Supplier Part")
DEFAULT_BOM_ROWS = (("1", "R1", "1", "R0603", "C25804"),)


def make_bom_b64(
    rows: Sequence[Sequence[str]] = DEFAULT_BOM_ROWS,
    header: Sequence[str] = DEFAULT_BOM_HEADER,
) -> str:
    """构造 UTF-16LE（带 FF FE 头）、TAB 分隔的 BOM base64 字符串。"""
    lines = ["\t".join(header), *("\t".join(row) for row in rows)]
    payload = b"\xff\xfe" + "\r\n".join(lines).encode("utf-16-le")
    return base64.b64encode(payload).decode("ascii")


def make_raw(**overrides: Any) -> dict[str, Any]:
    """构造满足 l1.judge 输入结构的原始采集数据。"""
    raw: dict[str, Any] = {
        "version": "4.1.124",
        "schematics": [{"name": "Sch1", "page": "P1", "violations": []}],
        "pcbs": [
            {
                "name": "PCB1",
                "state": "passed",
                "totalCount": 0,
                "failedItems": 0,
                "violations": [],
            }
        ],
        "bom_b64": make_bom_b64(),
        "errors": [],
    }
    raw.update(overrides)
    return raw


def test_all_pass():
    res = l1.judge(make_raw())
    assert res.status == "PASS"
    assert res.reasons == []
    assert res.conditionals == []
    assert res.summary["stock_check"] == "NOT_RUN"
    assert res.summary["lceda_pro_version"] == "4.1.124"
    assert res.summary["schematic_pages"] == 1
    assert res.summary["schematic_violations"] == 0
    assert res.summary["schematic_warnings"] == 0
    assert res.summary["pcb_count"] == 1
    assert res.summary["pcb_failed"] == 0
    assert res.summary["bom_rows"] == 1


def test_schematic_warn_only_is_warn():
    raw = make_raw(
        schematics=[
            {
                "name": "Sch1",
                "page": "P1",
                "violations": [
                    {"rule": "FloatingPin", "type": "warn"},
                    {"rule": "UnconnectedWire", "type": "warn"},
                ],
            }
        ]
    )
    res = l1.judge(raw)
    assert res.status == "WARN"
    assert res.reasons == []
    assert res.conditionals == [
        "[L1] 原理图「Sch1/P1」存在 2 条 ERC/DRC 警告（FloatingPin(warn)、UnconnectedWire(warn)）"
    ]
    assert res.summary["schematic_violations"] == 0
    assert res.summary["schematic_warnings"] == 2


def test_schematic_warn_and_error_mixed_is_fail():
    raw = make_raw(
        schematics=[
            {
                "name": "Sch1",
                "page": "P1",
                "violations": [
                    {"rule": "FloatingPin", "type": "warn"},
                    {"rule": "PowerShort", "type": "error"},
                ],
            }
        ]
    )
    res = l1.judge(raw)
    assert res.status == "FAIL"
    assert res.conditionals == []
    assert any("PowerShort(error)" in reason for reason in res.reasons)
    assert all("FloatingPin" not in reason for reason in res.reasons)
    assert all("警告" not in reason for reason in res.reasons)
    assert res.summary["schematic_violations"] == 1
    assert res.summary["schematic_warnings"] == 1


@pytest.mark.parametrize(
    ("raw", "expected_substr"),
    [
        pytest.param(
            make_raw(
                schematics=[
                    {
                        "name": "Sch1",
                        "page": "P1",
                        "violations": [{"rule": "MissingTypeRule"}],
                    }
                ]
            ),
            "MissingTypeRule(unknown)",
            id="schematic_violation_missing_type",
        ),
        pytest.param(
            make_raw(
                schematics=[
                    {
                        "name": "Sch1",
                        "page": "P1",
                        "violations": [{"rule": "InfoRule", "type": "info"}],
                    }
                ]
            ),
            "InfoRule(info)",
            id="schematic_violation_unknown_type",
        ),
        pytest.param(
            make_raw(
                schematics=[
                    {
                        "name": "Sch1",
                        "page": "P1",
                        "violations": [{"rule": "FloatingPin", "type": "warn"}],
                    }
                ],
                bom_b64=None,
            ),
            "BOM 为空",
            id="warn_with_empty_bom",
        ),
        pytest.param(
            make_raw(
                pcbs=[
                    {
                        "name": "PCB1",
                        "state": "failed",
                        "totalCount": 1,
                        "failedItems": 1,
                        "violations": [{"ruleName": "Clearance"}],
                    }
                ]
            ),
            "state=failed",
            id="pcb_state_failed",
        ),
        pytest.param(
            make_raw(
                pcbs=[
                    {
                        "name": "PCB1",
                        "state": "passed",
                        "totalCount": 2,
                        "failedItems": 0,
                        "violations": [],
                    }
                ]
            ),
            "违规数=2",
            id="pcb_passed_with_positive_total_count",
        ),
        pytest.param(
            make_raw(bom_b64=None),
            "BOM 为空",
            id="bom_is_none",
        ),
        pytest.param(
            make_raw(bom_b64=make_bom_b64(rows=())),
            "BOM 为空",
            id="bom_header_only",
        ),
        pytest.param(
            make_raw(bom_b64=make_bom_b64(rows=(("1", "R1", "1", "R0603", ""),))),
            "立创编号",
            id="bom_missing_supplier_part",
        ),
        pytest.param(
            make_raw(
                bom_b64=make_bom_b64(
                    header=("No.", "Designator", "Quantity", "Footprint"),
                    rows=(("1", "R1", "1", "R0603"),),
                )
            ),
            "缺少必需列",
            id="bom_missing_required_column",
        ),
    ],
)
def test_fail_cases(raw: dict[str, Any], expected_substr: str):
    res = l1.judge(raw)
    assert res.status == "FAIL"
    assert res.conditionals == []
    assert any(expected_substr in reason for reason in res.reasons)
    assert all("警告" not in reason for reason in res.reasons)


@pytest.mark.parametrize(
    ("raw", "expected_substr"),
    [
        pytest.param(
            make_raw(errors=["采集脚本超时"]),
            "采集脚本超时",
            id="raw_errors_non_empty",
        ),
        pytest.param(
            {k: v for k, v in make_raw().items() if k != "pcbs"},
            "缺少必需字段",
            id="missing_required_field",
        ),
        pytest.param(
            make_raw(schematics=[], pcbs=[]),
            "未检测到任何原理图或 PCB",
            id="empty_schematics_and_pcbs",
        ),
        pytest.param(
            make_raw(bom_b64="!!!invalid-base64!!!"),
            "base64 解码失败",
            id="invalid_bom_base64",
        ),
    ],
)
def test_error_cases(raw: dict[str, Any], expected_substr: str):
    res = l1.judge(raw)
    assert res.status == "ERROR"
    assert res.conditionals == []
    assert any(expected_substr in reason for reason in res.reasons)


@pytest.mark.parametrize("bad_raw", [None, [], "not-a-dict", 42])
def test_non_dict_raw_is_error(bad_raw: Any):
    res = l1.judge(bad_raw)
    assert res.status == "ERROR"
    assert res.conditionals == []
    assert res.summary["stock_check"] == "NOT_RUN"
    assert res.summary["schematic_warnings"] == 0
    assert any("预期为 JSON 对象" in reason for reason in res.reasons)


def test_warn_with_raw_errors_is_error():
    raw = make_raw(
        errors=["采集脚本异常"],
        schematics=[
            {
                "name": "Sch1",
                "page": "P1",
                "violations": [{"rule": "FloatingPin", "type": "warn"}],
            }
        ],
    )
    res = l1.judge(raw)
    assert res.status == "ERROR"
    assert res.conditionals == []
    assert any("采集脚本异常" in reason for reason in res.reasons)
    assert all("FloatingPin" not in reason for reason in res.reasons)
    assert res.summary["schematic_violations"] == 0
    assert res.summary["schematic_warnings"] == 1


def test_error_takes_precedence_over_fail():
    raw = make_raw(
        errors=["接口异常"],
        schematics=[
            {
                "name": "Sch1",
                "page": "P1",
                "violations": [{"rule": "PinCheck", "type": "error"}],
            }
        ],
        bom_b64=None,
    )
    res = l1.judge(raw)
    assert res.status == "ERROR"
    assert res.conditionals == []
    assert any("接口异常" in reason for reason in res.reasons)
    assert any("PinCheck(error)" in reason for reason in res.reasons)
    assert any("BOM 为空" in reason for reason in res.reasons)
