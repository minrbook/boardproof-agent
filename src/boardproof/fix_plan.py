"""修复计划（--fix-plan）生成模块。

只出修复计划，不自动修改工程，由人执行修复。
失败闭合：凡本应生成修复项却因层号非法、字段缺失或理由无法解析而无法生成时，
一律记入错误并阻断，绝不静默跳过，也不使用占位符兜底。
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
import math
from pathlib import Path
import re
from typing import Any, Iterable

import yaml

from boardproof.l3 import BUILTIN_PROFILES, DEFAULT_PROFILE, ResolvedProfile, profile_path, resolve_profile
from boardproof.layers import format_layer, is_layer_id

KNOWN_KINDS: tuple[str, ...] = (
    "bom_fill_supplier_part",   # L1：BOM 行缺立创编号 → 补填
    "sch_erc_fix",              # L1：原理图 ERC 违规 → 人工修正
    "pcb_drc_fix",              # L1：PCB DRC 未通过 → 人工修正布线
    "circuit_fix",              # L2：仿真断言越限 → 人工改电路
    "part_replace_rating",      # L3：超额定/超降额 → 换更高额定器件
    "pcb_isolation_geometry",   # L4：隔离对间隙/爬电不足 → 改布局/开槽/扩板框
    "trace_widen",              # L5：I²R 预警 → 加宽走线
)
NOTE = "只出修复计划，不自动修改工程，由人执行修复"
PROFILE_NAME = DEFAULT_PROFILE

_RE_L1_BOM = re.compile(r"BOM 第 (\d+) 行（位号 ([^）]+)）缺少立创编号")
_RE_L1_PCB_DRC = re.compile(r"PCB「([^」]+)」DRC 未通过")
_RE_FIRST_CN_PARENS = re.compile(r"（([^）]+)）")
_RE_DESIGNATOR_SPLIT = re.compile(r"[,，\s]+")

_RawFixCandidate = tuple[str, str, dict[str, Any], str, str]


@dataclass(frozen=True)
class FixItem:
    """单条确定性修复候选项。"""

    id: str            # "FX01" 起顺序编号（按生成顺序）
    layer: str         # "L1".."L5"
    kind: str
    target: dict[str, Any]
    action: str        # 人可执行的中文描述
    evidence_ref: str  # 例如 "/layers/L4/pairs/0"
    in_whitelist: bool


def _as_finite_float(value: Any) -> float | None:
    """安全转为有限浮点数，排除布尔值与 NaN/Inf。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    val = float(value)
    if not math.isfinite(val):
        return None
    return val


def _interval_excess(value: float, low: float, high: float) -> float:
    """计算数值超出区间 [low, high] 的距离，在区间内返回 0。"""
    if value < low:
        return low - value
    if value > high:
        return value - high
    return 0.0


def _parse_point(pt: Any) -> tuple[float, float] | None:
    """解析二维坐标点 [x, y]。"""
    if not isinstance(pt, (list, tuple)) or len(pt) < 2:
        return None
    x = _as_finite_float(pt[0])
    y = _as_finite_float(pt[1])
    if x is None or y is None:
        return None
    return (x, y)


def _extract_endpoints(coords: Any) -> list[list[float]] | None:
    """从坐标点列表取首尾两点，无效则返回 None。"""
    if not isinstance(coords, list) or len(coords) < 2:
        return None
    start = _parse_point(coords[0])
    end = _parse_point(coords[-1])
    if start is None or end is None:
        return None
    return [[start[0], start[1]], [end[0], end[1]]]


def load_whitelist(
    profile_name: str | Path | ResolvedProfile = PROFILE_NAME,
) -> tuple[list[str], str | None, list[str]]:
    """读取指定 profile（内置名、YAML 文件路径或 ResolvedProfile）的 fix_plan 段，返回 (whitelist, source, errors)。"""
    label: str
    yaml_path: Path
    if isinstance(profile_name, ResolvedProfile):
        label = profile_name.name or profile_name.raw
        if profile_name.error is not None or profile_name.path is None:
            err = profile_name.error or f"无效的 profile：{profile_name.raw}"
            return [], None, [f"[FIX_PLAN] {err}"]
        yaml_path = (
            Path(profile_path(profile_name.name))
            if profile_name.is_builtin
            else profile_name.path
        )
    elif isinstance(profile_name, Path):
        resolved = resolve_profile(profile_name)
        label = resolved.name or resolved.raw
        if resolved.error is not None or resolved.path is None:
            err = resolved.error or f"无效的 profile：{profile_name}"
            return [], None, [f"[FIX_PLAN] {err}"]
        yaml_path = resolved.path
    elif isinstance(profile_name, str) and profile_name in BUILTIN_PROFILES:
        label = profile_name
        yaml_path = Path(profile_path(profile_name))
    else:
        resolved = resolve_profile(profile_name)
        label = resolved.name or resolved.raw
        if resolved.error is not None or resolved.path is None:
            err = resolved.error or f"无效的 profile：{profile_name}"
            return [], None, [f"[FIX_PLAN] {err}"]
        yaml_path = resolved.path

    try:
        data = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [], None, [f"[FIX_PLAN] 读取 profile「{label}」失败：{exc}"]

    if not isinstance(data, dict):
        return [], None, [f"[FIX_PLAN] profile「{label}」格式无效：根节点必须为映射"]

    section = data.get("fix_plan")
    if not isinstance(section, dict):
        return [], None, [f"[FIX_PLAN] profile「{label}」缺少 fix_plan 段或格式无效"]

    errors: list[str] = []
    raw_whitelist = section.get("whitelist")
    parsed_whitelist: list[str] = []

    if not isinstance(raw_whitelist, list) or not all(
        isinstance(item, str) for item in raw_whitelist
    ):
        errors.append(
            f"[FIX_PLAN] profile「{label}」的 fix_plan.whitelist 必须是字符串列表"
        )
    else:
        unknown: list[str] = []
        seen: set[str] = set()
        duplicates: list[str] = []
        for kind in raw_whitelist:
            if kind not in KNOWN_KINDS and kind not in unknown:
                unknown.append(kind)
            if kind in seen:
                if kind not in duplicates:
                    duplicates.append(kind)
            else:
                seen.add(kind)
        if unknown:
            errors.append(
                f"[FIX_PLAN] profile「{label}」的 fix_plan.whitelist 含未知类别：{', '.join(unknown)}"
            )
        if duplicates:
            errors.append(
                f"[FIX_PLAN] profile「{label}」的 fix_plan.whitelist 含重复项：{', '.join(duplicates)}"
            )
        if not errors:
            parsed_whitelist = list(raw_whitelist)

    raw_source = section.get("source")
    source: str | None = None
    if not isinstance(raw_source, str) or not raw_source.strip():
        errors.append(
            f"[FIX_PLAN] profile「{label}」的 fix_plan.source 必须是非空字符串"
        )
    else:
        source = raw_source

    if errors:
        return [], None, errors
    return parsed_whitelist, source, []


def _collect_l1(l1: Any, errors: list[str]) -> list[_RawFixCandidate]:
    """从 L1 结果提取候选 (layer, kind, target, action, evidence_ref)。"""
    if l1 is None:
        return []
    if not isinstance(l1, dict):
        errors.append("[FIX_PLAN] L1 层结果必须是字典")
        return []
    if l1.get("status") != "FAIL":
        return []

    reasons = l1.get("reasons")
    if not isinstance(reasons, list) or not reasons:
        errors.append("[FIX_PLAN] L1 状态为 FAIL 但缺少有效的 reasons 列表")
        return []

    out: list[_RawFixCandidate] = []
    for idx, reason in enumerate(reasons):
        if not isinstance(reason, str) or not reason.strip():
            errors.append(f"[FIX_PLAN] L1 reasons[{idx}] 不是非空字符串：{reason!r}")
            continue
        ref = f"/layers/L1/reasons/{idx}"

        bom_match = _RE_L1_BOM.search(reason)
        if bom_match is not None:
            bom_row = int(bom_match.group(1))
            raw_designators = bom_match.group(2).strip()
            designators = [
                d for d in _RE_DESIGNATOR_SPLIT.split(raw_designators) if d
            ]
            if bom_row <= 0 or not designators:
                errors.append(
                    f"[FIX_PLAN] L1 reasons[{idx}] BOM 缺立创编号理由缺少有效位号或行号：{reason}"
                )
                continue
            for des in designators:
                out.append(
                    (
                        "L1",
                        "bom_fill_supplier_part",
                        {"designator": des, "bom_row": bom_row},
                        f"为 {des} 补填立创编号（Supplier Part）：编号由人选型确认后在 EDA 中填写",
                        ref,
                    )
                )
            continue

        drc_match = _RE_L1_PCB_DRC.search(reason)
        if drc_match is not None:
            pcb_name = drc_match.group(1).strip()
            if not pcb_name:
                errors.append(
                    f"[FIX_PLAN] L1 reasons[{idx}] PCB DRC 理由缺少 PCB 名称：{reason}"
                )
                continue
            parens_match = _RE_FIRST_CN_PARENS.search(reason)
            detail = f"（{parens_match.group(1)}）" if parens_match is not None else ""
            out.append(
                (
                    "L1",
                    "pcb_drc_fix",
                    {"pcb": pcb_name},
                    f"按官方 PCB DRC 报告人工修正 PCB「{pcb_name}」的违规{detail}，改后重跑 verify",
                    ref,
                )
            )
            continue

        if reason.startswith("[L1]") and "原理图" in reason:
            stripped = (
                reason[len("[L1] ") :]
                if reason.startswith("[L1] ")
                else reason[len("[L1]") :].lstrip()
            )
            if not stripped:
                errors.append(
                    f"[FIX_PLAN] L1 reasons[{idx}] 原理图 ERC 理由内容为空：{reason}"
                )
                continue
            out.append(
                (
                    "L1",
                    "sch_erc_fix",
                    {"reason": reason},
                    f"按官方原理图 ERC 报告人工修正：{stripped}",
                    ref,
                )
            )
            continue

        # L1 status == "FAIL" 的 reasons 均为确定性门禁失败（无纯信息条目）；
        # 无法映射到已知修复类别（bom_fill_supplier_part / pcb_drc_fix / sch_erc_fix）时
        # 失败闭合记录错误，绝不静默跳过。
        errors.append(
            f"[FIX_PLAN] L1 reasons[{idx}] 无法映射到已知修复类别：{reason}"
        )
    return out


def _collect_l2(l2: Any, errors: list[str]) -> list[_RawFixCandidate]:
    """从 L2 结果提取候选。"""
    if l2 is None:
        return []
    if not isinstance(l2, dict):
        errors.append("[FIX_PLAN] L2 层结果必须是字典")
        return []
    if l2.get("status") != "FAIL":
        return []

    points = l2.get("points")
    if not isinstance(points, list) or not points:
        errors.append("[FIX_PLAN] L2 状态为 FAIL 但缺少有效的 points 列表")
        return []

    err_start = len(errors)
    worst_by_id: dict[str, dict[str, Any]] = {}
    for pt_idx, pt in enumerate(points):
        if not isinstance(pt, dict):
            errors.append(f"[FIX_PLAN] L2 points[{pt_idx}] 不是有效字典")
            continue
        vin = _as_finite_float(pt.get("vin_v"))
        assertions = pt.get("assertions")
        if vin is None:
            errors.append(
                f"[FIX_PLAN] L2 points[{pt_idx}] 缺少有效数值 vin_v：{pt.get('vin_v')!r}"
            )
            continue
        if not isinstance(assertions, list):
            errors.append(f"[FIX_PLAN] L2 points[{pt_idx}] 缺少有效的 assertions 列表")
            continue

        for a_idx, item in enumerate(assertions):
            if not isinstance(item, dict):
                errors.append(
                    f"[FIX_PLAN] L2 points[{pt_idx}].assertions[{a_idx}] 不是有效字典"
                )
                continue
            passed = item.get("pass")
            if passed is True:
                continue
            if passed is not False:
                errors.append(
                    f"[FIX_PLAN] L2 points[{pt_idx}].assertions[{a_idx}] 缺少有效布尔字段 pass：{passed!r}"
                )
                continue

            aid = item.get("id")
            if not isinstance(aid, str) or not aid.strip():
                errors.append(
                    f"[FIX_PLAN] L2 points[{pt_idx}].assertions[{a_idx}] 失败断言缺少有效 id"
                )
                continue

            subject_key: str
            subject_val: Any
            subject_label: str
            unit: str
            low: float | None
            high: float | None
            sample_keys: tuple[str, str, str]

            if isinstance(item.get("net"), str) and item["net"].strip():
                subject_key = "net"
                subject_val = item["net"]
                subject_label = f"网络 {subject_val}"
                unit = "V"
                low = _as_finite_float(item.get("low_v"))
                high = _as_finite_float(item.get("high_v"))
                sample_keys = ("op_v", "tran_min_v", "tran_max_v")
            elif isinstance(item.get("element"), str) and item["element"].strip():
                subject_key = "element"
                subject_val = item["element"]
                subject_label = f"元件 {subject_val}"
                unit = "A"
                low = _as_finite_float(item.get("low_a"))
                high = _as_finite_float(item.get("high_a"))
                sample_keys = ("op_a", "tran_min_a", "tran_max_a")
            else:
                errors.append(
                    f"[FIX_PLAN] L2 points[{pt_idx}].assertions[{a_idx}]（{aid}）缺少有效 net 或 element"
                )
                continue

            if low is None or high is None or low > high:
                errors.append(
                    f"[FIX_PLAN] L2 points[{pt_idx}].assertions[{a_idx}]（{aid}）缺少有效允许区间上下限"
                )
                continue

            samples = [
                val
                for key in sample_keys
                if (val := _as_finite_float(item.get(key))) is not None
            ]
            if not samples:
                errors.append(
                    f"[FIX_PLAN] L2 points[{pt_idx}].assertions[{a_idx}]（{aid}）"
                    f"缺少有效实测值（{', '.join(sample_keys)}）"
                )
                continue

            point_worst = max(samples, key=lambda v: _interval_excess(v, low, high))
            excess = _interval_excess(point_worst, low, high)

            prev = worst_by_id.get(aid)
            if prev is None or excess > prev["excess"]:
                worst_by_id[aid] = {
                    "excess": excess,
                    "subject_key": subject_key,
                    "subject_val": subject_val,
                    "subject_label": subject_label,
                    "worst_value": point_worst,
                    "worst_vin_v": vin,
                    "low": low,
                    "high": high,
                    "unit": unit,
                }

    if not worst_by_id and len(errors) == err_start:
        errors.append("[FIX_PLAN] L2 状态为 FAIL 但未找到任何失败断言，无法生成修复项")
        return []

    out: list[_RawFixCandidate] = []
    for aid, info in worst_by_id.items():
        target = {
            "assertion": aid,
            info["subject_key"]: info["subject_val"],
            "worst_value": info["worst_value"],
            "worst_vin_v": info["worst_vin_v"],
            "low": info["low"],
            "high": info["high"],
            "unit": info["unit"],
        }
        action = (
            f"人工排查并修改电路，使断言 {aid}（{info['subject_label']}）"
            f"回到区间 [{info['low']:.4g}, {info['high']:.4g}] {info['unit']}；"
            f"最差实测 {info['worst_value']:.4g} {info['unit']}（Vin={info['worst_vin_v']:.4g} V）"
        )
        out.append(("L2", "circuit_fix", target, action, "/layers/L2/points"))
    return out


def _collect_l3(l3: Any, errors: list[str]) -> list[_RawFixCandidate]:
    """从 L3 结果提取候选。"""
    if l3 is None:
        return []
    if not isinstance(l3, dict):
        errors.append("[FIX_PLAN] L3 层结果必须是字典")
        return []
    l3_status = l3.get("status")
    if l3_status not in ("FAIL", "WARN"):
        return []

    rows = l3.get("rows")
    if not isinstance(rows, list):
        errors.append("[FIX_PLAN] L3 缺少有效的 rows 列表")
        return []

    err_start = len(errors)
    out: list[_RawFixCandidate] = []
    for idx, row in enumerate(rows):
        if not isinstance(row, dict):
            errors.append(f"[FIX_PLAN] L3 rows[{idx}] 不是有效字典")
            continue
        row_status = row.get("status")
        if row_status in ("PASS", "GRAY", "UNCHECKED"):
            # PASS 达标、GRAY 灰区、UNCHECKED 未检（缺手册参数）均不生成换件项。
            continue
        if row_status not in ("OVER_RATED", "OVER_DERATED"):
            errors.append(f"[FIX_PLAN] L3 rows[{idx}] 状态无法识别：{row_status!r}")
            continue

        des = row.get("designator")
        item_name = row.get("item")
        unit = row.get("unit")
        stress = _as_finite_float(row.get("stress"))
        rated = _as_finite_float(row.get("rated"))

        bad_fields: list[str] = []
        if not isinstance(des, str) or not des.strip():
            bad_fields.append("designator")
        if not isinstance(item_name, str) or not item_name.strip():
            bad_fields.append("item")
        if not isinstance(unit, str):
            bad_fields.append("unit")
        if stress is None:
            bad_fields.append("stress")
        if rated is None:
            bad_fields.append("rated")

        factor: float | None = None
        if row_status == "OVER_DERATED":
            factor = _as_finite_float(row.get("factor"))
            if factor is None or factor <= 0:
                bad_fields.append("factor")

        if bad_fields:
            label = f"（{des}）" if isinstance(des, str) and des.strip() else ""
            errors.append(
                f"[FIX_PLAN] L3 rows[{idx}]{label} 状态为 {row_status} 但缺少或非法字段："
                f"{', '.join(bad_fields)}"
            )
            continue

        assert isinstance(des, str)
        assert isinstance(item_name, str)
        assert isinstance(unit, str)
        assert stress is not None
        assert rated is not None
        if row_status == "OVER_RATED":
            need = stress
        else:
            assert factor is not None and factor > 0
            need = stress / factor

        target = {
            "designator": des,
            "item": item_name,
            "stress": stress,
            "rated": rated,
            "need": need,
            "unit": unit,
            "row_status": row_status,
        }
        action = (
            f"将 {des} 更换为 {item_name} 额定 ≥ {need:.4g} {unit} 的器件"
            f"（当前额定 {rated:.4g} {unit}，工作应力 {stress:.4g} {unit}）；"
            "换件可能改变封装与布局，由人选型"
        )
        out.append(("L3", "part_replace_rating", target, action, f"/layers/L3/rows/{idx}"))

    if l3_status == "FAIL" and not out and len(errors) == err_start:
        errors.append("[FIX_PLAN] L3 状态为 FAIL 但未找到任何超额定/超降额行，无法生成修复项")
    return out


def _build_l4_subdetail(
    pair_idx: int,
    pair_label: str,
    label: str,
    worst_key: str,
    measured: float,
    required: float,
    worst: Any,
    coords_key: str,
) -> tuple[dict[str, Any] | None, str | None, list[str]]:
    """严格校验并构造 L4 电气间隙或沿面爬电的子项字典与描述片段，失败闭合不兜底。"""
    if not isinstance(worst, dict):
        return (
            None,
            None,
            [
                f"[FIX_PLAN] L4 pairs[{pair_idx}]（{pair_label}）{label}缺少有效的 {worst_key} 字典"
            ],
        )

    sub_errors: list[str] = []
    net_a = worst.get("net_a")
    net_b = worst.get("net_b")
    raw_layer = worst.get("layer")
    endpoints = _extract_endpoints(worst.get(coords_key))

    if not isinstance(net_a, str) or not net_a.strip():
        sub_errors.append(
            f"[FIX_PLAN] L4 pairs[{pair_idx}]（{pair_label}）{label} {worst_key} 缺少有效 net_a：{net_a!r}"
        )
    if not isinstance(net_b, str) or not net_b.strip():
        sub_errors.append(
            f"[FIX_PLAN] L4 pairs[{pair_idx}]（{pair_label}）{label} {worst_key} 缺少有效 net_b：{net_b!r}"
        )
    if not is_layer_id(raw_layer):
        sub_errors.append(
            f"[FIX_PLAN] L4 pairs[{pair_idx}]（{pair_label}）{label} {worst_key} "
            f"缺少有效正整数层号 layer：{raw_layer!r}"
        )
    if endpoints is None:
        sub_errors.append(
            f"[FIX_PLAN] L4 pairs[{pair_idx}]（{pair_label}）{label} {worst_key} "
            f"缺少有效坐标 {coords_key}"
        )

    if sub_errors:
        return None, None, sub_errors

    assert isinstance(net_a, str)
    assert isinstance(net_b, str)
    assert is_layer_id(raw_layer)
    assert endpoints is not None
    (x1, y1), (x2, y2) = endpoints
    coord_text = f"({x1:.3f},{y1:.3f})->({x2:.3f},{y2:.3f})"

    info = {
        "measured_mm": measured,
        "required_mm": required,
        "net_a": net_a,
        "net_b": net_b,
        "layer": raw_layer,
        "points": endpoints,
    }
    text = (
        f"{label}实测 {measured:.3f} mm / 要求 {required:.3f} mm"
        f"（网络 {net_a}–{net_b}，{format_layer(raw_layer)}，坐标 {coord_text}）"
    )
    return info, text, []


def _collect_l4(l4: Any, errors: list[str]) -> list[_RawFixCandidate]:
    """从 L4 结果提取候选。"""
    if l4 is None:
        return []
    if not isinstance(l4, dict):
        errors.append("[FIX_PLAN] L4 层结果必须是字典")
        return []
    if l4.get("status") != "FAIL":
        return []

    pairs = l4.get("pairs")
    if not isinstance(pairs, list) or not pairs:
        errors.append("[FIX_PLAN] L4 状态为 FAIL 但缺少有效的 pairs 列表")
        return []

    err_start = len(errors)
    out: list[_RawFixCandidate] = []
    for idx, pair in enumerate(pairs):
        if not isinstance(pair, dict):
            errors.append(f"[FIX_PLAN] L4 pairs[{idx}] 不是有效字典")
            continue
        pair_status = pair.get("status")
        if pair_status == "PASS":
            continue
        if pair_status != "FAIL":
            errors.append(f"[FIX_PLAN] L4 pairs[{idx}] 状态无法识别：{pair_status!r}")
            continue

        group_a = pair.get("group_a")
        group_b = pair.get("group_b")
        if (
            not isinstance(group_a, str)
            or not group_a.strip()
            or not isinstance(group_b, str)
            or not group_b.strip()
        ):
            errors.append(
                f"[FIX_PLAN] L4 pairs[{idx}] 状态为 FAIL 但缺少有效电压组名 group_a/group_b"
            )
            continue

        pair_label = f"{group_a}–{group_b}"
        raw_measured_c = pair.get("measured_min_clearance_mm")
        raw_required_c = pair.get("min_clearance_mm")
        raw_measured_p = pair.get("measured_min_creepage_mm")
        raw_required_p = pair.get("min_creepage_mm")

        measured_c = _as_finite_float(raw_measured_c)
        required_c = _as_finite_float(raw_required_c)
        measured_p = _as_finite_float(raw_measured_p)
        required_p = _as_finite_float(raw_required_p)

        pair_errors: list[str] = []
        if raw_measured_c is not None and (measured_c is None or measured_c < 0):
            pair_errors.append(
                f"[FIX_PLAN] L4 pairs[{idx}]（{pair_label}）的 measured_min_clearance_mm 非法：{raw_measured_c!r}"
            )
        if required_c is None or required_c <= 0:
            pair_errors.append(
                f"[FIX_PLAN] L4 pairs[{idx}]（{pair_label}）缺少有效正数 min_clearance_mm：{raw_required_c!r}"
            )
        if raw_measured_p is not None and (measured_p is None or measured_p < 0):
            pair_errors.append(
                f"[FIX_PLAN] L4 pairs[{idx}]（{pair_label}）的 measured_min_creepage_mm 非法：{raw_measured_p!r}"
            )
        if required_p is None or required_p <= 0:
            pair_errors.append(
                f"[FIX_PLAN] L4 pairs[{idx}]（{pair_label}）缺少有效正数 min_creepage_mm：{raw_required_p!r}"
            )

        clearance_info: dict[str, Any] | None = None
        creepage_info: dict[str, Any] | None = None
        parts: list[str] = []

        if (
            measured_c is not None
            and required_c is not None
            and measured_c < required_c
        ):
            c_info, c_text, c_errs = _build_l4_subdetail(
                idx,
                pair_label,
                "电气间隙",
                "clearance_worst",
                measured_c,
                required_c,
                pair.get("clearance_worst"),
                "points",
            )
            if c_errs:
                pair_errors.extend(c_errs)
            elif c_info is not None and c_text is not None:
                clearance_info = c_info
                parts.append(c_text)

        if (
            measured_p is not None
            and required_p is not None
            and measured_p < required_p
        ):
            p_info, p_text, p_errs = _build_l4_subdetail(
                idx,
                pair_label,
                "沿面爬电",
                "creepage_worst",
                measured_p,
                required_p,
                pair.get("creepage_worst"),
                "path",
            )
            if p_errs:
                pair_errors.extend(p_errs)
            elif p_info is not None and p_text is not None:
                creepage_info = p_info
                parts.append(p_text)

        if pair_errors:
            errors.extend(pair_errors)
            continue

        if not parts:
            errors.append(
                f"[FIX_PLAN] L4 pairs[{idx}]（{pair_label}）状态为 FAIL 但缺少有效的电气间隙/沿面爬电越限测量信息"
            )
            continue

        target = {
            "group_a": group_a,
            "group_b": group_b,
            "clearance": clearance_info,
            "creepage": creepage_info,
        }
        action = (
            f"人工增大电压组 {group_a}–{group_b} 的隔离距离：{'；'.join(parts)}。"
            "可移动器件、改走线、加开槽或扩大板框，需人工评估板框空间"
        )
        out.append(
            ("L4", "pcb_isolation_geometry", target, action, f"/layers/L4/pairs/{idx}")
        )

    if not out and len(errors) == err_start:
        errors.append("[FIX_PLAN] L4 状态为 FAIL 但未找到任何状态为 FAIL 的隔离对，无法生成修复项")
    return out


def _collect_l5(l5: Any, errors: list[str]) -> list[_RawFixCandidate]:
    """从 L5 结果提取候选（铜层层号严格要求正整数 int）。"""
    if l5 is None:
        return []
    if not isinstance(l5, dict):
        errors.append("[FIX_PLAN] L5 层结果必须是字典")
        return []
    if l5.get("status") != "WARN":
        return []

    thresholds = l5.get("thresholds")
    if not isinstance(thresholds, dict):
        errors.append("[FIX_PLAN] L5 状态为 WARN 但缺少有效的 thresholds 配置")
        return []
    max_drop_pct = _as_finite_float(thresholds.get("max_drop_pct"))
    max_j = _as_finite_float(thresholds.get("max_current_density_a_per_mm2"))
    if (
        max_drop_pct is None
        or max_drop_pct <= 0
        or max_j is None
        or max_j <= 0
    ):
        errors.append(
            "[FIX_PLAN] L5 thresholds 缺少有效正数 max_drop_pct 或 max_current_density_a_per_mm2"
        )
        return []

    rows = l5.get("rows")
    if not isinstance(rows, list) or not rows:
        errors.append("[FIX_PLAN] L5 状态为 WARN 但缺少有效的 rows 列表")
        return []

    err_start = len(errors)
    out: list[_RawFixCandidate] = []
    for idx, row in enumerate(rows):
        if not isinstance(row, dict):
            errors.append(f"[FIX_PLAN] L5 rows[{idx}] 不是有效字典")
            continue
        row_status = row.get("status")
        if row_status == "PASS":
            continue
        if row_status != "WARN":
            errors.append(f"[FIX_PLAN] L5 rows[{idx}] 状态无法识别：{row_status!r}")
            continue

        net = row.get("net")
        layer_id = row.get("layer")
        current_a = _as_finite_float(row.get("current_a"))
        nominal_v = _as_finite_float(row.get("nominal_v"))
        length_mm = _as_finite_float(row.get("length_mm"))
        min_width_mm = _as_finite_float(row.get("min_width_mm"))
        thickness_mm = _as_finite_float(row.get("thickness_mm"))
        rho_ohm_m = _as_finite_float(row.get("rho_ohm_m"))

        row_errors: list[str] = []
        if not isinstance(net, str) or not net.strip():
            row_errors.append(f"[FIX_PLAN] L5 rows[{idx}] 缺少有效网络名 net：{net!r}")
        if not is_layer_id(layer_id):
            net_label = f"（网络 {net}）" if isinstance(net, str) and net.strip() else ""
            row_errors.append(
                f"[FIX_PLAN] L5 rows[{idx}]{net_label} 层号非法（必须为正整数 int）：{layer_id!r}"
            )

        bad_fields: list[str] = []
        if current_a is None or current_a < 0:
            bad_fields.append("current_a")
        if nominal_v is None or nominal_v <= 0:
            bad_fields.append("nominal_v")
        if length_mm is None or length_mm < 0:
            bad_fields.append("length_mm")
        if min_width_mm is None or min_width_mm < 0:
            bad_fields.append("min_width_mm")
        if thickness_mm is None or thickness_mm <= 0:
            bad_fields.append("thickness_mm")
        if rho_ohm_m is None or rho_ohm_m < 0:
            bad_fields.append("rho_ohm_m")

        if bad_fields:
            context_parts: list[str] = []
            if isinstance(net, str) and net.strip():
                context_parts.append(f"网络 {net}")
            if is_layer_id(layer_id):
                context_parts.append(format_layer(layer_id))
            ctx = f"（{'，'.join(context_parts)}）" if context_parts else ""
            row_errors.append(
                f"[FIX_PLAN] L5 rows[{idx}]{ctx} 缺少或非法字段：{', '.join(bad_fields)}"
            )

        if row_errors:
            errors.extend(row_errors)
            continue

        assert isinstance(net, str)
        assert is_layer_id(layer_id)
        assert current_a is not None
        assert nominal_v is not None
        assert length_mm is not None
        assert min_width_mm is not None
        assert thickness_mm is not None
        assert rho_ohm_m is not None

        w_j = current_a / (max_j * thickness_mm)
        w_drop = (
            current_a
            * rho_ohm_m
            * (length_mm / 1000.0)
            / ((max_drop_pct / 100.0) * nominal_v * (thickness_mm / 1000.0))
            * 1000.0
        )
        need = max(w_j, w_drop)

        target = {
            "net": net,
            "layer": layer_id,
            "min_width_mm": min_width_mm,
            "need_width_mm": need,
            "current_a": current_a,
            "thickness_mm": thickness_mm,
        }
        action = (
            f"将网络 {net} {format_layer(layer_id)} 走线最小线宽由 {min_width_mm:.3f} mm "
            f"加宽至 ≥ {need:.3f} mm（电流 {current_a:.4g} A，铜厚 {thickness_mm:g} mm；"
            f"门限：压降 ≤ {max_drop_pct:g}%、电流密度 ≤ {max_j:g} A/mm²）；"
            "改线宽可能需要重布线或扩大板框，需人工评估"
        )
        out.append(("L5", "trace_widen", target, action, f"/layers/L5/rows/{idx}"))

    if not out and len(errors) == err_start:
        errors.append("[FIX_PLAN] L5 状态为 WARN 但未找到任何状态为 WARN 的行，无法生成修复项")
    return out


def build_items(
    layers: dict[str, Any], whitelist: list[str]
) -> tuple[list[FixItem], list[str]]:
    """按 L1→L5 顺序确定性生成修复候选项，返回 (items, errors)；不修改输入字典。"""
    errors: list[str] = []
    if not isinstance(layers, dict):
        errors.append("[FIX_PLAN] layers 输入必须是字典")
        return [], errors
    whitelist_set = set(whitelist) if isinstance(whitelist, (list, tuple, set)) else set()

    raw_items: list[_RawFixCandidate] = []
    raw_items.extend(_collect_l1(layers.get("L1"), errors))
    raw_items.extend(_collect_l2(layers.get("L2"), errors))
    raw_items.extend(_collect_l3(layers.get("L3"), errors))
    raw_items.extend(_collect_l4(layers.get("L4"), errors))
    raw_items.extend(_collect_l5(layers.get("L5"), errors))

    result: list[FixItem] = []
    for seq, (layer, kind, target, action, evidence_ref) in enumerate(raw_items, start=1):
        result.append(
            FixItem(
                id=f"FX{seq:02d}",
                layer=layer,
                kind=kind,
                target=target,
                action=action,
                evidence_ref=evidence_ref,
                in_whitelist=kind in whitelist_set,
            )
        )
    return result, errors


def split(items: Iterable[FixItem]) -> tuple[list[FixItem], list[FixItem]]:
    """按白名单归属拆分为 (planned, human_eco)。"""
    planned: list[FixItem] = []
    human_eco: list[FixItem] = []
    for item in items:
        if item.in_whitelist:
            planned.append(item)
        else:
            human_eco.append(item)
    return planned, human_eco


def render(item: FixItem) -> str:
    """将候选项格式化为单行文本。"""
    return f"[FIX_PLAN][{item.layer}] {item.action}"


def to_dict(item: FixItem) -> dict[str, Any]:
    """将候选项转换为普通字典。"""
    return dataclasses.asdict(item)


def plan_record(
    enabled: bool,
    whitelist: list[str],
    source: str | None,
    planned: list[FixItem],
    human_eco: list[FixItem],
    errors: list[str],
    *,
    profile: str = PROFILE_NAME,
) -> dict[str, Any]:
    """生成写入证据包的 fix_plan 段记录。"""
    if not enabled:
        return {
            "enabled": False,
            "note": "未启用 --fix-plan",
        }
    return {
        "enabled": True,
        "note": NOTE,
        "profile": profile,
        "whitelist": list(whitelist),
        "whitelist_source": source,
        "planned": [to_dict(item) for item in planned],
        "human_eco": [to_dict(item) for item in human_eco],
        "errors": list(errors),
    }
