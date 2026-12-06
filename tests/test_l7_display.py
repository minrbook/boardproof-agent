"""追溯证书 Markdown / HTML 中 L7 非必需未运行展示测试。"""

import json
import re
from pathlib import Path
from typing import Any

from boardproof import l8


def _minimal_pack(*, l7_required: bool = False, l7_status: str = "NOT_RUN", l4_status: str = "PASS") -> dict[str, Any]:
    """构造不依赖外部工具的最小证据包。"""
    default_names = getattr(l8, "DEFAULT_LAYER_NAMES", {})
    layers: dict[str, dict[str, Any]] = {}
    for code in ("L1", "L2", "L3", "L4", "L5", "L6", "L8"):
        status = l4_status if code == "L4" else "PASS"
        layers[code] = {
            "name": default_names.get(code, code),
            "required": True,
            "status": status,
            "note": "通过" if status == "PASS" else "待执行",
        }
    layers["L7"] = {
        "name": default_names.get("L7", "L7"),
        "required": l7_required,
        "status": l7_status,
        "note": "跳过可选检查",
    }
    return {
        "verdict": "VERIFIED",
        "layers": layers,
        "traceability_matrix": [
            {
                "req_id": "R-L1",
                "layer": "L1",
                "verification_method": "自动校验",
                "requirement": "工程与网表完整",
                "source": "工程输入",
                "status": "PASS",
                "evidence_ref": "layers.L1",
                "residual_risk": "无",
            },
            {
                "req_id": "R-L4",
                "layer": "L4",
                "verification_method": "仿真校验",
                "requirement": "关键电路工作点验证",
                "source": "默认规则",
                "status": l4_status,
                "evidence_ref": "layers.L4",
                "residual_risk": "低",
            },
            {
                "req_id": "R-L7",
                "layer": "L7",
                "verification_method": "可选检查",
                "requirement": "可选扩展审查",
                "source": "默认规则",
                "status": l7_status,
                "evidence_ref": "layers.L7",
                "residual_risk": "低",
            },
        ],
    }


def _call_write_bundle(pack: dict[str, Any], out_dir: Path) -> Path:
    """按 write_bundle(out_dir, dir_name, pack, artifacts) 写出证据包。"""
    return l8.write_bundle(out_dir, "demo_l7", pack, {})


def _split_md_row(line: str) -> list[str]:
    """拆分 Markdown 表格行为单元格列表。"""
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _extract_html_rows(html_text: str) -> list[tuple[str, list[str]]]:
    """提取 HTML 表格行及其单元格文本。"""
    rows: list[tuple[str, list[str]]] = []
    for tr in re.findall(r"<tr\b[^>]*>.*?</tr>", html_text, flags=re.S):
        tds = re.findall(r"<td\b[^>]*>(.*?)</td>", tr, flags=re.S)
        rows.append((tr, tds))
    return rows


def test_write_bundle_displays_optional_l7_and_keeps_json_not_run(tmp_path: Path) -> None:
    """非必需 L7 在证书 md/html 展示为「非必需，未运行」，JSON 语义保持 NOT_RUN。"""
    pack = _minimal_pack(l7_required=False, l7_status="NOT_RUN")
    _call_write_bundle(pack, tmp_path)

    pack_files = sorted(tmp_path.rglob("trust_evidence_pack.json"))
    md_files = sorted(tmp_path.rglob("*.md"))
    html_files = sorted(tmp_path.rglob("*.html"))
    assert len(pack_files) == 1, "证据包目录缺少 trust_evidence_pack.json"
    assert md_files, "证据包目录缺少 Markdown 追溯证书"
    assert html_files, "证据包目录缺少 HTML 追溯证书"

    md_text = md_files[0].read_text(encoding="utf-8")
    assert "## 追溯矩阵" in md_text, "Markdown 证书缺少追溯矩阵章节"
    summary_section, matrix_section = md_text.split("## 追溯矩阵", maxsplit=1)

    md_l7_layer_rows = [
        line
        for line in summary_section.splitlines()
        if line.strip().startswith("|") and _split_md_row(line)[0] == "L7"
    ]
    assert md_l7_layer_rows, "Markdown 各层状态表缺少 L7 行"
    for row in md_l7_layer_rows:
        assert "非必需，未运行" in row
        assert "NOT_RUN" not in row

    md_l7_matrix_rows = [
        line
        for line in matrix_section.splitlines()
        if line.strip().startswith("|") and len(_split_md_row(line)) >= 6 and _split_md_row(line)[1] == "L7"
    ]
    assert md_l7_matrix_rows, "Markdown 追溯矩阵缺少 L7 行"
    for row in md_l7_matrix_rows:
        cells = _split_md_row(row)
        assert cells[5] == "非必需，未运行"
        assert "NOT_RUN" not in row

    html_text = html_files[0].read_text(encoding="utf-8")
    html_rows = _extract_html_rows(html_text)

    html_l7_layer_rows = [
        (tr, tds) for tr, tds in html_rows if len(tds) == 5 and tds[0].strip() == "<code>L7</code>"
    ]
    assert html_l7_layer_rows, "HTML 各层状态表缺少 L7 行"
    for tr, tds in html_l7_layer_rows:
        assert "非必需，未运行" in tds[3]
        assert "badge-muted" in tds[3]
        assert "NOT_RUN" not in tr

    html_l7_matrix_rows = [
        (tr, tds) for tr, tds in html_rows if len(tds) == 8 and tds[1].strip() == "<code>L7</code>"
    ]
    assert html_l7_matrix_rows, "HTML 追溯矩阵缺少 L7 行"
    for tr, tds in html_l7_matrix_rows:
        assert "非必需，未运行" in tds[5]
        assert "badge-muted" in tds[5]
        assert "NOT_RUN" not in tr

    written_pack = json.loads(pack_files[0].read_text(encoding="utf-8"))
    assert written_pack["layers"]["L7"]["status"] == "NOT_RUN"
    assert written_pack["layers"]["L7"]["required"] is False
    for item in written_pack.get("traceability_matrix", []):
        if isinstance(item, dict) and item.get("layer") == "L7":
            assert item.get("status") == "NOT_RUN"


def test_required_layer_not_run_still_displays_not_run() -> None:
    """必需层未运行时，证书仍应如实显示 NOT_RUN，不得显示为非必需。"""
    pack = _minimal_pack(l7_required=True, l7_status="NOT_RUN", l4_status="NOT_RUN")
    md_text = l8.render_markdown(pack)
    html_text = l8.render_html(pack)

    summary_section, matrix_section = md_text.split("## 追溯矩阵", maxsplit=1)
    for code in ("L4", "L7"):
        layer_rows = [
            line
            for line in summary_section.splitlines()
            if line.strip().startswith("|") and _split_md_row(line)[0] == code
        ]
        assert layer_rows
        for row in layer_rows:
            assert "NOT_RUN" in row
            assert "非必需，未运行" not in row

        matrix_rows = [
            line
            for line in matrix_section.splitlines()
            if line.strip().startswith("|") and len(_split_md_row(line)) >= 6 and _split_md_row(line)[1] == code
        ]
        assert matrix_rows
        for row in matrix_rows:
            assert _split_md_row(row)[5] == "NOT_RUN"
            assert "非必需，未运行" not in row

    html_rows = _extract_html_rows(html_text)
    for code in ("L4", "L7"):
        layer_rows_html = [
            (tr, tds) for tr, tds in html_rows if len(tds) == 5 and tds[0].strip() == f"<code>{code}</code>"
        ]
        assert layer_rows_html
        for tr, tds in layer_rows_html:
            assert "NOT_RUN" in tds[3]
            assert "非必需，未运行" not in tr

        matrix_rows_html = [
            (tr, tds) for tr, tds in html_rows if len(tds) == 8 and tds[1].strip() == f"<code>{code}</code>"
        ]
        assert matrix_rows_html
        for tr, tds in matrix_rows_html:
            assert "NOT_RUN" in tds[5]
            assert "非必需，未运行" not in tr


def test_display_layer_status_and_badge_html() -> None:
    """校验状态展示辅助函数与徽章 muted 样式映射。"""
    assert l8._display_layer_status("L7", "NOT_RUN", False) == "非必需，未运行"
    assert l8._display_layer_status("L7", "NOT_RUN", None) == "非必需，未运行"
    assert l8._display_layer_status("L7", "NOT_RUN", True) == "NOT_RUN"
    assert l8._display_layer_status("L7", "PASS", False) == "PASS"
    assert l8._display_layer_status("L4", "NOT_RUN", None) == "NOT_RUN"
    assert l8._display_layer_status("L4", "NOT_RUN", False) == "非必需，未运行"

    assert l8._badge_html("非必需，未运行") == '<span class="badge badge-muted">非必需，未运行</span>'
    assert l8._badge_html("NOT_RUN") == '<span class="badge badge-muted">NOT_RUN</span>'
