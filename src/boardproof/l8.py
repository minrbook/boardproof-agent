"""L8 追溯证书与证据包防篡改：追溯矩阵生成、MD/HTML 证书渲染、原子落盘与 SHA-256 清单校验。"""

import copy
import hashlib
import html
import importlib.metadata
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import tempfile
from typing import Any

from boardproof import warn_items
from boardproof.layers import format_layer, is_layer_id

PACK_FILENAME = "trust_evidence_pack.json"
CERT_MD_FILENAME = "TRUST_CERTIFICATE.md"
CERT_HTML_FILENAME = "TRUST_CERTIFICATE.html"
MANIFEST_FILENAME = "artifact_manifest.json"
ARTIFACTS_DIRNAME = "artifacts"

MANIFEST_VERSION = 1
MANIFEST_ALGORITHM = "sha256"

L8_NOTE = "SHA-256 清单只能发现证据包内容被改动，不能防止整体重新生成；没有数字签名"

DISCLAIMERS: tuple[str, str] = (
    "本证书仅为设计评审归档与追溯用途，不是医疗器械注册申报文件，也不是安规或 NASA 认证。",
    "各层结论只对所列输入、模型与门限成立，不代表实物性能；请结合人工评审使用。",
)

LAYER_ORDER: tuple[str, ...] = ("L1", "L2", "L3", "L4", "L5", "L6", "L7", "L8")

DEFAULT_LAYER_NAMES: dict[str, str] = {
    "L1": "官方 ERC/DRC 与 BOM",
    "L2": "ngspice 仿真",
    "L3": "降额",
    "L4": "爬电/电气间隙",
    "L5": "I²R 估算",
    "L6": "变异自证",
    "L7": "多模型台账",
    "L8": "追溯证书",
}

VERIFICATION_METHODS: dict[str, str] = {
    "L1": "lceda-pro 官方 ERC/DRC 与 BOM 检查",
    "L2": "ngspice 批处理仿真",
    "L3": "NASA EEE-INST-002 降额核算",
    "L4": "自研几何量测",
    "L5": "直流 I²R 估算",
    "L6": "内存变异自证",
    "L7": "多模型评审",
    "L8": "SHA-256 清单",
}

RESIDUAL_RISKS: dict[str, str] = {
    "L1": "依赖 lceda-pro 官方规则检查与 BOM 字段完整性，不验证电气性能与器件供货",
    "L2": "使用理想元件与简化直流/瞬态模型，不含上电过程与寄生参数",
    "L3": "仅针对仿真工作点与 desktop profile 降额门限，未覆盖瞬态峰值与缺失热参数的器件",
    "L4": "仅支持同层表层焊盘/走线/过孔/板框 2D 几何量测，不做 3D 空气包络求解",
    "L5": "仅简单直流估算，未考虑铺铜散热、过孔热阻与环境对流，不等同热仿真",
    "L6": "只在内存中变异采集数据并重判，未修改真实工程重跑",
    "L7": "默认非必需",
    "L8": "SHA-256 清单只能发现证据包内容被改动，不能防止整体重新生成，且没有数字签名",
}

_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")

_STATUS_BADGE_CLASS: dict[str, str] = {
    "VERIFIED": "ok",
    "PASS": "ok",
    "KILLED": "ok",
    "CONDITIONAL": "warn",
    "WARN": "warn",
    "UNCHECKED": "warn",
    "HOLD_FOR_HUMAN_ECO": "info",
    "NOT_RUN": "muted",
    "NOT_APPLICABLE": "muted",
    "BLOCKED": "bad",
    "UNVERIFIED_CHECKER": "bad",
    "ENV_NOT_READY": "bad",
    "FAIL": "bad",
    "ERROR": "bad",
    "SURVIVED": "bad",
    "INVALID": "bad",
}


class EvidenceBuildError(Exception):
    """构建或原子落盘证据包失败时抛出的异常。"""


def _get_tool_info() -> dict[str, Any]:
    """获取当前 boardproof 工具名称与安装包版本（未安装时版本为 None）。"""
    try:
        version: str | None = importlib.metadata.version("boardproof")
    except importlib.metadata.PackageNotFoundError:
        version = None
    except Exception:
        version = None
    return {"name": "boardproof", "version": version}


def _sha256_file(file_path: Path) -> str:
    digest = hashlib.sha256()
    with file_path.open("rb") as fp:
        for chunk in iter(lambda: fp.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _fmt_num(value: Any) -> str:
    """将数值格式化为紧凑字符串（如 5.0 -> 5，3.3 -> 3.3）。"""
    if value is None:
        return "—"
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return f"{value:g}"
    return str(value)


def _extract_source(row: dict[str, Any]) -> Any:
    """从明细行中提取 source/basis/profile_source，缺失返回 None。"""
    for key in ("source", "basis", "profile_source"):
        val = row.get(key)
        if val is None or val == "":
            continue
        if isinstance(val, dict):
            parts = [
                str(val[k])
                for k in ("document", "table", "location", "section_page")
                if val.get(k)
            ]
            if val.get("pdf_page") is not None:
                parts.append(f"p.{val['pdf_page']}")
            if parts:
                return " / ".join(parts)
            return json.dumps(val, ensure_ascii=False)
        return val
    return None


def _make_trace_row(
    *,
    req_id: str,
    layer: str,
    requirement: str,
    status: str,
    evidence_ref: str,
    source: Any = None,
    residual_risk: str | None = None,
) -> dict[str, Any]:
    return {
        "req_id": req_id,
        "layer": layer,
        "verification_method": VERIFICATION_METHODS.get(layer, ""),
        "requirement": requirement,
        "source": source,
        "status": status,
        "evidence_ref": evidence_ref,
        "residual_risk": (
            residual_risk if residual_risk is not None else RESIDUAL_RISKS.get(layer, "")
        ),
    }


def _fallback_requirement(layer: str, layer_data: Any, default_desc: str) -> str:
    """为缺失、NOT_RUN 或 ERROR 的层生成兜底需求说明。"""
    if not isinstance(layer_data, dict):
        return f"{default_desc}（证据包缺少 {layer} 数据）"
    status = str(layer_data.get("status") or "NOT_RUN")
    reasons = layer_data.get("reasons")
    if isinstance(reasons, list) and reasons:
        first = str(reasons[0])
        return f"{default_desc}（{status}：{first}）"
    if status == "NOT_RUN":
        return f"{default_desc}（未执行）"
    return f"{default_desc}（状态：{status}）"


def _build_l1_rows(layers: dict[str, Any]) -> list[dict[str, Any]]:
    l1_data = layers.get("L1")
    if not isinstance(l1_data, dict):
        return [
            _make_trace_row(
                req_id="L1",
                layer="L1",
                requirement="官方 ERC/DRC 无错误，BOM 每行有立创编号（层数据缺失）",
                status="NOT_RUN",
                evidence_ref="/layers/L1",
            )
        ]
    status = str(l1_data.get("status") or "NOT_RUN")
    return [
        _make_trace_row(
            req_id="L1.erc_drc_bom",
            layer="L1",
            requirement="官方 ERC/DRC 无错误，BOM 每行有立创编号",
            status=status,
            evidence_ref="/layers/L1",
            source=_extract_source(l1_data),
        )
    ]


def _format_l2_assertion_req(assertion: dict[str, Any]) -> str:
    aid = str(assertion.get("id") or "assertion")
    is_current = (
        assertion.get("quantity") == "current"
        or "nominal_a" in assertion
        or ("element" in assertion and "net" not in assertion)
    )
    tol = _fmt_num(assertion.get("tolerance_pct"))
    if is_current:
        element = assertion.get("element") or aid
        nominal = _fmt_num(assertion.get("nominal_a"))
        return f"{element} 电流 {nominal}A ±{tol}%"
    net = assertion.get("net") or aid
    nominal = _fmt_num(assertion.get("nominal_v"))
    return f"{net} 电压 {nominal}V ±{tol}%"


def _build_l2_rows(layers: dict[str, Any]) -> list[dict[str, Any]]:
    l2_data = layers.get("L2")
    if not isinstance(l2_data, dict):
        return [
            _make_trace_row(
                req_id="L2",
                layer="L2",
                requirement=_fallback_requirement("L2", None, "ngspice 批处理仿真断言"),
                status="NOT_RUN",
                evidence_ref="/layers/L2",
            )
        ]
    l2_status = str(l2_data.get("status") or "NOT_RUN")
    points = l2_data.get("points")
    if l2_status in ("NOT_RUN", "ERROR") or not isinstance(points, list) or not points:
        return [
            _make_trace_row(
                req_id="L2",
                layer="L2",
                requirement=_fallback_requirement("L2", l2_data, "ngspice 批处理仿真断言"),
                status=l2_status,
                evidence_ref="/layers/L2",
            )
        ]

    first_point = points[0] if isinstance(points[0], dict) else {}
    first_assertions = first_point.get("assertions")
    if not isinstance(first_assertions, list) or not first_assertions:
        return [
            _make_trace_row(
                req_id="L2",
                layer="L2",
                requirement=_fallback_requirement("L2", l2_data, "ngspice 批处理仿真断言"),
                status=l2_status,
                evidence_ref="/layers/L2",
            )
        ]

    rows: list[dict[str, Any]] = []
    for a0 in first_assertions:
        if not isinstance(a0, dict) or not a0.get("id"):
            continue
        aid = str(a0["id"])
        all_pass = True
        for pt in points:
            pt_assertions = pt.get("assertions") if isinstance(pt, dict) else None
            if not isinstance(pt_assertions, list):
                all_pass = False
                break
            matched = next(
                (a for a in pt_assertions if isinstance(a, dict) and str(a.get("id")) == aid),
                None,
            )
            if matched is None or matched.get("pass") is not True:
                all_pass = False
                break
        rows.append(
            _make_trace_row(
                req_id=f"L2.{aid}",
                layer="L2",
                requirement=_format_l2_assertion_req(a0),
                status="PASS" if all_pass else "FAIL",
                evidence_ref="/layers/L2/points",
                source=_extract_source(a0),
            )
        )

    if not rows:
        return [
            _make_trace_row(
                req_id="L2",
                layer="L2",
                requirement=_fallback_requirement("L2", l2_data, "ngspice 批处理仿真断言"),
                status=l2_status,
                evidence_ref="/layers/L2",
            )
        ]
    return rows


def _format_l3_row_req(designator: str, stress_key: str, row: dict[str, Any]) -> str:
    if row.get("status") == "UNCHECKED" and row.get("note"):
        return str(row["note"])
    unit = str(row.get("unit") or "")
    derated = row.get("derated_limit")
    rated = row.get("rated")
    if derated is not None:
        base = f"{designator} {stress_key} ≤ 降额限值 {_fmt_num(derated)}{unit}"
        if rated is not None:
            return f"{base}（额定 {_fmt_num(rated)}{unit}）"
        return base
    return f"{designator} {stress_key} 降额核算"


def _build_l3_rows(layers: dict[str, Any]) -> list[dict[str, Any]]:
    l3_data = layers.get("L3")
    if not isinstance(l3_data, dict):
        return [
            _make_trace_row(
                req_id="L3",
                layer="L3",
                requirement=_fallback_requirement("L3", None, "元件降额核算"),
                status="NOT_RUN",
                evidence_ref="/layers/L3",
            )
        ]
    l3_status = str(l3_data.get("status") or "NOT_RUN")
    raw_rows = l3_data.get("rows") if isinstance(l3_data.get("rows"), list) else []
    raw_unchecked = (
        l3_data.get("unchecked") if isinstance(l3_data.get("unchecked"), list) else []
    )
    if l3_status in ("NOT_RUN", "ERROR") or (not raw_rows and not raw_unchecked):
        return [
            _make_trace_row(
                req_id="L3",
                layer="L3",
                requirement=_fallback_requirement("L3", l3_data, "元件降额核算"),
                status=l3_status,
                evidence_ref="/layers/L3",
            )
        ]

    rows: list[dict[str, Any]] = []
    seen_unchecked: set[tuple[str, str]] = set()
    for idx, row in enumerate(raw_rows):
        if not isinstance(row, dict):
            continue
        designator = str(row.get("designator") or f"row{idx}")
        # 实际证据包中 rows 以 item 字段表示应力项名称，stress 为数值；兼容仅填字符串 stress 的简写
        stress_key = row.get("item")
        if not stress_key:
            raw_stress = row.get("stress")
            stress_key = str(raw_stress) if raw_stress is not None else f"item{idx}"
        stress_key_str = str(stress_key)
        row_status = str(row.get("status") or l3_status)
        if row_status == "UNCHECKED":
            seen_unchecked.add((designator, stress_key_str))
        rows.append(
            _make_trace_row(
                req_id=f"L3.{designator}.{stress_key_str}",
                layer="L3",
                requirement=_format_l3_row_req(designator, stress_key_str, row),
                status=row_status,
                evidence_ref=f"/layers/L3/rows/{idx}",
                source=_extract_source(row),
            )
        )

    for idx, item in enumerate(raw_unchecked):
        if not isinstance(item, dict):
            continue
        designator = str(item.get("designator") or f"unchecked{idx}")
        stress_key = item.get("item") or item.get("stress") or f"item{idx}"
        stress_key_str = str(stress_key)
        if (designator, stress_key_str) in seen_unchecked:
            continue
        reason = str(item.get("reason") or f"{designator} {stress_key_str} 未检")
        rows.append(
            _make_trace_row(
                req_id=f"L3.{designator}.{stress_key_str}",
                layer="L3",
                requirement=reason,
                status="UNCHECKED",
                evidence_ref=f"/layers/L3/unchecked/{idx}",
                source=_extract_source(item),
            )
        )

    if not rows:
        return [
            _make_trace_row(
                req_id="L3",
                layer="L3",
                requirement=_fallback_requirement("L3", l3_data, "元件降额核算"),
                status=l3_status,
                evidence_ref="/layers/L3",
            )
        ]
    return rows


def _format_l4_pair_req(pair_label: str, pair: dict[str, Any]) -> str:
    min_clr = (
        pair.get("min_clearance_mm")
        if pair.get("min_clearance_mm") is not None
        else pair.get("clearance_min_mm")
        if pair.get("clearance_min_mm") is not None
        else pair.get("required_clearance_mm")
    )
    min_crp = (
        pair.get("min_creepage_mm")
        if pair.get("min_creepage_mm") is not None
        else pair.get("creepage_min_mm")
        if pair.get("creepage_min_mm") is not None
        else pair.get("required_creepage_mm")
    )
    parts: list[str] = []
    if min_clr is not None:
        parts.append(f"电气间隙 ≥ {_fmt_num(min_clr)}mm")
    if min_crp is not None:
        parts.append(f"爬电距离 ≥ {_fmt_num(min_crp)}mm")
    if parts:
        return f"{pair_label}：{'，'.join(parts)}"
    return f"{pair_label} 爬电/电气间隙隔离量测"


def _build_l4_rows(layers: dict[str, Any]) -> list[dict[str, Any]]:
    l4_data = layers.get("L4")
    if not isinstance(l4_data, dict):
        return [
            _make_trace_row(
                req_id="L4",
                layer="L4",
                requirement=_fallback_requirement("L4", None, "爬电/电气间隙量测"),
                status="NOT_RUN",
                evidence_ref="/layers/L4",
            )
        ]
    l4_status = str(l4_data.get("status") or "NOT_RUN")
    if l4_status in ("NOT_RUN", "ERROR"):
        return [
            _make_trace_row(
                req_id="L4",
                layer="L4",
                requirement=_fallback_requirement("L4", l4_data, "爬电/电气间隙量测"),
                status=l4_status,
                evidence_ref="/layers/L4",
            )
        ]

    pairs = l4_data.get("pairs")
    if not isinstance(pairs, list) or not pairs:
        return [
            _make_trace_row(
                req_id="L4.pairs",
                layer="L4",
                requirement="spec 未定义隔离对",
                status=l4_status,
                evidence_ref="/layers/L4/pairs",
            )
        ]

    rows: list[dict[str, Any]] = []
    for idx, pair in enumerate(pairs):
        if not isinstance(pair, dict):
            continue
        pair_id = pair.get("id") or pair.get("name")
        if not pair_id:
            ga = pair.get("group_a") or pair.get("a") or pair.get("net_a")
            gb = pair.get("group_b") or pair.get("b") or pair.get("net_b")
            if ga and gb:
                pair_id = f"{ga}-{gb}"
            elif isinstance(pair.get("groups"), (list, tuple)) and len(pair["groups"]) >= 2:
                pair_id = f"{pair['groups'][0]}-{pair['groups'][1]}"
            else:
                pair_id = f"pair{idx}"
        pair_label = str(pair_id)
        if pair.get("status"):
            status = str(pair["status"])
        elif pair.get("pass") is True:
            status = "PASS"
        elif pair.get("pass") is False:
            status = "FAIL"
        else:
            status = l4_status
        rows.append(
            _make_trace_row(
                req_id=f"L4.{pair_label}",
                layer="L4",
                requirement=_format_l4_pair_req(pair_label, pair),
                status=status,
                evidence_ref=f"/layers/L4/pairs/{idx}",
                source=_extract_source(pair),
            )
        )

    if not rows:
        return [
            _make_trace_row(
                req_id="L4.pairs",
                layer="L4",
                requirement="spec 未定义隔离对",
                status=l4_status,
                evidence_ref="/layers/L4/pairs",
            )
        ]
    return rows


def _build_l5_rows(layers: dict[str, Any]) -> list[dict[str, Any]]:
    l5_data = layers.get("L5")
    if not isinstance(l5_data, dict):
        return [
            _make_trace_row(
                req_id="L5",
                layer="L5",
                requirement=_fallback_requirement("L5", None, "直流 I²R 估算"),
                status="NOT_RUN",
                evidence_ref="/layers/L5",
            )
        ]
    l5_status = str(l5_data.get("status") or "NOT_RUN")
    raw_rows = l5_data.get("rows") if isinstance(l5_data.get("rows"), list) else []
    if l5_status in ("NOT_RUN", "ERROR") or not raw_rows:
        return [
            _make_trace_row(
                req_id="L5",
                layer="L5",
                requirement=_fallback_requirement("L5", l5_data, "直流 I²R 估算"),
                status=l5_status,
                evidence_ref="/layers/L5",
            )
        ]

    thresholds = l5_data.get("thresholds") if isinstance(l5_data.get("thresholds"), dict) else {}
    max_drop = thresholds.get("max_drop_pct")
    max_j = thresholds.get("max_current_density_a_per_mm2")

    rows: list[dict[str, Any]] = []
    for idx, row in enumerate(raw_rows):
        if not isinstance(row, dict):
            continue
        net = str(row.get("net") or f"net{idx}")
        layer_num = row.get("layer")
        if is_layer_id(layer_num):
            layer_label = format_layer(layer_num)
            req_id = f"L5.{net}.L{layer_num}"
        else:
            layer_label = "非法层号"
            req_id = f"L5.{net}.row{idx}"
        parts: list[str] = []
        if max_drop is not None:
            parts.append(f"压降 ≤ {_fmt_num(max_drop)}%")
        if max_j is not None:
            parts.append(f"电流密度 ≤ {_fmt_num(max_j)} A/mm²")
        req_text = (
            f"{net}（{layer_label}）{'，'.join(parts)}"
            if parts
            else f"{net}（{layer_label}）直流 I²R 估算"
        )
        rows.append(
            _make_trace_row(
                req_id=req_id,
                layer="L5",
                requirement=req_text,
                status=str(row.get("status") or l5_status),
                evidence_ref=f"/layers/L5/rows/{idx}",
                source=_extract_source(row),
            )
        )

    if not rows:
        return [
            _make_trace_row(
                req_id="L5",
                layer="L5",
                requirement=_fallback_requirement("L5", l5_data, "直流 I²R 估算"),
                status=l5_status,
                evidence_ref="/layers/L5",
            )
        ]
    return rows


def _build_l6_rows(layers: dict[str, Any]) -> list[dict[str, Any]]:
    l6_data = layers.get("L6")
    if not isinstance(l6_data, dict):
        return [
            _make_trace_row(
                req_id="L6",
                layer="L6",
                requirement=_fallback_requirement("L6", None, "变异自证检查"),
                status="NOT_RUN",
                evidence_ref="/layers/L6",
            )
        ]
    l6_status = str(l6_data.get("status") or "NOT_RUN")
    mutants = l6_data.get("mutants") if isinstance(l6_data.get("mutants"), list) else []
    min_kill_rate = l6_data.get("min_kill_rate")
    if l6_status in ("NOT_RUN", "ERROR") or (not mutants and min_kill_rate is None):
        return [
            _make_trace_row(
                req_id="L6",
                layer="L6",
                requirement=_fallback_requirement("L6", l6_data, "变异自证检查"),
                status=l6_status,
                evidence_ref="/layers/L6",
            )
        ]

    rows: list[dict[str, Any]] = []
    for idx, mutant in enumerate(mutants):
        if not isinstance(mutant, dict):
            continue
        mid = str(mutant.get("id") or f"mutant{idx}")
        summary = str(mutant.get("summary") or f"变异项 {mid}")
        rows.append(
            _make_trace_row(
                req_id=f"L6.{mid}",
                layer="L6",
                requirement=summary,
                status=str(mutant.get("status") or l6_status),
                evidence_ref=f"/layers/L6/mutants/{idx}",
                source=_extract_source(mutant),
            )
        )

    min_kr_text = str(min_kill_rate) if min_kill_rate is not None else "未指定"
    rows.append(
        _make_trace_row(
            req_id="L6.kill_rate",
            layer="L6",
            requirement=f"击杀率 ≥ {min_kr_text}",
            status=l6_status,
            evidence_ref="/layers/L6/kill_rate",
        )
    )
    return rows


def _build_l7_rows(layers: dict[str, Any]) -> list[dict[str, Any]]:
    l7_data = layers.get("L7")
    status = (
        str(l7_data.get("status") or "NOT_RUN")
        if isinstance(l7_data, dict)
        else "NOT_RUN"
    )
    return [
        _make_trace_row(
            req_id="L7",
            layer="L7",
            requirement="多模型独立评审台账",
            status=status,
            evidence_ref="/layers/L7",
            residual_risk="默认非必需",
        )
    ]


def _build_l8_rows(layers: dict[str, Any]) -> list[dict[str, Any]]:
    l8_data = layers.get("L8")
    status = (
        str(l8_data.get("status") or "PASS")
        if isinstance(l8_data, dict)
        else "PASS"
    )
    return [
        _make_trace_row(
            req_id="L8.manifest",
            layer="L8",
            requirement="证据包文件均列入 SHA-256 清单，可用 verify-pack 复核",
            status=status,
            evidence_ref="/layers/L8",
        )
    ]


def build_traceability(pack: dict[str, Any]) -> list[dict[str, Any]]:
    """根据证据包 pack 字典中的各层结果自动生成追溯矩阵。"""
    layers = pack.get("layers") if isinstance(pack, dict) else None
    layers_dict = layers if isinstance(layers, dict) else {}
    rows: list[dict[str, Any]] = []
    rows.extend(_build_l1_rows(layers_dict))
    rows.extend(_build_l2_rows(layers_dict))
    rows.extend(_build_l3_rows(layers_dict))
    rows.extend(_build_l4_rows(layers_dict))
    rows.extend(_build_l5_rows(layers_dict))
    rows.extend(_build_l6_rows(layers_dict))
    rows.extend(_build_l7_rows(layers_dict))
    rows.extend(_build_l8_rows(layers_dict))
    return rows


def _as_list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list) else []


def _format_rate(value: Any) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{value}（{float(value) * 100:.1f}%）"
    return "无"


def _format_unchanged(value: Any) -> str:
    if value is True:
        return "是（原工程未改动）"
    if value is False:
        return "否（检测到变动）"
    return "未知"


def _format_tool_version(pack: dict[str, Any]) -> str:
    tool = pack.get("tool")
    if isinstance(tool, dict):
        name = str(tool.get("name") or "boardproof")
        version = tool.get("version")
        return f"{name} {version}" if version else f"{name}（未获取版本号）"
    return "boardproof（未获取版本号）"


def _format_lceda_version(pack: dict[str, Any]) -> str:
    tools = pack.get("tools")
    if isinstance(tools, dict) and tools.get("lceda_pro_version"):
        return str(tools["lceda_pro_version"])
    return "未采集"


def _display_layer_status(code: Any, status: Any, required: bool | None = None) -> str:
    """将层状态转换为证书展示文案；非必需且未运行显示中文说明，其余原样返回。"""
    text = str(status or "NOT_RUN")
    is_required = (str(code or "").strip() != "L7") if required is None else bool(required)
    if (not is_required) and text == "NOT_RUN":
        return "非必需，未运行"
    return text


def _layer_summary_rows(pack: dict[str, Any]) -> list[dict[str, str]]:
    layers = pack.get("layers") if isinstance(pack.get("layers"), dict) else {}
    result: list[dict[str, str]] = []
    for code in LAYER_ORDER:
        info = layers.get(code)
        if isinstance(info, dict):
            name = str(info.get("name") or DEFAULT_LAYER_NAMES[code])
            req_val = info.get("required")
            if req_val is None:
                req_val = code != "L7"
            required_text = "是" if req_val else "否"
            raw_status = str(info.get("status") or "NOT_RUN")
            status = _display_layer_status(code, raw_status, bool(req_val))
            note = str(info.get("note") or "—")
        else:
            name = DEFAULT_LAYER_NAMES[code]
            req_val = code != "L7"
            required_text = "是" if req_val else "否"
            status = _display_layer_status(code, "NOT_RUN", req_val)
            note = "层数据缺失"
        result.append(
            {
                "code": code,
                "name": name,
                "required": required_text,
                "status": status,
                "note": note,
            }
        )
    return result


def _display_matrix_status(pack: dict[str, Any], item: dict[str, Any]) -> str:
    """根据证据包各层 required 配置，返回追溯矩阵行的展示状态。"""
    layer = str(item.get("layer") or "")
    layers = pack.get("layers") if isinstance(pack.get("layers"), dict) else {}
    info = layers.get(layer) if isinstance(layers.get(layer), dict) else {}
    required = info.get("required")
    return _display_layer_status(layer, item.get("status"), required)


def _md_cell(value: Any) -> str:
    if value is None or value == "":
        return "—"
    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    return text.replace("|", "\\|").replace("\n", " ")


def _warn_limit_display(item: dict[str, Any]) -> str:
    limit_str = warn_items.format_limit(item)
    limit_label = str(item.get("limit_label") or "")
    if limit_label and limit_label != "门限":
        return f"{limit_str}（{limit_label}）"
    return limit_str


def _warn_items_md_lines(pack: dict[str, Any]) -> list[str]:
    """渲染超限预警项（WARN）的 Markdown 表格；无此类项时返回空列表。"""
    items = warn_items.collect(pack)
    if not items:
        return []
    lines: list[str] = [
        "## 超限预警项（WARN）：实际值 / 门限 / 倍数",
        "",
        "| 层 | 对象 | 指标 | 实际值 | 门限 | 倍数 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for item in items:
        ratio_text = warn_items.format_ratio(item)
        lines.append(
            f"| {_md_cell(item.get('layer'))} "
            f"| {_md_cell(item.get('target'))} "
            f"| {_md_cell(item.get('metric'))} "
            f"| {_md_cell(warn_items.format_actual(item))} "
            f"| {_md_cell(_warn_limit_display(item))} "
            f"| **{_md_cell(ratio_text)}** |"
        )
    lines.append("")
    return lines


def _warn_items_html(pack: dict[str, Any]) -> str:
    """渲染超限预警项（WARN）的 HTML section；无此类项时返回空字符串。"""
    items = warn_items.collect(pack)
    if not items:
        return ""
    rows_html = "".join(
        "<tr>"
        f"<td><code>{_esc(item.get('layer'))}</code></td>"
        f"<td>{_esc(item.get('target'))}</td>"
        f"<td>{_esc(item.get('metric'))}</td>"
        f"<td>{_esc(warn_items.format_actual(item))}</td>"
        f"<td>{_esc(_warn_limit_display(item))}</td>"
        f'<td class="warn-ratio">{_esc(warn_items.format_ratio(item))}</td>'
        "</tr>"
        for item in items
    )
    return (
        '<section class="warn-section">\n'
        "<h2>超限预警项（WARN）：实际值 / 门限 / 倍数</h2>\n"
        '<div class="table-wrap">\n'
        "<table>\n"
        "<thead><tr><th>层</th><th>对象</th><th>指标</th><th>实际值</th><th>门限</th><th>倍数</th></tr></thead>\n"
        f"<tbody>{rows_html}</tbody>\n"
        "</table>\n"
        "</div>\n"
        "</section>\n"
    )


def _fix_plan_md_lines(pack: dict[str, Any]) -> list[str]:
    """渲染证据包中 fix_plan 段的 Markdown 行。"""
    fp = pack.get("fix_plan")
    if not isinstance(fp, dict) or fp.get("enabled") is not True:
        return [
            "## 修复计划（--fix-plan）",
            "",
            "- 未启用 --fix-plan",
            "",
        ]

    note = (
        fp.get("note")
        if isinstance(fp.get("note"), str) and fp.get("note")
        else "只出修复计划，不自动修改工程，由人执行修复"
    )
    profile = (
        fp.get("profile")
        if isinstance(fp.get("profile"), str) and fp.get("profile")
        else "desktop"
    )
    raw_whitelist = fp.get("whitelist")
    whitelist = (
        [x for x in raw_whitelist if isinstance(x, str)]
        if isinstance(raw_whitelist, list)
        else []
    )
    wl_text = ", ".join(whitelist) if whitelist else "空"
    source = (
        fp.get("whitelist_source")
        if isinstance(fp.get("whitelist_source"), str) and fp.get("whitelist_source")
        else "无"
    )
    raw_planned = fp.get("planned")
    planned = (
        [x for x in raw_planned if isinstance(x, dict)]
        if isinstance(raw_planned, list)
        else []
    )
    raw_eco = fp.get("human_eco")
    human_eco = (
        [x for x in raw_eco if isinstance(x, dict)]
        if isinstance(raw_eco, list)
        else []
    )
    raw_errors = fp.get("errors")
    errors = (
        [str(x) for x in raw_errors]
        if isinstance(raw_errors, list)
        else []
    )

    lines: list[str] = [
        "## 修复计划（--fix-plan）",
        "",
        f"- **说明**：{note}",
        f"- **白名单（profile {profile}）**：{wl_text}（来源：{source}）",
        "",
        f"### 白名单内修复计划（共 {len(planned)} 项）",
        "",
    ]
    if planned:
        for item in planned:
            item_id = item.get("id", "")
            layer = item.get("layer", "")
            action = item.get("action", "")
            lines.append(f"- `{item_id}` [{layer}] {action}")
    else:
        lines.append("- 无")
    lines.append("")

    lines.append(f"### 越界项（共 {len(human_eco)} 项，已写入人工 ECO）")
    lines.append("")
    if human_eco:
        for item in human_eco:
            item_id = item.get("id", "")
            layer = item.get("layer", "")
            action = item.get("action", "")
            lines.append(f"- `{item_id}` [{layer}] {action}")
    else:
        lines.append("- 无")
    lines.append("")

    if errors:
        lines.append(f"### 修复计划错误（共 {len(errors)} 项）")
        lines.append("")
        for err in errors:
            lines.append(f"- {err}")
        lines.append("")

    return lines


def _fix_plan_html(pack: dict[str, Any]) -> str:
    """渲染证据包中 fix_plan 段的 HTML section（所有文本均经 _esc 转义）。"""
    fp = pack.get("fix_plan")
    if not isinstance(fp, dict) or fp.get("enabled") is not True:
        return (
            "<section>\n"
            "<h2>修复计划（--fix-plan）</h2>\n"
            "<ul>\n"
            f"<li>{_esc('未启用 --fix-plan')}</li>\n"
            "</ul>\n"
            "</section>"
        )

    note = (
        fp.get("note")
        if isinstance(fp.get("note"), str) and fp.get("note")
        else "只出修复计划，不自动修改工程，由人执行修复"
    )
    profile = (
        fp.get("profile")
        if isinstance(fp.get("profile"), str) and fp.get("profile")
        else "desktop"
    )
    raw_whitelist = fp.get("whitelist")
    whitelist = (
        [x for x in raw_whitelist if isinstance(x, str)]
        if isinstance(raw_whitelist, list)
        else []
    )
    wl_text = ", ".join(whitelist) if whitelist else "空"
    source = (
        fp.get("whitelist_source")
        if isinstance(fp.get("whitelist_source"), str) and fp.get("whitelist_source")
        else "无"
    )
    raw_planned = fp.get("planned")
    planned = (
        [x for x in raw_planned if isinstance(x, dict)]
        if isinstance(raw_planned, list)
        else []
    )
    raw_eco = fp.get("human_eco")
    human_eco = (
        [x for x in raw_eco if isinstance(x, dict)]
        if isinstance(raw_eco, list)
        else []
    )
    raw_errors = fp.get("errors")
    errors = (
        [str(x) for x in raw_errors]
        if isinstance(raw_errors, list)
        else []
    )

    parts: list[str] = [
        "<section>\n",
        "<h2>修复计划（--fix-plan）</h2>\n",
        "<ul>\n",
        f"<li><strong>说明</strong>：{_esc(note)}</li>\n",
        (
            f"<li><strong>白名单（profile {_esc(profile)}）</strong>："
            f"{_esc(wl_text)}（来源：{_esc(source)}）</li>\n"
        ),
        "</ul>\n",
        f"<h3>白名单内修复计划（共 {len(planned)} 项）</h3>\n",
        "<ul>\n",
    ]
    if planned:
        for item in planned:
            item_id = _esc(str(item.get("id", "")))
            layer = _esc(str(item.get("layer", "")))
            action = _esc(str(item.get("action", "")))
            parts.append(f"<li><code>{item_id}</code> [{layer}] {action}</li>\n")
    else:
        parts.append("<li>无</li>\n")
    parts.append("</ul>\n")

    parts.append(f"<h3>越界项（共 {len(human_eco)} 项，已写入人工 ECO）</h3>\n")
    parts.append("<ul>\n")
    if human_eco:
        for item in human_eco:
            item_id = _esc(str(item.get("id", "")))
            layer = _esc(str(item.get("layer", "")))
            action = _esc(str(item.get("action", "")))
            parts.append(f"<li><code>{item_id}</code> [{layer}] {action}</li>\n")
    else:
        parts.append("<li>无</li>\n")
    parts.append("</ul>\n")

    if errors:
        parts.append(f"<h3>修复计划错误（共 {len(errors)} 项）</h3>\n")
        parts.append("<ul>\n")
        for err in errors:
            parts.append(f"<li>{_esc(err)}</li>\n")
        parts.append("</ul>\n")

    parts.append("</section>")
    return "".join(parts)


def render_markdown(pack: dict[str, Any]) -> str:
    """仅根据 pack 字典渲染 Markdown 格式的 BoardProof 追溯证书。"""
    pack_dict = pack if isinstance(pack, dict) else {}
    project = pack_dict.get("project") if isinstance(pack_dict.get("project"), dict) else {}
    layers = pack_dict.get("layers") if isinstance(pack_dict.get("layers"), dict) else {}
    l6_data = layers.get("L6") if isinstance(layers.get("L6"), dict) else {}
    disclaimers = _as_list(pack_dict.get("disclaimers"))
    blocking_reasons = _as_list(pack_dict.get("blocking_reasons"))
    human_eco = _as_list(pack_dict.get("human_eco"))
    conditionals = _as_list(pack_dict.get("conditionals"))
    not_run = _as_list(pack_dict.get("not_run"))
    matrix = _as_list(pack_dict.get("traceability_matrix"))

    verdict = str(pack_dict.get("verdict") or "UNKNOWN")
    generated_at = str(pack_dict.get("generated_at") or "未知")
    note = str(pack_dict.get("note") or "")

    lines: list[str] = ["# BoardProof 追溯证书", ""]

    if disclaimers:
        for item in disclaimers:
            lines.append(f"> **免责声明**：{item}")
        lines.append("")

    lines.extend(
        [
            "## 基本信息与总结论",
            "",
            f"- **总结论**：`{verdict}`",
            f"- **生成时间**：{generated_at}",
            f"- **工程路径**：`{project.get('path') or '未知'}`",
            f"- **工程类型**：`{project.get('kind') or '未知'}`",
            f"- **校验前 SHA-256**：`{project.get('sha256_before') or '无'}`",
            f"- **校验后 SHA-256**：`{project.get('sha256_after') or '无'}`",
            f"- **原工程是否未改动**：{_format_unchanged(project.get('unchanged'))}",
            f"- **工具版本**：{_format_tool_version(pack_dict)}",
            f"- **lceda-pro 版本**：{_format_lceda_version(pack_dict)}",
            f"- **证据包格式版本**：{pack_dict.get('schema_version') or '未知'}",
        ]
    )
    if note:
        lines.append(f"- **说明**：{note}")
    lines.append("")

    lines.append("## 结论明细")
    lines.append("")
    for heading, items in (
        ("阻断原因", blocking_reasons),
        ("人工 ECO", human_eco),
        ("灰区项", conditionals),
        ("未执行（必需）", not_run),
    ):
        lines.append(f"### {heading}（共 {len(items)} 项）")
        lines.append("")
        if items:
            for entry in items:
                lines.append(f"- {entry}")
        else:
            lines.append("- 无")
        lines.append("")

    lines.extend(_warn_items_md_lines(pack_dict))

    lines.extend(_fix_plan_md_lines(pack_dict))

    lines.extend(
        [
            "## 各层状态（L1–L8）",
            "",
            "| 层级 | 名称 | 必需 | 状态 | 说明 |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    for row in _layer_summary_rows(pack_dict):
        lines.append(
            f"| {_md_cell(row['code'])} | {_md_cell(row['name'])} "
            f"| {_md_cell(row['required'])} | {_md_cell(row['status'])} "
            f"| {_md_cell(row['note'])} |"
        )
    lines.append("")

    lines.extend(
        [
            "## L6 变异自证击杀率",
            "",
            f"- **层状态**：`{l6_data.get('status') or 'NOT_RUN'}`",
            f"- **实际击杀率**：{_format_rate(l6_data.get('kill_rate'))}",
            f"- **最低门限**：{_format_rate(l6_data.get('min_kill_rate'))}",
        ]
    )
    l6_counts = l6_data.get("counts")
    if isinstance(l6_counts, dict):
        lines.append(
            f"- **变异项统计**：总计 {l6_counts.get('total', 0)}，"
            f"有效 {l6_counts.get('valid', 0)}，"
            f"已击杀 {l6_counts.get('killed', 0)}，"
            f"不适用 {l6_counts.get('not_applicable', 0)}，"
            f"无效 {l6_counts.get('invalid', 0)}"
        )
    lines.append("")

    lines.extend(
        [
            "## 追溯矩阵",
            "",
            "| 需求编号 | 层级 | 验证方法 | 要求 | 来源 | 状态 | 证据索引 | 残余风险 |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    if matrix:
        for item in matrix:
            if not isinstance(item, dict):
                continue
            lines.append(
                f"| {_md_cell(item.get('req_id'))} "
                f"| {_md_cell(item.get('layer'))} "
                f"| {_md_cell(item.get('verification_method'))} "
                f"| {_md_cell(item.get('requirement'))} "
                f"| {_md_cell(item.get('source'))} "
                f"| {_md_cell(_display_matrix_status(pack_dict, item))} "
                f"| {_md_cell(item.get('evidence_ref'))} "
                f"| {_md_cell(item.get('residual_risk'))} |"
            )
    else:
        lines.append("| — | — | — | 无追溯矩阵记录 | — | — | — | — |")
    lines.append("")

    lines.extend(["## 免责声明", ""])
    if disclaimers:
        for item in disclaimers:
            lines.append(f"- {item}")
    else:
        lines.append("- 无")
    lines.append("")

    return "\n".join(lines)


def _esc(value: Any) -> str:
    """对任意字段值做 HTML 转义，空值转为占位符。"""
    if value is None or value == "":
        return "—"
    return html.escape(str(value), quote=True)


def _badge_html(status: Any) -> str:
    text = str(status or "NOT_RUN")
    cls = _STATUS_BADGE_CLASS.get(text, "muted")
    return f'<span class="badge badge-{cls}">{html.escape(text, quote=True)}</span>'


def _disclaimer_box_html(disclaimers: list[Any], title: str) -> str:
    if not disclaimers:
        body = "<p>无免责声明记录。</p>"
    else:
        items = "".join(
            f"<li>{html.escape(str(item), quote=True)}</li>" for item in disclaimers
        )
        body = f"<ul>{items}</ul>"
    return (
        '<aside class="disclaimer-box" role="note">'
        f'<div class="disclaimer-title">{html.escape(title, quote=True)}</div>'
        f"{body}</aside>"
    )


def _finding_block_html(title: str, items: list[Any]) -> str:
    count = len(items)
    if items:
        li_html = "".join(
            f"<li>{html.escape(str(item), quote=True)}</li>" for item in items
        )
        list_html = f"<ul>{li_html}</ul>"
    else:
        list_html = '<p class="empty-note">无</p>'
    return (
        '<div class="finding-card">'
        f"<h3>{html.escape(title, quote=True)}（共 {count} 项）</h3>"
        f"{list_html}</div>"
    )


def render_html(pack: dict[str, Any]) -> str:
    """仅根据 pack 字典渲染单文件自包含 HTML 格式的 BoardProof 追溯证书（无 JS、无外链）。"""
    pack_dict = pack if isinstance(pack, dict) else {}
    project = pack_dict.get("project") if isinstance(pack_dict.get("project"), dict) else {}
    layers = pack_dict.get("layers") if isinstance(pack_dict.get("layers"), dict) else {}
    l6_data = layers.get("L6") if isinstance(layers.get("L6"), dict) else {}
    disclaimers = _as_list(pack_dict.get("disclaimers"))
    blocking_reasons = _as_list(pack_dict.get("blocking_reasons"))
    human_eco = _as_list(pack_dict.get("human_eco"))
    conditionals = _as_list(pack_dict.get("conditionals"))
    not_run = _as_list(pack_dict.get("not_run"))
    matrix = _as_list(pack_dict.get("traceability_matrix"))

    verdict = str(pack_dict.get("verdict") or "UNKNOWN")
    generated_at = pack_dict.get("generated_at") or "未知"
    note = pack_dict.get("note") or ""

    layer_rows_html = "".join(
        "<tr>"
        f"<td><code>{_esc(r['code'])}</code></td>"
        f"<td>{_esc(r['name'])}</td>"
        f"<td>{_esc(r['required'])}</td>"
        f"<td>{_badge_html(r['status'])}</td>"
        f"<td>{_esc(r['note'])}</td>"
        "</tr>"
        for r in _layer_summary_rows(pack_dict)
    )

    if matrix:
        matrix_rows_html = "".join(
            "<tr>"
            f"<td><code>{_esc(item.get('req_id'))}</code></td>"
            f"<td><code>{_esc(item.get('layer'))}</code></td>"
            f"<td>{_esc(item.get('verification_method'))}</td>"
            f"<td>{_esc(item.get('requirement'))}</td>"
            f"<td>{_esc(item.get('source'))}</td>"
            f"<td>{_badge_html(_display_matrix_status(pack_dict, item))}</td>"
            f"<td><code>{_esc(item.get('evidence_ref'))}</code></td>"
            f"<td>{_esc(item.get('residual_risk'))}</td>"
            "</tr>"
            for item in matrix
            if isinstance(item, dict)
        )
    else:
        matrix_rows_html = '<tr><td colspan="8" class="empty-note">无追溯矩阵记录</td></tr>'

    l6_counts = l6_data.get("counts")
    if isinstance(l6_counts, dict):
        counts_html = (
            "<tr><th>变异项统计</th><td>"
            f"总计 {_esc(l6_counts.get('total', 0))}，"
            f"有效 {_esc(l6_counts.get('valid', 0))}，"
            f"已击杀 {_esc(l6_counts.get('killed', 0))}，"
            f"不适用 {_esc(l6_counts.get('not_applicable', 0))}，"
            f"无效 {_esc(l6_counts.get('invalid', 0))}"
            "</td></tr>"
        )
    else:
        counts_html = ""

    note_row_html = (
        f"<tr><th>证据包说明</th><td>{_esc(note)}</td></tr>" if note else ""
    )

    header_disclaimer = _disclaimer_box_html(disclaimers, "免责声明（请先阅读）")
    footer_disclaimer = _disclaimer_box_html(disclaimers, "免责声明")

    css = """
:root {
  --bg: #f6f8fa;
  --card: #ffffff;
  --border: #d0d7de;
  --text: #1f2328;
  --muted: #59636e;
  --warn-bg: #fff8c5;
  --warn-border: #d4a72c;
  --ok-bg: #dafbe1;
  --ok-text: #116329;
  --bad-bg: #ffebe9;
  --bad-text: #a40e26;
  --info-bg: #ddf4ff;
  --info-text: #0969da;
  --muted-bg: #eaeef2;
  --muted-text: #4b5563;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  padding: 24px;
  background: var(--bg);
  color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC",
    "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
  line-height: 1.55;
  font-size: 14px;
}
.container {
  max-width: 1200px;
  margin: 0 auto;
}
header, section, footer {
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 20px 24px;
  margin-bottom: 18px;
}
h1 {
  margin: 0 0 12px 0;
  font-size: 24px;
}
h2 {
  margin: 0 0 12px 0;
  font-size: 18px;
  border-bottom: 1px solid var(--border);
  padding-bottom: 6px;
}
h3 {
  margin: 0 0 8px 0;
  font-size: 15px;
}
.header-top {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  margin-bottom: 14px;
}
.verdict-box {
  font-size: 15px;
  font-weight: 600;
}
.disclaimer-box {
  background: var(--warn-bg);
  border: 2px solid var(--warn-border);
  border-radius: 6px;
  padding: 12px 16px;
}
.disclaimer-title {
  font-weight: 700;
  margin-bottom: 6px;
}
.disclaimer-box ul {
  margin: 0;
  padding-left: 20px;
}
.disclaimer-box li {
  margin: 4px 0;
}
table {
  width: 100%;
  border-collapse: collapse;
  margin-top: 8px;
  font-size: 13px;
}
th, td {
  border: 1px solid var(--border);
  padding: 8px 10px;
  text-align: left;
  vertical-align: top;
  word-break: break-word;
}
th {
  background: #f0f3f6;
  font-weight: 600;
}
.meta-table th {
  width: 180px;
  white-space: nowrap;
}
code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 12px;
  background: #f3f4f6;
  padding: 1px 4px;
  border-radius: 3px;
}
.badge {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 999px;
  font-weight: 600;
  font-size: 12px;
  white-space: nowrap;
}
.badge-ok { background: var(--ok-bg); color: var(--ok-text); }
.badge-warn { background: var(--warn-bg); color: #7d4e00; }
.badge-bad { background: var(--bad-bg); color: var(--bad-text); }
.badge-info { background: var(--info-bg); color: var(--info-text); }
.badge-muted { background: var(--muted-bg); color: var(--muted-text); }
.findings-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 12px;
}
.finding-card {
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 12px 14px;
  background: #fafbfc;
}
.finding-card ul {
  margin: 0;
  padding-left: 18px;
}
.finding-card li {
  margin: 4px 0;
  word-break: break-word;
}
.empty-note {
  color: var(--muted);
  margin: 0;
}
.warn-section {
  border: 2px solid var(--warn-border);
}
.warn-ratio {
  font-weight: 700;
  color: var(--bad-text);
  background: var(--warn-bg);
  white-space: nowrap;
}
.table-wrap {
  overflow-x: auto;
}
@media print {
  body { background: #ffffff; padding: 0; }
  header, section, footer { break-inside: avoid; }
}
""".strip()

    return (
        "<!DOCTYPE html>\n"
        '<html lang="zh-CN">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        "<title>BoardProof 追溯证书</title>\n"
        f"<style>\n{css}\n</style>\n"
        "</head>\n"
        "<body>\n"
        '<div class="container">\n'
        "<header>\n"
        '<div class="header-top">\n'
        "<h1>BoardProof 追溯证书</h1>\n"
        f'<div class="verdict-box">总结论：{_badge_html(verdict)}</div>\n'
        "</div>\n"
        f"{header_disclaimer}\n"
        "</header>\n"
        "<section>\n"
        "<h2>基本信息与工程指纹</h2>\n"
        '<table class="meta-table">\n'
        f"<tr><th>总结论</th><td>{_badge_html(verdict)}</td></tr>\n"
        f"<tr><th>生成时间</th><td>{_esc(generated_at)}</td></tr>\n"
        f"<tr><th>工程路径</th><td><code>{_esc(project.get('path'))}</code></td></tr>\n"
        f"<tr><th>工程类型</th><td><code>{_esc(project.get('kind'))}</code></td></tr>\n"
        f"<tr><th>校验前 SHA-256</th><td><code>{_esc(project.get('sha256_before'))}</code></td></tr>\n"
        f"<tr><th>校验后 SHA-256</th><td><code>{_esc(project.get('sha256_after'))}</code></td></tr>\n"
        f"<tr><th>原工程是否未改动</th><td>{_esc(_format_unchanged(project.get('unchanged')))}</td></tr>\n"
        f"<tr><th>工具版本</th><td>{_esc(_format_tool_version(pack_dict))}</td></tr>\n"
        f"<tr><th>lceda-pro 版本</th><td>{_esc(_format_lceda_version(pack_dict))}</td></tr>\n"
        f"<tr><th>证据包格式版本</th><td>{_esc(pack_dict.get('schema_version'))}</td></tr>\n"
        f"{note_row_html}\n"
        "</table>\n"
        "</section>\n"
        "<section>\n"
        "<h2>结论明细</h2>\n"
        '<div class="findings-grid">\n'
        f"{_finding_block_html('阻断原因', blocking_reasons)}\n"
        f"{_finding_block_html('人工 ECO', human_eco)}\n"
        f"{_finding_block_html('灰区项', conditionals)}\n"
        f"{_finding_block_html('未执行（必需）', not_run)}\n"
        "</div>\n"
        "</section>\n"
        f"{_warn_items_html(pack_dict)}"
        f"{_fix_plan_html(pack_dict)}\n"
        "<section>\n"
        "<h2>各层状态（L1–L8）</h2>\n"
        '<div class="table-wrap">\n'
        "<table>\n"
        "<thead><tr><th>层级</th><th>名称</th><th>必需</th><th>状态</th><th>说明</th></tr></thead>\n"
        f"<tbody>{layer_rows_html}</tbody>\n"
        "</table>\n"
        "</div>\n"
        "</section>\n"
        "<section>\n"
        "<h2>L6 变异自证击杀率</h2>\n"
        '<table class="meta-table">\n'
        f"<tr><th>层状态</th><td>{_badge_html(l6_data.get('status') or 'NOT_RUN')}</td></tr>\n"
        f"<tr><th>实际击杀率</th><td>{_esc(_format_rate(l6_data.get('kill_rate')))}</td></tr>\n"
        f"<tr><th>最低门限</th><td>{_esc(_format_rate(l6_data.get('min_kill_rate')))}</td></tr>\n"
        f"{counts_html}\n"
        "</table>\n"
        "</section>\n"
        "<section>\n"
        "<h2>追溯矩阵</h2>\n"
        '<div class="table-wrap">\n'
        "<table>\n"
        "<thead><tr>"
        "<th>需求编号</th><th>层级</th><th>验证方法</th><th>要求</th>"
        "<th>来源</th><th>状态</th><th>证据索引</th><th>残余风险</th>"
        "</tr></thead>\n"
        f"<tbody>{matrix_rows_html}</tbody>\n"
        "</table>\n"
        "</div>\n"
        "</section>\n"
        "<footer>\n"
        f"{footer_disclaimer}\n"
        "</footer>\n"
        "</div>\n"
        "</body>\n"
        "</html>\n"
    )


def _normalize_artifacts(artifacts: dict[str, bytes]) -> dict[str, bytes]:
    """校验并规范化 artifacts 相对路径（统一落在 artifacts/ 子目录下）。"""
    if not isinstance(artifacts, dict):
        raise EvidenceBuildError("artifacts 必须为字典类型")
    normalized: dict[str, bytes] = {}
    for raw_name, content in artifacts.items():
        if not isinstance(raw_name, str) or not raw_name.strip():
            raise EvidenceBuildError(f"非法的工件文件名：{raw_name!r}")
        if not isinstance(content, (bytes, bytearray)):
            raise EvidenceBuildError(f"工件「{raw_name}」内容必须为 bytes")
        rel = PurePosixPath(raw_name.replace("\\", "/"))
        if rel.is_absolute() or not rel.parts:
            raise EvidenceBuildError(f"工件路径不能为绝对路径：{raw_name!r}")
        if any(part in ("", ".", "..") for part in rel.parts):
            raise EvidenceBuildError(f"工件路径包含非法段：{raw_name!r}")
        if rel.parts[0] == ARTIFACTS_DIRNAME:
            if len(rel.parts) < 2:
                raise EvidenceBuildError(f"工件路径缺少文件名：{raw_name!r}")
            rel = PurePosixPath(*rel.parts[1:])
        bundle_rel = (PurePosixPath(ARTIFACTS_DIRNAME) / rel).as_posix()
        if bundle_rel in normalized:
            raise EvidenceBuildError(f"工件路径重复：{bundle_rel}")
        normalized[bundle_rel] = bytes(content)
    return normalized


def _build_manifest(bundle_dir: Path) -> dict[str, Any]:
    """扫描证据包目录并生成 SHA-256 清单（不含清单文件自身）。"""
    entries: list[dict[str, Any]] = []
    for current_root, dirnames, filenames in os.walk(bundle_dir):
        dirnames.sort()
        filenames.sort()
        base = Path(current_root)
        for filename in filenames:
            file_path = base / filename
            if not file_path.is_file():
                continue
            rel = file_path.relative_to(bundle_dir).as_posix()
            if rel == MANIFEST_FILENAME:
                continue
            entries.append(
                {
                    "path": rel,
                    "bytes": file_path.stat().st_size,
                    "sha256": _sha256_file(file_path),
                }
            )
    entries.sort(key=lambda item: item["path"])
    return {
        "manifest_version": MANIFEST_VERSION,
        "algorithm": MANIFEST_ALGORITHM,
        "files": entries,
    }


def write_bundle(
    out_dir: Path,
    dir_name: str,
    pack: dict[str, Any],
    artifacts: dict[str, bytes],
) -> Path:
    """补齐 pack 的 L8/tool/追溯矩阵/免责声明后，在临时目录完整写出并原子替换为正式证据包目录。"""
    if (
        not isinstance(dir_name, str)
        or not dir_name
        or dir_name in (".", "..")
        or "/" in dir_name
        or "\\" in dir_name
    ):
        raise EvidenceBuildError(f"非法的证据包目录名：{dir_name!r}")
    if not isinstance(pack, dict):
        raise EvidenceBuildError("证据包主字典 pack 必须为 dict")

    normalized_artifacts = _normalize_artifacts(artifacts)
    out_path = Path(out_dir)

    pack_copy = copy.deepcopy(pack)
    pack_copy["schema_version"] = 9
    layers = pack_copy.get("layers")
    if not isinstance(layers, dict):
        layers = {}
        pack_copy["layers"] = layers

    expected_files = sorted(
        [
            PACK_FILENAME,
            CERT_MD_FILENAME,
            CERT_HTML_FILENAME,
            *normalized_artifacts.keys(),
        ]
    )
    layers["L8"] = {
        "status": "PASS",
        "required": True,
        "name": "追溯证书",
        "files": expected_files,
        "note": L8_NOTE,
    }
    if not isinstance(pack_copy.get("tool"), dict):
        pack_copy["tool"] = _get_tool_info()
    pack_copy["traceability_matrix"] = build_traceability(pack_copy)
    pack_copy["disclaimers"] = list(DISCLAIMERS)

    tmp_dir: Path | None = None
    try:
        out_path.mkdir(parents=True, exist_ok=True)
        final_dir = out_path / dir_name
        if final_dir.exists():
            raise EvidenceBuildError(f"目标证据包目录已存在：{final_dir}")

        tmp_dir = Path(tempfile.mkdtemp(prefix=f".{dir_name}.", dir=out_path))

        for rel_posix, payload in sorted(normalized_artifacts.items()):
            target = tmp_dir / PurePosixPath(rel_posix)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)

        cert_md = render_markdown(pack_copy)
        cert_html = render_html(pack_copy)

        (tmp_dir / PACK_FILENAME).write_text(
            json.dumps(pack_copy, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        (tmp_dir / CERT_MD_FILENAME).write_text(cert_md, encoding="utf-8")
        (tmp_dir / CERT_HTML_FILENAME).write_text(cert_html, encoding="utf-8")

        manifest = _build_manifest(tmp_dir)
        (tmp_dir / MANIFEST_FILENAME).write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        issues = verify_pack(tmp_dir)
        if issues:
            raise EvidenceBuildError("证据包写入后校验失败：" + "；".join(issues))

        os.replace(tmp_dir, final_dir)
        tmp_dir = None
        return (final_dir / PACK_FILENAME).resolve()
    except EvidenceBuildError:
        if tmp_dir is not None and tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)
        raise
    except Exception as exc:
        if tmp_dir is not None and tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)
        raise EvidenceBuildError(f"生成证据包失败：{exc}") from exc


def _validate_manifest_rel_path(raw_path: Any) -> str | None:
    if not isinstance(raw_path, str) or not raw_path:
        return None
    if "\\" in raw_path:
        return None
    rel = PurePosixPath(raw_path)
    if rel.is_absolute() or not rel.parts:
        return None
    if any(part in ("", ".", "..") for part in rel.parts):
        return None
    posix = rel.as_posix()
    if posix != raw_path or posix == MANIFEST_FILENAME:
        return None
    return posix


def verify_pack(pack_dir: Path) -> list[str]:
    """根据 artifact_manifest.json 逐个校验目录内文件的完整性；返回空列表表示全部一致。"""
    root = Path(pack_dir)
    if not root.exists() or not root.is_dir():
        return [f"MANIFEST_ERROR 证据包目录不存在或不是目录：{root}"]

    manifest_path = root / MANIFEST_FILENAME
    if not manifest_path.is_file():
        return [f"MANIFEST_ERROR 清单文件不存在：{MANIFEST_FILENAME}"]

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return [f"MANIFEST_ERROR 清单无法解析：{exc}"]

    if not isinstance(manifest, dict):
        return ["MANIFEST_ERROR 清单根节点必须为 JSON 对象"]
    if manifest.get("manifest_version") != MANIFEST_VERSION:
        return [f"MANIFEST_ERROR 不支持的清单版本：{manifest.get('manifest_version')!r}"]
    if manifest.get("algorithm") != MANIFEST_ALGORITHM:
        return [f"MANIFEST_ERROR 不支持的哈希算法：{manifest.get('algorithm')!r}"]

    files_list = manifest.get("files")
    if not isinstance(files_list, list):
        return ["MANIFEST_ERROR 清单缺少有效的 files 列表"]

    parsed_entries: list[tuple[str, int, str]] = []
    seen_paths: set[str] = set()
    for idx, entry in enumerate(files_list):
        if not isinstance(entry, dict):
            return [f"MANIFEST_ERROR 清单第 {idx} 项不是对象"]
        rel_path = _validate_manifest_rel_path(entry.get("path"))
        if rel_path is None:
            return [f"MANIFEST_ERROR 清单第 {idx} 项路径非法：{entry.get('path')!r}"]
        if rel_path in seen_paths:
            return [f"MANIFEST_ERROR 清单存在重复路径：{rel_path}"]
        expected_bytes = entry.get("bytes")
        if (
            not isinstance(expected_bytes, int)
            or isinstance(expected_bytes, bool)
            or expected_bytes < 0
        ):
            return [f"MANIFEST_ERROR 清单条目「{rel_path}」的 bytes 字段非法"]
        expected_sha = entry.get("sha256")
        if (
            not isinstance(expected_sha, str)
            or len(expected_sha) != 64
            or any(ch not in _HEX_DIGITS for ch in expected_sha)
        ):
            return [f"MANIFEST_ERROR 清单条目「{rel_path}」的 sha256 字段非法"]
        seen_paths.add(rel_path)
        parsed_entries.append((rel_path, expected_bytes, expected_sha.lower()))

    missing_core = {PACK_FILENAME, CERT_MD_FILENAME, CERT_HTML_FILENAME} - seen_paths
    if missing_core:
        return [f"MANIFEST_ERROR 清单缺少证据包核心文件：{', '.join(sorted(missing_core))}"]

    issues: list[str] = []
    resolved_root = root.resolve()

    for rel_path, expected_bytes, expected_sha in sorted(
        parsed_entries, key=lambda item: item[0]
    ):
        target = root / PurePosixPath(rel_path)
        try:
            target = target.resolve()
            target.relative_to(resolved_root)
        except (OSError, RuntimeError, ValueError):
            issues.append(f"HASH_MISMATCH {rel_path}")
            continue
        if not target.exists() or not target.is_file():
            issues.append(f"MISSING {rel_path}")
            continue
        try:
            actual_size = target.stat().st_size
            actual_sha = _sha256_file(target)
        except OSError:
            issues.append(f"HASH_MISMATCH {rel_path}")
            continue
        if actual_size != expected_bytes or actual_sha != expected_sha:
            issues.append(f"HASH_MISMATCH {rel_path}")

    unlisted: list[str] = []
    for current_root, dirnames, filenames in os.walk(root):
        dirnames.sort()
        filenames.sort()
        base = Path(current_root)
        for filename in filenames:
            file_path = base / filename
            if not file_path.is_file():
                continue
            rel = file_path.relative_to(root).as_posix()
            if rel == MANIFEST_FILENAME:
                continue
            if rel not in seen_paths:
                unlisted.append(rel)

    for rel in sorted(unlisted):
        issues.append(f"UNLISTED {rel}")

    return issues
