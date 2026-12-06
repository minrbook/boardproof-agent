"""超限预警项（warn_items）提取、L8 证书渲染与 CLI 输出测试。"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from boardproof import cli, l8, warn_items
from boardproof.verdict_arbiter import Verdict

try:
    from test_verify_with_stub_lceda import parse_cli_verify_output
except ImportError:
    from tests.test_verify_with_stub_lceda import parse_cli_verify_output


def _pack_with_warns(*, include_l3_gray: bool = True, include_l5_warn: bool = True) -> dict[str, Any]:
    l3_rows: list[dict[str, Any]] = [
        {
            "designator": "C1",
            "category": "capacitor",
            "item": "voltage",
            "stress": 5.0,
            "unit": "V",
            "worst_vin_v": 5.0,
            "rated": 25.0,
            "derated_limit": 15.0,
            "ratio_to_rated": 0.2,
            "ratio_to_derated": 5.0 / 15.0,
            "status": "PASS",
        },
        {
            "designator": "D2",
            "category": "diode",
            "item": "surge_current",
            "stress": None,
            "unit": "A",
            "worst_vin_v": None,
            "rated": None,
            "derated_limit": None,
            "ratio_to_rated": None,
            "ratio_to_derated": None,
            "status": "UNCHECKED",
            "note": "[L3] D2 浪涌/续流电流未检：L2 只做稳态工作点，不仿真开关瞬态（NASA S1 Table 4 Surge Current 0.50）",
            "profile_source": {
                "document": "NASA/TP—2003–212242",
                "table": "Section S1 Table 4",
                "pdf_page": 270,
            },
        },
        {
            "designator": "R9",
            "category": "resistor",
            "item": "power",
            "stress": 0.2,
            "unit": "W",
            "worst_vin_v": 5.0,
            "rated": 0.1,
            "derated_limit": 0.06,
            "ratio_to_rated": 2.0,
            "ratio_to_derated": 0.2 / 0.06,
            "status": "OVER_RATED",
        },
    ]
    if include_l3_gray:
        l3_rows.append(
            {
                "designator": "K1",
                "category": "relay",
                "item": "contact_current",
                "stress": 3.0,
                "unit": "A",
                "worst_vin_v": None,
                "rated": 10.0,
                "derated_limit": 2.5,
                "ratio_to_rated": 0.3,
                "ratio_to_derated": 1.2,
                "status": "GRAY",
                "stress_source": "spec operating：测试用示例值",
            }
        )

    l5_rows: list[dict[str, Any]] = [
        {
            "net": "5V",
            "layer": 1,
            "drop_pct": 0.01,
            "drop_ratio": 0.01,
            "j_a_per_mm2": 1.3,
            "j_ratio": 0.065,
            "status": "PASS",
        }
    ]
    if include_l5_warn:
        l5_rows.extend(
            [
                {
                    "net": "HV_COM",
                    "layer": 1,
                    "drop_pct": 1.29,
                    "drop_ratio": 1.29,
                    "j_a_per_mm2": 337.4578,
                    "j_ratio": 16.87289,
                    "status": "WARN",
                },
                {
                    "net": "HV_NO",
                    "layer": 2,
                    "drop_pct": 0.40,
                    "drop_ratio": 0.40,
                    "j_a_per_mm2": 45.0,
                    "j_ratio": 2.25,
                    "status": "WARN",
                },
            ]
        )

    return {
        "schema_version": 9,
        "generated_at": "2026-12-06T21:00:00+08:00",
        "verdict": "CONDITIONAL",
        "project": {
            "path": "demo.eprj2",
            "kind": "eprj2",
            "sha256_before": "a" * 64,
            "sha256_after": "a" * 64,
            "unchanged": True,
        },
        "blocking_reasons": [],
        "human_eco": [],
        "conditionals": [
            "[L3] K1 的 contact_current 应力 3 A 超过降额限 2.5 A 但未超过额定 10 A（是降额限的 1.2 倍，额定应力比 0.30）",
            "[L5] 网络 HV_COM 层 1 电流密度估算 337.46 A/mm² 超过预警门限 20 A/mm²，是门限的 16.9 倍",
        ],
        "not_run": [],
        "layers": {
            "L1": {"status": "PASS", "required": True, "name": "官方 ERC/DRC 与 BOM"},
            "L2": {"status": "PASS", "required": True, "name": "ngspice 仿真"},
            "L3": {
                "status": "WARN",
                "required": True,
                "name": "降额",
                "rows": l3_rows,
                "unchecked": [
                    {
                        "designator": "D2",
                        "item": "surge_current",
                        "reason": "[L3] D2 浪涌/续流电流未检：L2 只做稳态工作点，不仿真开关瞬态（NASA S1 Table 4 Surge Current 0.50）",
                    }
                ],
            },
            "L4": {"status": "PASS", "required": True, "name": "爬电/电气间隙", "pairs": []},
            "L5": {
                "status": "WARN" if include_l5_warn else "PASS",
                "required": True,
                "name": "I²R 估算",
                "thresholds": {
                    "max_drop_pct": 1.0,
                    "max_current_density_a_per_mm2": 20.0,
                },
                "rows": l5_rows,
            },
            "L6": {"status": "PASS", "required": True, "name": "变异自证", "kill_rate": 1.0, "min_kill_rate": 1.0},
            "L7": {"status": "NOT_RUN", "required": False, "name": "多模型台账"},
            "L8": {"status": "PASS", "required": True, "name": "追溯证书"},
        },
    }


def test_collect_extracts_l3_gray_and_l5_warn_with_ratios() -> None:
    pack = _pack_with_warns(include_l3_gray=True, include_l5_warn=True)
    items = warn_items.collect(pack)

    assert len(items) == 4
    assert items[0] == {
        "layer": "L3",
        "target": "K1",
        "metric": "contact_current",
        "actual": 3.0,
        "unit": "A",
        "limit": 2.5,
        "limit_label": "降额限",
        "ratio": pytest.approx(1.2),
    }
    assert items[1] == {
        "layer": "L5",
        "target": "网络 HV_COM 层 1",
        "metric": "电流密度",
        "actual": pytest.approx(337.4578),
        "unit": "A/mm²",
        "limit": 20.0,
        "limit_label": "门限",
        "ratio": pytest.approx(16.87289),
    }
    assert items[2] == {
        "layer": "L5",
        "target": "网络 HV_COM 层 1",
        "metric": "压降",
        "actual": pytest.approx(1.29),
        "unit": "%",
        "limit": 1.0,
        "limit_label": "门限",
        "ratio": pytest.approx(1.29),
    }
    # HV_NO 层 2 仅电流密度超限，压降 0.40% <= 1.0% 不应入选
    assert items[3] == {
        "layer": "L5",
        "target": "网络 HV_NO 层 2",
        "metric": "电流密度",
        "actual": 45.0,
        "unit": "A/mm²",
        "limit": 20.0,
        "limit_label": "门限",
        "ratio": pytest.approx(2.25),
    }

    assert (
        warn_items.format_line(items[0])
        == "L3 K1 contact_current：实际 3 A，降额限 2.5 A，是降额限的 1.2 倍"
    )
    assert (
        warn_items.format_line(items[1])
        == "L5 网络 HV_COM 层 1 电流密度：实际 337.46 A/mm²，门限 20 A/mm²，是门限的 16.9 倍"
    )
    assert (
        warn_items.format_line(items[2])
        == "L5 网络 HV_COM 层 1 压降：实际 1.29%，门限 1%，是门限的 1.3 倍"
    )


def test_collect_empty_when_no_warn_items() -> None:
    pack = _pack_with_warns(include_l3_gray=False, include_l5_warn=False)
    assert warn_items.collect(pack) == []
    assert warn_items.collect({}) == []


def test_l8_renders_warn_section_and_omits_when_empty() -> None:
    pack_warn = _pack_with_warns(include_l3_gray=True, include_l5_warn=True)
    # 同时验证 build_traceability 对 UNCHECKED 行与 unchecked 列表不重复，且 None 不报错
    trace_rows = l8.build_traceability(pack_warn)
    surge_trace = [r for r in trace_rows if r["req_id"] == "L3.D2.surge_current"]
    assert len(surge_trace) == 1
    assert surge_trace[0]["status"] == "UNCHECKED"

    pack_warn["traceability_matrix"] = trace_rows
    md = l8.render_markdown(pack_warn)
    html_doc = l8.render_html(pack_warn)

    heading = "超限预警项（WARN）：实际值 / 门限 / 倍数"
    assert heading in md
    assert md.index("## 结论明细") < md.index(f"## {heading}") < md.index("## 各层状态（L1–L8）")
    assert "| 层 | 对象 | 指标 | 实际值 | 门限 | 倍数 |" in md
    assert "**16.9 倍**" in md
    assert "**1.3 倍**" in md
    assert "**1.2 倍**" in md

    assert heading in html_doc
    assert (
        html_doc.index("<h2>结论明细</h2>")
        < html_doc.index(f"<h2>{heading}</h2>")
        < html_doc.index("<h2>各层状态（L1–L8）</h2>")
    )
    assert '<td class="warn-ratio">16.9 倍</td>' in html_doc
    assert '<td class="warn-ratio">1.2 倍</td>' in html_doc
    html_lower = html_doc.lower()
    assert "<script" not in html_lower
    assert "<link" not in html_lower
    assert "http://" not in html_lower
    assert "https://" not in html_lower

    # 无 WARN 项时不输出该节
    pack_clean = _pack_with_warns(include_l3_gray=False, include_l5_warn=False)
    assert heading not in l8.render_markdown(pack_clean)
    assert heading not in l8.render_html(pack_clean)


def test_cli_verify_prints_warn_items_and_parse_helper_handles_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pack = _pack_with_warns(include_l3_gray=True, include_l5_warn=True)
    pack_path = tmp_path / "trust_evidence_pack.json"
    pack_path.write_text(json.dumps(pack, ensure_ascii=False), encoding="utf-8")

    fake_decision = SimpleNamespace(
        verdict=Verdict.CONDITIONAL,
        reasons=[],
        human_eco=[],
        conditionals=list(pack["conditionals"]),
        not_run=[],
    )
    monkeypatch.setattr(
        cli,
        "run_verify",
        lambda project, out, spec_path=None, **_kw: (fake_decision, pack_path),
    )

    with pytest.raises(SystemExit) as exc:
        cli.main(["verify", "demo.eprj2", "--out", str(tmp_path)])
    assert exc.value.code == 1
    out = capsys.readouterr().out
    lines = out.splitlines()

    assert "超限预警项（实际值 / 门限 / 倍数）：" in lines
    expected_line = "- L5 网络 HV_COM 层 1 电流密度：实际 337.46 A/mm²，门限 20 A/mm²，是门限的 16.9 倍"
    assert expected_line in lines
    assert lines.index("灰区项：") < lines.index("超限预警项（实际值 / 门限 / 倍数）：") < lines.index(f"证据包：{pack_path}")

    # 既有 parse_cli_verify_output 跳过超限预警项且保留四段映射不被破坏
    verdict, sections, parsed_path = parse_cli_verify_output(out)
    assert verdict == "CONDITIONAL"
    assert parsed_path == pack_path
    assert list(sections.keys()) == ["灰区项："]
    assert sections["灰区项："] == pack["conditionals"]

    # 无 WARN 项时不打印该节
    pack_clean = _pack_with_warns(include_l3_gray=False, include_l5_warn=False)
    pack_path.write_text(json.dumps(pack_clean, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(SystemExit) as exc2:
        cli.main(["verify", "demo.eprj2", "--out", str(tmp_path)])
    assert exc2.value.code == 1
    out_clean = capsys.readouterr().out
    assert "超限预警项（实际值 / 门限 / 倍数）：" not in out_clean
