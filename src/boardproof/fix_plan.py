"""修复计划（--fix-plan）生成模块。

只出修复计划，不自动修改工程，由人执行修复。
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
import math
from pathlib import Path
import re
from typing import Any, Iterable

import yaml

from boardproof.l3 import profile_path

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
PROFILE_NAME = "desktop"

_RE_L1_BOM = re.compile(r"BOM 第 (\d+) 行（位号 ([^）]+)）缺少立创编号")
_RE_L1_PCB_DRC = re.compile(r"PCB「([^」]+)」DRC 未通过")
_RE_FIRST_CN_PARENS = re.compile(r"（([^）]+)）")
_RE_DESIGNATOR_SPLIT = re.compile(r"[,，\s]+")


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
    profile_name: str = PROFILE_NAME,
) -> tuple[list[str], str | None, list[str]]:
    """读取 l3.profile_path(profile_name) 指向的 YAML 的 fix_plan 段，返回 (whitelist, source, errors)。"""
    try:
        yaml_path = Path(profile_path(profile_name))
        data = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [], None, [f"[FIX_PLAN] 读取 profile「{profile_name}」失败：{exc}"]

    if not isinstance(data, dict):
        return [], None, [f"[FIX_PLAN] profile「{profile_name}」格式无效：根节点必须为映射"]

    section = data.get("fix_plan")
    if not isinstance(section, dict):
        return [], None, [f"[FIX_PLAN] profile「{profile_name}」缺少 fix_plan 段或格式无效"]

    errors: list[str] = []
    raw_whitelist = section.get("whitelist")
    parsed_whitelist: list[str] = []

    if not isinstance(raw_whitelist, list) or not all(
        isinstance(item, str) for item in raw_whitelist
    ):
        errors.append(
            f"[FIX_PLAN] profile「{profile_name}」的 fix_plan.whitelist 必须是字符串列表"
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
                f"[FIX_PLAN] profile「{profile_name}」的 fix_plan.whitelist 含未知类别：{', '.join(unknown)}"
            )
        if duplicates:
            errors.append(
                f"[FIX_PLAN] profile「{profile_name}」的 fix_plan.whitelist 含重复项：{', '.join(duplicates)}"
            )
        if not errors:
            parsed_whitelist = list(raw_whitelist)

    raw_source = section.get("source")
    source: str | None = None
    if not isinstance(raw_source, str) or not raw_source.strip():
        errors.append(
            f"[FIX_PLAN] profile「{profile_name}」的 fix_plan.source 必须是非空字符串"
        )
    else:
        source = raw_source

    if errors:
        return [], None, errors
    return parsed_whitelist, source, []


def _collect_l1(l1: Any) -> list[tuple[str, str, dict[str, Any], str, str]]:
    """从 L1 结果提取候选 (layer, kind, target, action, evidence_ref)。"""
    if not isinstance(l1, dict) or l1.get("status") != "FAIL":
        return []
    reasons = l1.get("reasons")
    if not isinstance(reasons, list):
        return []

    out: list[tuple[str, str, dict[str, Any], str, str]] = []
    for idx, reason in enumerate(reasons):
        if not isinstance(reason, str):
            continue
        ref = f"/layers/L1/reasons/{idx}"

        bom_match = _RE_L1_BOM.search(reason)
        if bom_match is not None:
            bom_row = int(bom_match.group(1))
            raw_designators = bom_match.group(2).strip()
            designators = [
                d for d in _RE_DESIGNATOR_SPLIT.split(raw_designators) if d
            ]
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
            pcb_name = drc_match.group(1)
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
            out.append(
                (
                    "L1",
                    "sch_erc_fix",
                    {"reason": reason},
                    f"按官方原理图 ERC 报告人工修正：{stripped}",
                    ref,
                )
            )
    return out


def _collect_l2(l2: Any) -> list[tuple[str, str, dict[str, Any], str, str]]:
    """从 L2 结果提取候选。"""
    if not isinstance(l2, dict) or l2.get("status") != "FAIL":
        return []
    points = l2.get("points")
    if not isinstance(points, list):
        return []

    worst_by_id: dict[str, dict[str, Any]] = {}
    for pt in points:
        if not isinstance(pt, dict):
            continue
        vin = _as_finite_float(pt.get("vin_v"))
        assertions = pt.get("assertions")
        if vin is None or not isinstance(assertions, list):
            continue

        for item in assertions:
            if not isinstance(item, dict) or item.get("pass") is not False:
                continue
            aid = item.get("id")
            if not isinstance(aid, str) or not aid:
                continue

            subject_key: str
            subject_val: Any
            subject_label: str
            unit: str
            low: float | None
            high: float | None
            sample_keys: tuple[str, str, str]

            if isinstance(item.get("net"), str) and item.get("net"):
                subject_key = "net"
                subject_val = item["net"]
                subject_label = f"网络 {subject_val}"
                unit = "V"
                low = _as_finite_float(item.get("low_v"))
                high = _as_finite_float(item.get("high_v"))
                sample_keys = ("op_v", "tran_min_v", "tran_max_v")
            elif isinstance(item.get("element"), str) and item.get("element"):
                subject_key = "element"
                subject_val = item["element"]
                subject_label = f"元件 {subject_val}"
                unit = "A"
                low = _as_finite_float(item.get("low_a"))
                high = _as_finite_float(item.get("high_a"))
                sample_keys = ("op_a", "tran_min_a", "tran_max_a")
            else:
                continue

            if low is None or high is None or low > high:
                continue

            samples = [
                val
                for key in sample_keys
                if (val := _as_finite_float(item.get(key))) is not None
            ]
            if not samples:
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

    out: list[tuple[str, str, dict[str, Any], str, str]] = []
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


def _collect_l3(l3: Any) -> list[tuple[str, str, dict[str, Any], str, str]]:
    """从 L3 结果提取候选。"""
    if not isinstance(l3, dict) or l3.get("status") not in ("FAIL", "WARN"):
        return []
    rows = l3.get("rows")
    if not isinstance(rows, list):
        return []

    out: list[tuple[str, str, dict[str, Any], str, str]] = []
    for idx, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        row_status = row.get("status")
        if row_status not in ("OVER_RATED", "OVER_DERATED"):
            continue

        des = row.get("designator")
        item_name = row.get("item")
        unit = row.get("unit")
        stress = _as_finite_float(row.get("stress"))
        rated = _as_finite_float(row.get("rated"))
        if (
            not isinstance(des, str)
            or not des
            or not isinstance(item_name, str)
            or not item_name
            or not isinstance(unit, str)
            or stress is None
            or rated is None
        ):
            continue

        if row_status == "OVER_RATED":
            need = stress
        else:
            factor = _as_finite_float(row.get("factor"))
            if factor is None or factor <= 0:
                continue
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
    return out


def _build_l4_subdetail(
    label: str,
    measured: float,
    required: float,
    worst: Any,
    coords_key: str,
) -> tuple[dict[str, Any], str]:
    """构造 L4 电气间隙或沿面爬电的子项字典与描述片段。"""
    worst_dict = worst if isinstance(worst, dict) else {}
    net_a = worst_dict.get("net_a") if isinstance(worst_dict.get("net_a"), str) else "?"
    net_b = worst_dict.get("net_b") if isinstance(worst_dict.get("net_b"), str) else "?"
    layer_name = (
        worst_dict.get("layer") if isinstance(worst_dict.get("layer"), str) else "?"
    )
    endpoints = _extract_endpoints(worst_dict.get(coords_key))
    if endpoints is not None:
        (x1, y1), (x2, y2) = endpoints
        coord_text = f"({x1:.3f},{y1:.3f})->({x2:.3f},{y2:.3f})"
    else:
        coord_text = "未知"

    info = {
        "measured_mm": measured,
        "required_mm": required,
        "net_a": net_a,
        "net_b": net_b,
        "layer": layer_name,
        "points": endpoints,
    }
    text = (
        f"{label}实测 {measured:.3f} mm / 要求 {required:.3f} mm"
        f"（网络 {net_a}–{net_b}，层 {layer_name}，坐标 {coord_text}）"
    )
    return info, text


def _collect_l4(l4: Any) -> list[tuple[str, str, dict[str, Any], str, str]]:
    """从 L4 结果提取候选。"""
    if not isinstance(l4, dict) or l4.get("status") != "FAIL":
        return []
    pairs = l4.get("pairs")
    if not isinstance(pairs, list):
        return []

    out: list[tuple[str, str, dict[str, Any], str, str]] = []
    for idx, pair in enumerate(pairs):
        if not isinstance(pair, dict) or pair.get("status") != "FAIL":
            continue
        group_a = pair.get("group_a")
        group_b = pair.get("group_b")
        if (
            not isinstance(group_a, str)
            or not group_a
            or not isinstance(group_b, str)
            or not group_b
        ):
            continue

        measured_c = _as_finite_float(pair.get("measured_min_clearance_mm"))
        required_c = _as_finite_float(pair.get("min_clearance_mm"))
        measured_p = _as_finite_float(pair.get("measured_min_creepage_mm"))
        required_p = _as_finite_float(pair.get("min_creepage_mm"))

        clearance_info: dict[str, Any] | None = None
        creepage_info: dict[str, Any] | None = None
        parts: list[str] = []

        if (
            measured_c is not None
            and required_c is not None
            and measured_c < required_c
        ):
            clearance_info, text = _build_l4_subdetail(
                "电气间隙",
                measured_c,
                required_c,
                pair.get("clearance_worst"),
                "points",
            )
            parts.append(text)

        if (
            measured_p is not None
            and required_p is not None
            and measured_p < required_p
        ):
            creepage_info, text = _build_l4_subdetail(
                "沿面爬电",
                measured_p,
                required_p,
                pair.get("creepage_worst"),
                "path",
            )
            parts.append(text)

        if not parts:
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
    return out


def _collect_l5(l5: Any) -> list[tuple[str, str, dict[str, Any], str, str]]:
    """从 L5 结果提取候选。"""
    if not isinstance(l5, dict) or l5.get("status") != "WARN":
        return []
    thresholds = l5.get("thresholds")
    if not isinstance(thresholds, dict):
        return []
    max_drop_pct = _as_finite_float(thresholds.get("max_drop_pct"))
    max_j = _as_finite_float(thresholds.get("max_current_density_a_per_mm2"))
    if (
        max_drop_pct is None
        or max_drop_pct <= 0
        or max_j is None
        or max_j <= 0
    ):
        return []

    rows = l5.get("rows")
    if not isinstance(rows, list):
        return []

    out: list[tuple[str, str, dict[str, Any], str, str]] = []
    for idx, row in enumerate(rows):
        if not isinstance(row, dict) or row.get("status") != "WARN":
            continue
        net = row.get("net")
        layer_name = row.get("layer")
        current_a = _as_finite_float(row.get("current_a"))
        nominal_v = _as_finite_float(row.get("nominal_v"))
        length_mm = _as_finite_float(row.get("length_mm"))
        min_width_mm = _as_finite_float(row.get("min_width_mm"))
        thickness_mm = _as_finite_float(row.get("thickness_mm"))
        rho_ohm_m = _as_finite_float(row.get("rho_ohm_m"))

        if (
            not isinstance(net, str)
            or not net
            or not isinstance(layer_name, str)
            or not layer_name
            or current_a is None
            or nominal_v is None
            or length_mm is None
            or min_width_mm is None
            or thickness_mm is None
            or rho_ohm_m is None
            or current_a < 0
            or nominal_v <= 0
            or length_mm < 0
            or min_width_mm < 0
            or thickness_mm <= 0
            or rho_ohm_m < 0
        ):
            continue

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
            "layer": layer_name,
            "min_width_mm": min_width_mm,
            "need_width_mm": need,
            "current_a": current_a,
            "thickness_mm": thickness_mm,
        }
        action = (
            f"将网络 {net} 第 {layer_name} 层走线最小线宽由 {min_width_mm:.3f} mm "
            f"加宽至 ≥ {need:.3f} mm（电流 {current_a:.4g} A，铜厚 {thickness_mm:g} mm；"
            f"门限：压降 ≤ {max_drop_pct:g}%、电流密度 ≤ {max_j:g} A/mm²）；"
            "改线宽可能需要重布线或扩大板框，需人工评估"
        )
        out.append(("L5", "trace_widen", target, action, f"/layers/L5/rows/{idx}"))
    return out


def build_items(layers: dict[str, Any], whitelist: list[str]) -> list[FixItem]:
    """按 L1→L5 顺序确定性生成修复候选项，不修改输入字典。"""
    if not isinstance(layers, dict):
        return []
    whitelist_set = set(whitelist) if isinstance(whitelist, (list, tuple, set)) else set()

    raw_items: list[tuple[str, str, dict[str, Any], str, str]] = []
    raw_items.extend(_collect_l1(layers.get("L1")))
    raw_items.extend(_collect_l2(layers.get("L2")))
    raw_items.extend(_collect_l3(layers.get("L3")))
    raw_items.extend(_collect_l4(layers.get("L4")))
    raw_items.extend(_collect_l5(layers.get("L5")))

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
    return result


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
        "profile": PROFILE_NAME,
        "whitelist": list(whitelist),
        "whitelist_source": source,
        "planned": [to_dict(item) for item in planned],
        "human_eco": [to_dict(item) for item in human_eco],
        "errors": list(errors),
    }
