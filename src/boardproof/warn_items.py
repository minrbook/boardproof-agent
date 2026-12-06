"""从证据包中收集所有「超门限但判灰区」的数值预警项并格式化输出。"""

from __future__ import annotations

import math
from typing import Any

from boardproof.layers import format_layer, is_layer_id


def _as_finite_float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    val = float(value)
    return val if math.isfinite(val) else None


def _join_unit(num_str: str, unit: str) -> str:
    if not unit:
        return num_str
    if unit == "%":
        return f"{num_str}%"
    return f"{num_str} {unit}"


def format_actual(item: dict[str, Any]) -> str:
    """格式化单条预警项的实际值与单位。"""
    val = _as_finite_float(item.get("actual"))
    if val is None:
        return "—"
    unit = str(item.get("unit") or "")
    layer = str(item.get("layer") or "")
    if layer == "L5" and unit in ("A/mm²", "%"):
        num_str = f"{val:.2f}"
    else:
        num_str = f"{val:.4g}"
    return _join_unit(num_str, unit)


def format_limit(item: dict[str, Any]) -> str:
    """格式化单条预警项的门限值与单位。"""
    val = _as_finite_float(item.get("limit"))
    if val is None:
        return "—"
    unit = str(item.get("unit") or "")
    layer = str(item.get("layer") or "")
    num_str = f"{val:g}" if layer == "L5" else f"{val:.4g}"
    return _join_unit(num_str, unit)


def format_ratio(item: dict[str, Any]) -> str:
    """格式化单条预警项的超限倍数（保留 1 位小数）。"""
    val = _as_finite_float(item.get("ratio"))
    if val is None:
        return "∞"
    return f"{val:.1f} 倍"


def collect(pack: dict[str, Any]) -> list[dict[str, Any]]:
    """从证据包 dict 中收集所有超门限但判灰区的数值项（L3 GRAY 与 L5 WARN）。"""
    if not isinstance(pack, dict):
        return []
    layers = pack.get("layers")
    if not isinstance(layers, dict):
        return []

    items: list[dict[str, Any]] = []

    # 1. L3 rows 中 status == "GRAY"（超降额限未超额定）
    l3_layer = layers.get("L3")
    if isinstance(l3_layer, dict) and isinstance(l3_layer.get("rows"), list):
        for row in l3_layer["rows"]:
            if not isinstance(row, dict) or row.get("status") != "GRAY":
                continue
            des = row.get("designator")
            metric = row.get("item")
            actual = _as_finite_float(row.get("stress"))
            limit = _as_finite_float(row.get("derated_limit"))
            if (
                not isinstance(des, str)
                or not des
                or not isinstance(metric, str)
                or not metric
                or actual is None
                or limit is None
            ):
                continue
            unit = str(row.get("unit") or "")
            ratio = _as_finite_float(row.get("ratio_to_derated"))
            if ratio is None and limit > 0.0:
                ratio = actual / limit
            items.append(
                {
                    "layer": "L3",
                    "target": des,
                    "metric": metric,
                    "actual": actual,
                    "unit": unit,
                    "limit": limit,
                    "limit_label": "降额限",
                    "ratio": ratio,
                }
            )

    # 2. L5 rows 中 status == "WARN"（电流密度 / 压降% 各自超限项）
    l5_layer = layers.get("L5")
    if isinstance(l5_layer, dict) and isinstance(l5_layer.get("rows"), list):
        thresholds = (
            l5_layer.get("thresholds")
            if isinstance(l5_layer.get("thresholds"), dict)
            else {}
        )
        max_j = _as_finite_float(thresholds.get("max_current_density_a_per_mm2"))
        max_drop_pct = _as_finite_float(thresholds.get("max_drop_pct"))

        for row in l5_layer["rows"]:
            if not isinstance(row, dict) or row.get("status") != "WARN":
                continue
            net = row.get("net")
            layer_num = row.get("layer")
            if (
                not isinstance(net, str)
                or not net
                or not is_layer_id(layer_num)
            ):
                continue
            target = f"网络 {net} {format_layer(layer_num)}"

            j_val = _as_finite_float(row.get("j_a_per_mm2"))
            if j_val is not None and max_j is not None and max_j > 0.0 and j_val > max_j:
                j_ratio = _as_finite_float(row.get("j_ratio"))
                if j_ratio is None:
                    j_ratio = j_val / max_j
                items.append(
                    {
                        "layer": "L5",
                        "target": target,
                        "metric": "电流密度",
                        "actual": j_val,
                        "unit": "A/mm²",
                        "limit": max_j,
                        "limit_label": "门限",
                        "ratio": j_ratio,
                    }
                )

            drop_val = _as_finite_float(row.get("drop_pct"))
            if (
                drop_val is not None
                and max_drop_pct is not None
                and max_drop_pct > 0.0
                and drop_val > max_drop_pct
            ):
                drop_ratio = _as_finite_float(row.get("drop_ratio"))
                if drop_ratio is None:
                    drop_ratio = drop_val / max_drop_pct
                items.append(
                    {
                        "layer": "L5",
                        "target": target,
                        "metric": "压降",
                        "actual": drop_val,
                        "unit": "%",
                        "limit": max_drop_pct,
                        "limit_label": "门限",
                        "ratio": drop_ratio,
                    }
                )

    return items


def format_line(item: dict[str, Any]) -> str:
    """将单条超限预警项格式化为醒目单行中文文案。"""
    layer = str(item.get("layer") or "")
    target = str(item.get("target") or "")
    metric = str(item.get("metric") or "")
    limit_label = str(item.get("limit_label") or "门限")
    actual_str = format_actual(item)
    limit_str = format_limit(item)
    ratio_val = _as_finite_float(item.get("ratio"))
    ratio_num = f"{ratio_val:.1f}" if ratio_val is not None else "∞"
    return (
        f"{layer} {target} {metric}：实际 {actual_str}，"
        f"{limit_label} {limit_str}，是{limit_label}的 {ratio_num} 倍"
    )
