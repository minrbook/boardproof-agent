"""L6 变异自证单元测试与真实 ngspice 集成测试。"""

from collections.abc import Callable
import copy
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from boardproof import l6
from boardproof.verdict_arbiter import Evidence, Verdict, arbitrate
from test_verify_with_stub_lceda import (
    CASE1_ENET_TEXT,
    CASE1_PCB_GEOMETRY_JSON,
    CASE1_SPEC_YAML,
    make_bom_b64,
)

CASE1_SPEC_PATH = (
    Path(__file__).resolve().parents[1]
    / "cases"
    / "case1_pwr_led"
    / "acceptance_spec.yaml"
)


def _make_case1_raw(**overrides: Any) -> dict[str, Any]:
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
        "pcb_geometry": [json.loads(CASE1_PCB_GEOMETRY_JSON)],
        "geometry_errors": [],
        "bom_b64": make_bom_b64(),
        "enet": CASE1_ENET_TEXT,
        "enet_errors": [],
        "errors": [],
    }
    raw.update(overrides)
    return raw


def _write_temp_spec(
    tmp_path: Path,
    mutate: Callable[[dict[str, Any]], None],
    filename: str = "acceptance_spec.yaml",
) -> Path:
    doc = yaml.safe_load(CASE1_SPEC_YAML)
    mutate(doc)
    spec_file = tmp_path / filename
    spec_file.write_text(
        yaml.safe_dump(doc, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return spec_file


def test_l6_case1_spec_pass_and_raw_unchanged():
    raw = _make_case1_raw()
    raw_before = copy.deepcopy(raw)

    result = l6.run(raw, CASE1_SPEC_PATH, lambda: "hash_fixed")

    assert raw == raw_before
    assert result.status == "PASS"
    assert result.reasons == []
    assert result.conditionals == []
    assert result.min_kill_rate == 1.0
    assert result.kill_rate == 1.0
    assert result.details["integrity"] == {
        "before": "hash_fixed",
        "after": "hash_fixed",
    }
    assert "不重跑官方 ERC/DRC" in result.details["note"]
    assert "lceda-pro" in result.details["note"]
    assert "暂缓" in result.details["note"]
    assert result.details["counts"] == {
        "total": 5,
        "valid": 4,
        "killed": 4,
        "not_applicable": 1,
        "invalid": 0,
    }

    by_id = {item["id"]: item for item in result.details["mutants"]}

    m3 = by_id["M3_CLEARANCE_SHRINK"]
    assert m3["status"] == "NOT_APPLICABLE"
    assert m3["killed"] is False
    assert m3["not_applicable_reason"]

    for mid in ("M1_NET_OPEN", "M5_CROSS_DOMAIN"):
        m = by_id[mid]
        assert m["status"] == "KILLED"
        assert m["killed"] is True
        assert m["caught_by_layer_error_only"] is False
        l2_hits = [hit for hit in m["caught_by"] if hit["layer"] == "L2"]
        assert len(l2_hits) == 1
        assert l2_hits[0]["kind"] == "rule"
        assert any("I_D1" in reason for reason in l2_hits[0]["reasons"])

    m2 = by_id["M2_CAP_UNDERRATED"]
    assert m2["status"] == "KILLED"
    assert m2["killed"] is True
    assert m2["caught_by_layer_error_only"] is False
    l3_hits = [hit for hit in m2["caught_by"] if hit["layer"] == "L3"]
    assert len(l3_hits) == 1
    assert l3_hits[0]["kind"] == "rule"
    assert any("C1" in reason for reason in l3_hits[0]["reasons"])

    m4 = by_id["M4_BOM_NO_LCSC"]
    assert m4["status"] == "KILLED"
    assert m4["killed"] is True
    assert m4["caught_by_layer_error_only"] is False
    l1_hits = [hit for hit in m4["caught_by"] if hit["layer"] == "L1"]
    assert len(l1_hits) == 1
    assert l1_hits[0]["kind"] == "rule"
    assert any("立创编号" in reason for reason in l1_hits[0]["reasons"])


def test_l6_disabled_l3_fails_and_arbitrates_unverified_checker():
    raw = _make_case1_raw()

    result = l6.run(
        raw,
        CASE1_SPEC_PATH,
        lambda: "hash_fixed",
        _disabled_layers=frozenset({"L3"}),
    )

    assert result.status == "FAIL"
    assert result.min_kill_rate == 1.0
    assert result.kill_rate == 0.75
    assert any("M2_CAP_UNDERRATED" in reason for reason in result.reasons)
    assert any("低于 spec 要求" in reason for reason in result.reasons)

    by_id = {item["id"]: item for item in result.details["mutants"]}
    assert by_id["M2_CAP_UNDERRATED"]["status"] == "SURVIVED"
    assert by_id["M2_CAP_UNDERRATED"]["killed"] is False

    decision = arbitrate(
        Evidence(
            l1_passed=True,
            min_kill_rate=result.min_kill_rate,
            kill_rate=result.kill_rate,
        )
    )
    assert decision.verdict is Verdict.UNVERIFIED_CHECKER


@pytest.mark.parametrize(
    "mutator",
    [
        pytest.param(lambda doc: doc.pop("l6"), id="missing_l6"),
        pytest.param(lambda doc: doc["l6"].pop("min_kill_rate"), id="missing_min_kill_rate"),
        pytest.param(
            lambda doc: doc["l6"].__setitem__("min_kill_rate", 1.5),
            id="min_kill_rate_gt_1",
        ),
        pytest.param(
            lambda doc: doc["l6"].__setitem__("min_kill_rate", True),
            id="min_kill_rate_bool",
        ),
        pytest.param(
            lambda doc: doc["l6"]["mutants"][0].__setitem__("category", "unknown_cat"),
            id="unknown_category",
        ),
        pytest.param(
            lambda doc: doc["l6"]["mutants"][0]["target"].pop("pin"),
            id="missing_target_field",
        ),
    ],
)
def test_l6_invalid_spec_returns_error(
    tmp_path: Path, mutator: Callable[[dict[str, Any]], None]
):
    spec_file = _write_temp_spec(tmp_path, mutator)

    result = l6.run(_make_case1_raw(), spec_file, lambda: "hash_fixed")

    assert result.status == "ERROR"
    assert result.reasons


def test_l6_missing_designator_mutant_is_invalid_and_excluded(tmp_path: Path):
    def _add_invalid_mutant(doc: dict[str, Any]) -> None:
        doc["l6"]["mutants"].append(
            {
                "id": "M9_NO_SUCH_PART",
                "category": "attr_set",
                "summary": "修改不存在器件 R999 的属性",
                "target": {"designator": "R999", "attr": "Value", "value": "10k"},
                "expected_layer": "L2",
            }
        )

    spec_file = _write_temp_spec(tmp_path, _add_invalid_mutant)
    result = l6.run(_make_case1_raw(), spec_file, lambda: "hash_fixed")

    assert result.status == "PASS"
    assert result.kill_rate == 1.0
    assert result.details["counts"] == {
        "total": 6,
        "valid": 4,
        "killed": 4,
        "not_applicable": 1,
        "invalid": 1,
    }
    by_id = {item["id"]: item for item in result.details["mutants"]}
    m9 = by_id["M9_NO_SUCH_PART"]
    assert m9["status"] == "INVALID"
    assert m9["killed"] is False
    assert m9["invalid_reason"] and "R999" in m9["invalid_reason"]
    assert any(
        "M9_NO_SUCH_PART" in cond and "不计入击杀率分母" in cond
        for cond in result.conditionals
    )


def test_l6_integrity_mismatch_returns_sandbox_violation_error():
    hashes = iter(["hash_before_001", "hash_after_002"])

    result = l6.run(_make_case1_raw(), CASE1_SPEC_PATH, lambda: next(hashes))

    assert result.status == "ERROR"
    assert any("SANDBOX_INTEGRITY_VIOLATION" in reason for reason in result.reasons)
    assert result.details["integrity"] == {
        "before": "hash_before_001",
        "after": "hash_after_002",
    }


def test_l6_caught_by_layer_error_only(tmp_path: Path):
    def _set_unparseable_r1_value(doc: dict[str, Any]) -> None:
        doc["l6"]["mutants"] = [
            {
                "id": "M_BAD_R1_VAL",
                "category": "attr_set",
                "summary": "将 R1 阻值改为无法解析的 abc",
                "target": {"designator": "R1", "attr": "Value", "value": "abc"},
                "expected_layer": "L2",
            }
        ]

    spec_file = _write_temp_spec(tmp_path, _set_unparseable_r1_value)
    result = l6.run(_make_case1_raw(), spec_file, lambda: "hash_fixed")

    assert result.status == "PASS"
    assert result.kill_rate == 1.0
    m = result.details["mutants"][0]
    assert m["status"] == "KILLED"
    assert m["killed"] is True
    assert m["caught_by_layer_error_only"] is True
    assert any(
        hit["layer"] == "L2" and hit["kind"] == "layer_error"
        for hit in m["caught_by"]
    )


def test_l6_all_mutants_not_applicable_fails_with_none_kill_rate(tmp_path: Path):
    def _only_not_applicable(doc: dict[str, Any]) -> None:
        doc["l6"]["mutants"] = [
            item
            for item in doc["l6"]["mutants"]
            if item["id"] == "M3_CLEARANCE_SHRINK"
        ]

    spec_file = _write_temp_spec(tmp_path, _only_not_applicable)
    result = l6.run(_make_case1_raw(), spec_file, lambda: "hash_fixed")

    assert result.status == "FAIL"
    assert result.kill_rate is None
    assert result.min_kill_rate == 1.0
    assert result.reasons == ["[L6] 无有效变异，无法自证"]
    assert result.details["counts"] == {
        "total": 1,
        "valid": 0,
        "killed": 0,
        "not_applicable": 1,
        "invalid": 0,
    }


def test_l6_caught_by_other_layer_only_is_survived(tmp_path: Path):
    def _wrong_expected_layer(doc: dict[str, Any]) -> None:
        doc["l6"]["mutants"] = [
            {
                "id": "M4_WRONG_LAYER",
                "category": "bom_clear_lcsc",
                "summary": "去掉 R1 立创编号但错误预期 L2 捕获",
                "target": {"designator": "R1"},
                "expected_layer": "L2",
            }
        ]

    spec_file = _write_temp_spec(tmp_path, _wrong_expected_layer)
    result = l6.run(_make_case1_raw(), spec_file, lambda: "hash_fixed")

    assert result.status == "FAIL"
    assert result.kill_rate == 0.0
    m = result.details["mutants"][0]
    assert m["status"] == "SURVIVED"
    assert m["killed"] is False
    assert any(hit["layer"] == "L1" and hit["kind"] == "rule" for hit in m["caught_by"])


def test_l6_bom_multi_designator_cell_is_cleared_and_caught(tmp_path: Path):
    def _only_bom_mutant(doc: dict[str, Any]) -> None:
        doc["l6"]["mutants"] = [
            {
                "id": "M4_MULTI_DES",
                "category": "bom_clear_lcsc",
                "summary": "清空多设计标号单元格中 R1 所在行的立创编号",
                "target": {"designator": "R1"},
                "expected_layer": "L1",
            }
        ]

    spec_file = _write_temp_spec(tmp_path, _only_bom_mutant)
    raw = _make_case1_raw(
        bom_b64=make_bom_b64(rows=(("1", "R2, R1", "2", "R0603", "C25804"),))
    )
    result = l6.run(raw, spec_file, lambda: "hash_fixed")

    assert result.status == "PASS"
    assert result.kill_rate == 1.0
    assert result.details["mutants"][0]["status"] == "KILLED"


def test_l6_baseline_error_and_non_dict_raw_return_error():
    err_non_dict = l6.run(None, CASE1_SPEC_PATH, lambda: "hash_fixed")
    assert err_non_dict.status == "ERROR"
    assert err_non_dict.reasons

    err_baseline = l6.run(
        _make_case1_raw(errors=["采集异常"]),
        CASE1_SPEC_PATH,
        lambda: "hash_fixed",
    )
    assert err_baseline.status == "ERROR"
    assert any("基线存在层错误，无法自证" in reason for reason in err_baseline.reasons)
