"""L4 电气间隙 / 沿面爬电几何层：基于 PCB 2D 铜皮与板框几何测量异网最小间距并按案例 spec 判定。"""

from dataclasses import dataclass
import hashlib
from itertools import combinations
import math
from pathlib import Path
from typing import Any, Literal

import networkx as nx
from shapely import affinity
from shapely.geometry import LineString, MultiPolygon, Point, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import nearest_points, unary_union
from shapely.prepared import prep
import yaml

from boardproof.layers import (
    ALL_COPPER_LAYERS,
    BOARD_OUTLINE_LAYER,
    BOTTOM_COPPER_LAYER,
    INNER_COPPER_LAYERS,
    MULTI_COPPER_LAYER,
    SURFACE_COPPER_LAYERS,
    TOP_COPPER_LAYER,
    format_layer,
    is_layer_id,
)

MIL_TO_MM = 0.0254

_SURFACE_COVER_TOL_MM = 1e-9
_VISIBILITY_OFFSET_MM = 1e-3
_COMPARE_TOL_MM = 1e-9
_CLOSED_TOL_MM = 1e-6
_AREA_TIE_TOL_MM2 = 1e-6
_CIRCLE_QUAD_SEGS = 32

L4_DISCLAIMER = (
    "本层只做 2D 同层表层电气间隙与沿面爬电量测，不做 3D 空气包络求解；"
    "不内置任何安规标准数值表，阈值只来自案例 spec；"
    "RECT 焊盘圆角按直角、通孔焊盘与过孔按实心计（偏保守）"
)


@dataclass(frozen=True)
class L4Result:
    """L4 电气间隙与沿面爬电检查结果。"""

    status: Literal["PASS", "FAIL", "ERROR"]
    reasons: list[str]
    details: dict[str, Any]


@dataclass(frozen=True)
class _StrictThresholds:
    min_clearance_mm: float
    min_creepage_mm: float
    source: str


@dataclass(frozen=True)
class _PairRule:
    group_a: str
    group_b: str
    min_clearance_mm: float
    min_creepage_mm: float
    source: str
    strict: _StrictThresholds | None = None


@dataclass(frozen=True)
class _ParsedSpec:
    spec_path: str
    spec_sha256: str
    groups: dict[str, list[str]]
    net_to_group: dict[str, str]
    pairs: list[_PairRule]
    min_slot_width_mm: float | None


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _is_positive_finite(value: Any) -> bool:
    return _is_finite_number(value) and float(value) > 0.0


def _round_pt(xy: tuple[float, float]) -> list[float]:
    return [round(float(xy[0]), 4), round(float(xy[1]), 4)]


def _iter_polygons(geom: BaseGeometry) -> list[Polygon]:
    if geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    if isinstance(geom, MultiPolygon):
        return [part for part in geom.geoms if not part.is_empty]
    if hasattr(geom, "geoms"):
        polys: list[Polygon] = []
        for part in geom.geoms:
            polys.extend(_iter_polygons(part))
        return polys
    return []


def _base_details(
    *,
    spec_path: str | None = None,
    spec_sha256: str | None = None,
    groups: dict[str, list[str]] | None = None,
    pairs: list[dict[str, Any]] | None = None,
    net_pairs: list[dict[str, Any]] | None = None,
    geometry_summary: list[dict[str, Any]] | None = None,
    ignored_slots: list[dict[str, Any]] | None = None,
    note: str = "",
) -> dict[str, Any]:
    return {
        "spec_path": spec_path,
        "spec_sha256": spec_sha256,
        "groups": groups if groups is not None else {},
        "pairs": pairs if pairs is not None else [],
        "net_pairs": net_pairs if net_pairs is not None else [],
        "geometry_summary": geometry_summary if geometry_summary is not None else [],
        "ignored_slots": ignored_slots if ignored_slots is not None else [],
        "units": "mm",
        "note": note,
        "disclaimer": L4_DISCLAIMER,
    }


def _load_spec(
    spec_path: Path | None,
) -> tuple[_ParsedSpec | None, str | None, str | None, list[str]]:
    """读取并校验 acceptance_spec.yaml 的 l4 配置段。"""
    if spec_path is None:
        return None, None, None, ["[L4] 缺少验收规格文件 acceptance_spec.yaml"]

    path_obj = Path(spec_path).expanduser()
    resolved_str = str(path_obj.resolve()) if path_obj.exists() else str(path_obj)
    if not path_obj.is_file():
        return None, resolved_str, None, [f"[L4] 验收规格文件不存在：{path_obj}"]

    try:
        raw_bytes = path_obj.read_bytes()
    except OSError as exc:
        return None, resolved_str, None, [f"[L4] 读取验收规格文件失败：{exc}"]

    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    try:
        doc = yaml.safe_load(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        return None, resolved_str, sha256, [f"[L4] 解析验收规格文件失败：{exc}"]

    if not isinstance(doc, dict):
        return (
            None,
            resolved_str,
            sha256,
            ["[L4] 验收规格文件顶层必须为映射对象"],
        )

    l4_cfg = doc.get("l4")
    if not isinstance(l4_cfg, dict):
        return (
            None,
            resolved_str,
            sha256,
            ["[L4] 验收规格缺少有效的 l4 配置段"],
        )

    errors: list[str] = []

    raw_groups = l4_cfg.get("groups")
    groups: dict[str, list[str]] = {}
    net_to_group: dict[str, str] = {}
    if not isinstance(raw_groups, dict) or len(raw_groups) == 0:
        errors.append("[L4] l4.groups 必须为非空映射")
    else:
        for group_name, raw_nets in raw_groups.items():
            if not isinstance(group_name, str) or not group_name.strip():
                errors.append(f"[L4] l4.groups 包含无效的电压组名：{group_name!r}")
                continue
            if not isinstance(raw_nets, list) or len(raw_nets) == 0:
                errors.append(f"[L4] 电压组「{group_name}」的网络列表必须为非空列表")
                continue
            cleaned_nets: list[str] = []
            seen_in_group: set[str] = set()
            for net_item in raw_nets:
                if not isinstance(net_item, str) or not net_item.strip():
                    errors.append(
                        f"[L4] 电压组「{group_name}」包含无效网络名（必须为非空字符串）：{net_item!r}"
                    )
                    continue
                if net_item in seen_in_group:
                    errors.append(f"[L4] 电压组「{group_name}」包含重复网络「{net_item}」")
                    continue
                if net_item in net_to_group:
                    prev = net_to_group[net_item]
                    errors.append(
                        f"[L4] 网络「{net_item}」同时出现在多个电压组（{prev}、{group_name}）"
                    )
                    continue
                seen_in_group.add(net_item)
                net_to_group[net_item] = group_name
                cleaned_nets.append(net_item)
            groups[group_name] = cleaned_nets

    pair_rules: list[_PairRule] = []
    if "pairs" not in l4_cfg or not isinstance(l4_cfg["pairs"], list):
        errors.append("[L4] l4.pairs 缺失或不是列表")
    else:
        for idx, item in enumerate(l4_cfg["pairs"]):
            if not isinstance(item, dict):
                errors.append(f"[L4] l4.pairs[{idx}] 必须为映射对象")
                continue
            group_a = item.get("group_a")
            group_b = item.get("group_b")
            pair_ok = True
            if not isinstance(group_a, str) or group_a not in groups:
                errors.append(
                    f"[L4] l4.pairs[{idx}] 引用了未定义的电压组 group_a：{group_a!r}"
                )
                pair_ok = False
            if not isinstance(group_b, str) or group_b not in groups:
                errors.append(
                    f"[L4] l4.pairs[{idx}] 引用了未定义的电压组 group_b：{group_b!r}"
                )
                pair_ok = False
            if pair_ok and group_a == group_b:
                errors.append(
                    f"[L4] l4.pairs[{idx}] 两端不能指向同一电压组「{group_a}」"
                )
                pair_ok = False

            min_clr = item.get("min_clearance_mm")
            if not _is_positive_finite(min_clr):
                errors.append(
                    f"[L4] l4.pairs[{idx}] 缺少有效的正有限数 min_clearance_mm"
                )
                pair_ok = False

            min_crp = item.get("min_creepage_mm")
            if not _is_positive_finite(min_crp):
                errors.append(
                    f"[L4] l4.pairs[{idx}] 缺少有效的正有限数 min_creepage_mm"
                )
                pair_ok = False

            source = item.get("source")
            if not isinstance(source, str) or not source.strip():
                errors.append(f"[L4] l4.pairs[{idx}] 缺少非空字符串阈值出处 source")
                pair_ok = False

            strict_thresholds: _StrictThresholds | None = None
            if "strict" in item:
                raw_strict = item["strict"]
                if not isinstance(raw_strict, dict):
                    errors.append(f"[L4] l4.pairs[{idx}].strict 必须为映射对象")
                    pair_ok = False
                else:
                    s_ok = True
                    s_clr = raw_strict.get("min_clearance_mm")
                    if not _is_positive_finite(s_clr):
                        errors.append(
                            f"[L4] l4.pairs[{idx}].strict 缺少有效的正有限数 min_clearance_mm"
                        )
                        s_ok = False

                    s_crp = raw_strict.get("min_creepage_mm")
                    if not _is_positive_finite(s_crp):
                        errors.append(
                            f"[L4] l4.pairs[{idx}].strict 缺少有效的正有限数 min_creepage_mm"
                        )
                        s_ok = False

                    s_src = raw_strict.get("source")
                    if not isinstance(s_src, str) or not s_src.strip():
                        errors.append(
                            f"[L4] l4.pairs[{idx}].strict 缺少非空字符串阈值出处 source"
                        )
                        s_ok = False

                    if s_ok:
                        strict_thresholds = _StrictThresholds(
                            min_clearance_mm=float(s_clr),
                            min_creepage_mm=float(s_crp),
                            source=str(s_src).strip(),
                        )
                    else:
                        pair_ok = False

            if pair_ok:
                pair_rules.append(
                    _PairRule(
                        group_a=str(group_a),
                        group_b=str(group_b),
                        min_clearance_mm=float(min_clr),
                        min_creepage_mm=float(min_crp),
                        source=str(source).strip(),
                        strict=strict_thresholds,
                    )
                )

    min_slot_width_mm: float | None = None
    if "min_slot_width_mm" in l4_cfg and l4_cfg["min_slot_width_mm"] is not None:
        raw_slot_w = l4_cfg["min_slot_width_mm"]
        if not _is_positive_finite(raw_slot_w):
            errors.append("[L4] l4.min_slot_width_mm 必须为正有限数")
        else:
            min_slot_width_mm = float(raw_slot_w)

    if errors:
        return None, resolved_str, sha256, errors

    return (
        _ParsedSpec(
            spec_path=resolved_str,
            spec_sha256=sha256,
            groups=groups,
            net_to_group=net_to_group,
            pairs=pair_rules,
            min_slot_width_mm=min_slot_width_mm,
        ),
        resolved_str,
        sha256,
        [],
    )


def _normalize_net(value: Any) -> tuple[str | None, bool]:
    """规范化网络名；返回 (网络名或 None, 字段是否合法)。"""
    if value is None:
        return None, True
    if not isinstance(value, str):
        return None, False
    if not value.strip():
        return None, True
    return value, True


def _parse_outline_polyline(
    item: dict[str, Any], pcb_name: str, idx: int
) -> tuple[Polygon | None, str | None]:
    """解析 layer 11 折线为闭合多边形（mm）；未闭合返回 (None, None)，出错返回 (None, err)。"""
    poly_wrapper = item.get("polygon")
    if not isinstance(poly_wrapper, dict) or not isinstance(
        poly_wrapper.get("polygon"), list
    ):
        return (
            None,
            f"[L4] PCB「{pcb_name}」板框折线[{idx}]缺少有效的 polygon.polygon 数组",
        )
    tokens = poly_wrapper["polygon"]
    if len(tokens) < 2 or not _is_finite_number(tokens[0]) or not _is_finite_number(tokens[1]):
        return (
            None,
            f"[L4] PCB「{pcb_name}」板框折线[{idx}]起点坐标缺失或非数值",
        )

    raw_pts: list[tuple[float, float]] = [
        (float(tokens[0]) * MIL_TO_MM, float(tokens[1]) * MIL_TO_MM)
    ]
    pos = 2
    while pos < len(tokens):
        tok = tokens[pos]
        if isinstance(tok, str):
            if tok == "L":
                pos += 1
                continue
            return (
                None,
                f"[L4] PCB「{pcb_name}」板框折线[{idx}]包含暂不支持的指令「{tok}」",
            )
        if _is_finite_number(tok):
            if pos + 1 >= len(tokens) or not _is_finite_number(tokens[pos + 1]):
                return (
                    None,
                    f"[L4] PCB「{pcb_name}」板框折线[{idx}]坐标点不成对或非数值",
                )
            raw_pts.append(
                (float(tok) * MIL_TO_MM, float(tokens[pos + 1]) * MIL_TO_MM)
            )
            pos += 2
            continue
        return (
            None,
            f"[L4] PCB「{pcb_name}」板框折线[{idx}]包含无法解析的元素：{tok!r}",
        )

    # 去除连续重复点
    pts: list[tuple[float, float]] = [raw_pts[0]]
    for pt in raw_pts[1:]:
        if math.hypot(pt[0] - pts[-1][0], pt[1] - pts[-1][1]) > 1e-9:
            pts.append(pt)

    if len(pts) < 4:
        return None, None
    if math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) > _CLOSED_TOL_MM:
        return None, None

    # 强制闭合终点与起点一致，检查有效顶点数 ≥ 3
    ring = [*pts[:-1], pts[0]]
    if len(ring) - 1 < 3:
        return None, None

    polygon = Polygon(ring)
    if not polygon.is_valid or polygon.is_empty or polygon.area <= 0.0:
        return (
            None,
            f"[L4] PCB「{pcb_name}」板框折线[{idx}]闭合多边形几何无效或面积非正",
        )
    return polygon, None


def _build_pad_geometry(
    pad: dict[str, Any],
    pcb_name: str,
    idx: int,
    unsupported: dict[str, int],
) -> tuple[BaseGeometry | None, list[int], str | None, str | None]:
    """构造焊盘几何（mm），返回 (几何对象, 所在铜层列表, 网络名, 错误文本)。"""
    layer = pad.get("layer")
    if not is_layer_id(layer):
        return None, [], None, f"[L4] PCB「{pcb_name}」焊盘[{idx}]缺少有效正整数 layer"

    if layer in INNER_COPPER_LAYERS:
        unsupported["内层焊盘"] = unsupported.get("内层焊盘", 0) + 1
        return None, [], None, None

    if layer not in SURFACE_COPPER_LAYERS:
        return None, [], None, None

    special_pad = pad.get("specialPad")
    if special_pad is not None:
        if not isinstance(special_pad, list):
            return (
                None,
                [],
                None,
                f"[L4] PCB「{pcb_name}」焊盘[{idx}]的 specialPad 字段不是数组",
            )
        if len(special_pad) > 0:
            unsupported["异形焊盘(specialPad)"] = (
                unsupported.get("异形焊盘(specialPad)", 0) + 1
            )
            return None, [], None, None

    x = pad.get("x")
    y = pad.get("y")
    rotation = pad.get("rotation")
    if (
        not _is_finite_number(x)
        or not _is_finite_number(y)
        or not _is_finite_number(rotation)
    ):
        return (
            None,
            [],
            None,
            f"[L4] PCB「{pcb_name}」焊盘[{idx}]的 x/y/rotation 缺失或非数值",
        )

    net, net_ok = _normalize_net(pad.get("net"))
    if not net_ok:
        return None, [], None, f"[L4] PCB「{pcb_name}」焊盘[{idx}]的 net 字段类型无效"

    shape = pad.get("pad")
    if not isinstance(shape, list) or len(shape) == 0 or not isinstance(shape[0], str):
        return (
            None,
            [],
            None,
            f"[L4] PCB「{pcb_name}」焊盘[{idx}]缺少有效的 pad 形状数组",
        )

    shape_kind = shape[0].upper()
    if shape_kind in ("NGON", "POLYGON"):
        key = f"{shape_kind}焊盘"
        unsupported[key] = unsupported.get(key, 0) + 1
        return None, [], None, None

    if shape_kind not in ("RECT", "ELLIPSE", "OVAL"):
        key = f"未知焊盘形状({shape_kind})"
        unsupported[key] = unsupported.get(key, 0) + 1
        return None, [], None, None

    if len(shape) < 3 or not _is_positive_finite(shape[1]) or not _is_positive_finite(shape[2]):
        return (
            None,
            [],
            None,
            f"[L4] PCB「{pcb_name}」焊盘[{idx}]的 {shape_kind} 宽高缺失或非正数值",
        )
    if shape_kind == "RECT" and len(shape) >= 4 and shape[3] is not None:
        if not _is_finite_number(shape[3]) or float(shape[3]) < 0.0:
            return (
                None,
                [],
                None,
                f"[L4] PCB「{pcb_name}」焊盘[{idx}]的 RECT 圆角参数无效",
            )

    cx = float(x) * MIL_TO_MM
    cy = float(y) * MIL_TO_MM
    w_mm = float(shape[1]) * MIL_TO_MM
    h_mm = float(shape[2]) * MIL_TO_MM
    rot_deg = float(rotation)

    if shape_kind == "RECT":
        # RECT 圆角按直角矩形处理（偏保守）
        half_w = w_mm / 2.0
        half_h = h_mm / 2.0
        geom: BaseGeometry = Polygon(
            [
                (-half_w, -half_h),
                (half_w, -half_h),
                (half_w, half_h),
                (-half_w, half_h),
            ]
        )
    elif shape_kind == "ELLIPSE":
        unit = Point(0.0, 0.0).buffer(1.0, quad_segs=_CIRCLE_QUAD_SEGS)
        geom = affinity.scale(
            unit, xfact=w_mm / 2.0, yfact=h_mm / 2.0, origin=(0.0, 0.0)
        )
    else:
        # OVAL：短边为直径的跑道形
        if abs(w_mm - h_mm) <= 1e-12:
            geom = Point(0.0, 0.0).buffer(w_mm / 2.0, quad_segs=_CIRCLE_QUAD_SEGS)
        elif w_mm > h_mm:
            half_span = (w_mm - h_mm) / 2.0
            geom = LineString([(-half_span, 0.0), (half_span, 0.0)]).buffer(
                h_mm / 2.0, cap_style=1, quad_segs=_CIRCLE_QUAD_SEGS
            )
        else:
            half_span = (h_mm - w_mm) / 2.0
            geom = LineString([(0.0, -half_span), (0.0, half_span)]).buffer(
                w_mm / 2.0, cap_style=1, quad_segs=_CIRCLE_QUAD_SEGS
            )

    if rot_deg != 0.0:
        geom = affinity.rotate(geom, rot_deg, origin=(0.0, 0.0), use_radians=False)
    geom = affinity.translate(geom, xoff=cx, yoff=cy)

    target_layers = (
        [TOP_COPPER_LAYER, BOTTOM_COPPER_LAYER]
        if layer == MULTI_COPPER_LAYER
        else [layer]
    )
    return geom, target_layers, net, None


def _build_line_geometry(
    line: dict[str, Any],
    pcb_name: str,
    idx: int,
    unsupported: dict[str, int],
) -> tuple[BaseGeometry | None, list[int], str | None, str | None]:
    """构造走线几何（mm），返回 (几何对象, 所在铜层列表, 网络名, 错误文本)。"""
    layer = line.get("layer")
    if not is_layer_id(layer):
        return None, [], None, f"[L4] PCB「{pcb_name}」走线[{idx}]缺少有效正整数 layer"

    if layer in INNER_COPPER_LAYERS:
        unsupported["内层走线"] = unsupported.get("内层走线", 0) + 1
        return None, [], None, None

    if layer not in SURFACE_COPPER_LAYERS:
        return None, [], None, None

    sx = line.get("startX")
    sy = line.get("startY")
    ex = line.get("endX")
    ey = line.get("endY")
    lw = line.get("lineWidth")
    if (
        not _is_finite_number(sx)
        or not _is_finite_number(sy)
        or not _is_finite_number(ex)
        or not _is_finite_number(ey)
        or not _is_positive_finite(lw)
    ):
        return (
            None,
            [],
            None,
            f"[L4] PCB「{pcb_name}」走线[{idx}]的坐标或 lineWidth 缺失/非有效正数",
        )

    net, net_ok = _normalize_net(line.get("net"))
    if not net_ok:
        return None, [], None, f"[L4] PCB「{pcb_name}」走线[{idx}]的 net 字段类型无效"

    x1 = float(sx) * MIL_TO_MM
    y1 = float(sy) * MIL_TO_MM
    x2 = float(ex) * MIL_TO_MM
    y2 = float(ey) * MIL_TO_MM
    radius = float(lw) * MIL_TO_MM / 2.0

    if math.hypot(x2 - x1, y2 - y1) <= 1e-12:
        geom: BaseGeometry = Point(x1, y1).buffer(radius, quad_segs=_CIRCLE_QUAD_SEGS)
    else:
        geom = LineString([(x1, y1), (x2, y2)]).buffer(
            radius, cap_style=1, quad_segs=_CIRCLE_QUAD_SEGS
        )

    target_layers = (
        [TOP_COPPER_LAYER, BOTTOM_COPPER_LAYER]
        if layer == MULTI_COPPER_LAYER
        else [layer]
    )
    return geom, target_layers, net, None


def _build_via_geometry(
    via: dict[str, Any],
    pcb_name: str,
    idx: int,
    unsupported: dict[str, int],
) -> tuple[BaseGeometry | None, list[int], str | None, str | None]:
    """构造过孔几何（mm），放入层 1 与层 2。"""
    for layer_key in ("layer", "startLayer", "endLayer"):
        if layer_key in via and via[layer_key] is not None:
            lval = via[layer_key]
            if not is_layer_id(lval):
                return (
                    None,
                    [],
                    None,
                    f"[L4] PCB「{pcb_name}」过孔[{idx}]的 {layer_key} 不是有效正整数",
                )
            if lval in INNER_COPPER_LAYERS:
                unsupported["内层过孔"] = unsupported.get("内层过孔", 0) + 1
                return None, [], None, None

    for req_key in ("x", "y", "diameter", "net"):
        if req_key not in via:
            return (
                None,
                [],
                None,
                f"[L4] PCB「{pcb_name}」过孔[{idx}]缺少必需字段 {req_key}",
            )

    x = via["x"]
    y = via["y"]
    diameter = via["diameter"]
    if (
        not _is_finite_number(x)
        or not _is_finite_number(y)
        or not _is_positive_finite(diameter)
    ):
        return (
            None,
            [],
            None,
            f"[L4] PCB「{pcb_name}」过孔[{idx}]的 x/y/diameter 非有效数值",
        )

    net, net_ok = _normalize_net(via["net"])
    if not net_ok:
        return None, [], None, f"[L4] PCB「{pcb_name}」过孔[{idx}]的 net 字段类型无效"

    geom = Point(float(x) * MIL_TO_MM, float(y) * MIL_TO_MM).buffer(
        float(diameter) * MIL_TO_MM / 2.0, quad_segs=_CIRCLE_QUAD_SEGS
    )
    return geom, [TOP_COPPER_LAYER, BOTTOM_COPPER_LAYER], net, None


def _slot_min_max_dimensions(cutout: Polygon) -> tuple[float, float]:
    """计算挖槽最小外接旋转矩形的短边与长边（mm）。"""
    mrr = cutout.minimum_rotated_rectangle
    if not isinstance(mrr, Polygon) or mrr.is_empty:
        return 0.0, 0.0
    coords = list(mrr.exterior.coords)
    lengths = [
        math.hypot(coords[i + 1][0] - coords[i][0], coords[i + 1][1] - coords[i][1])
        for i in range(len(coords) - 1)
    ]
    positive_lengths = [length for length in lengths if length > 1e-12]
    if not positive_lengths:
        return 0.0, 0.0
    return min(positive_lengths), max(positive_lengths)


def _segment_covered(
    prepared_surface: Any, p1: tuple[float, float], p2: tuple[float, float]
) -> bool:
    if math.hypot(p1[0] - p2[0], p1[1] - p2[1]) <= 1e-12:
        return bool(prepared_surface.covers(Point(p1)))
    return bool(prepared_surface.covers(LineString([p1, p2])))


def _build_visibility_base(
    outline: Polygon,
    effective_cutouts: list[Polygon],
    prepared_surface: Any,
) -> tuple[list[tuple[float, float]], nx.Graph]:
    """构建板面可见性图的固定节点集与节点间边。"""
    candidates: list[tuple[float, float]] = []

    for cutout in effective_cutouts:
        expanded = cutout.buffer(_VISIBILITY_OFFSET_MM, join_style=2)
        for poly in _iter_polygons(expanded):
            for coord in list(poly.exterior.coords)[:-1]:
                candidates.append((float(coord[0]), float(coord[1])))

    shrunk_outline = outline.buffer(-_VISIBILITY_OFFSET_MM, join_style=2)
    for poly in _iter_polygons(shrunk_outline):
        for coord in list(poly.exterior.coords)[:-1]:
            candidates.append((float(coord[0]), float(coord[1])))

    # 仅保留位于有效板面内且互不重合的节点
    vis_nodes: list[tuple[float, float]] = []
    for xy in candidates:
        if not prepared_surface.covers(Point(xy)):
            continue
        if any(
            math.hypot(xy[0] - old[0], xy[1] - old[1]) <= 1e-6 for old in vis_nodes
        ):
            continue
        vis_nodes.append(xy)

    base_graph = nx.Graph()
    for idx in range(len(vis_nodes)):
        base_graph.add_node(idx)

    for i in range(len(vis_nodes)):
        pi = vis_nodes[i]
        for j in range(i + 1, len(vis_nodes)):
            pj = vis_nodes[j]
            if _segment_covered(prepared_surface, pi, pj):
                base_graph.add_edge(
                    i, j, weight=math.hypot(pi[0] - pj[0], pi[1] - pj[1])
                )

    return vis_nodes, base_graph


def _compute_creepage(
    geom_a: BaseGeometry,
    geom_b: BaseGeometry,
    clearance_mm: float,
    p_a_direct: tuple[float, float],
    p_b_direct: tuple[float, float],
    prepared_surface: Any,
    vis_nodes: list[tuple[float, float]],
    base_graph: nx.Graph,
) -> tuple[float | None, list[list[float]] | None, bool]:
    """计算同层两网络几何沿板面的最短爬电距离及路径顶点（mm）。"""
    if _segment_covered(prepared_surface, p_a_direct, p_b_direct):
        return (
            clearance_mm,
            [_round_pt(p_a_direct), _round_pt(p_b_direct)],
            False,
        )

    graph = base_graph.copy()
    graph.add_node("A")
    graph.add_node("B")

    parts_a: list[BaseGeometry] = list(_iter_polygons(geom_a)) or [geom_a]
    parts_b: list[BaseGeometry] = list(_iter_polygons(geom_b)) or [geom_b]

    a_attach: dict[int, tuple[float, float]] = {}
    b_attach: dict[int, tuple[float, float]] = {}

    for idx, node_xy in enumerate(vis_nodes):
        node_pt = Point(node_xy)

        best_a_dist: float | None = None
        best_a_pt: tuple[float, float] | None = None
        for part in parts_a:
            pa, _ = nearest_points(part, node_pt)
            pa_xy = (float(pa.x), float(pa.y))
            if _segment_covered(prepared_surface, pa_xy, node_xy):
                dist = math.hypot(pa_xy[0] - node_xy[0], pa_xy[1] - node_xy[1])
                if best_a_dist is None or dist < best_a_dist:
                    best_a_dist = dist
                    best_a_pt = pa_xy
        if best_a_dist is not None and best_a_pt is not None:
            graph.add_edge("A", idx, weight=best_a_dist)
            a_attach[idx] = best_a_pt

        best_b_dist: float | None = None
        best_b_pt: tuple[float, float] | None = None
        for part in parts_b:
            pb, _ = nearest_points(part, node_pt)
            pb_xy = (float(pb.x), float(pb.y))
            if _segment_covered(prepared_surface, node_xy, pb_xy):
                dist = math.hypot(pb_xy[0] - node_xy[0], pb_xy[1] - node_xy[1])
                if best_b_dist is None or dist < best_b_dist:
                    best_b_dist = dist
                    best_b_pt = pb_xy
        if best_b_dist is not None and best_b_pt is not None:
            graph.add_edge(idx, "B", weight=best_b_dist)
            b_attach[idx] = best_b_pt

    # 另加 A -> B 直连边（多岛网络中可能存在另一组互见的铜皮分块）
    best_ab_dist: float | None = None
    best_ab_pts: tuple[tuple[float, float], tuple[float, float]] | None = None
    for part_a in parts_a:
        for part_b in parts_b:
            pa, pb = nearest_points(part_a, part_b)
            pa_xy = (float(pa.x), float(pa.y))
            pb_xy = (float(pb.x), float(pb.y))
            if _segment_covered(prepared_surface, pa_xy, pb_xy):
                dist = math.hypot(pa_xy[0] - pb_xy[0], pa_xy[1] - pb_xy[1])
                if best_ab_dist is None or dist < best_ab_dist:
                    best_ab_dist = dist
                    best_ab_pts = (pa_xy, pb_xy)
    if best_ab_dist is not None and best_ab_pts is not None:
        graph.add_edge("A", "B", weight=best_ab_dist)

    try:
        length = float(nx.shortest_path_length(graph, "A", "B", weight="weight"))
        node_path = nx.shortest_path(graph, "A", "B", weight="weight")
    except (nx.NetworkXNoPath, nx.NodeNotFound):
        return None, None, True

    if len(node_path) == 2 and best_ab_pts is not None:
        coords = [_round_pt(best_ab_pts[0]), _round_pt(best_ab_pts[1])]
    else:
        first_node = int(node_path[1])
        last_node = int(node_path[-2])
        coords = [_round_pt(a_attach[first_node])]
        for mid in node_path[1:-1]:
            coords.append(_round_pt(vis_nodes[int(mid)]))
        coords.append(_round_pt(b_attach[last_node]))

    return length, coords, False


def _extract_primitive_list(
    pcb: dict[str, Any], key: str, pcb_name: str, errors: list[str]
) -> list[Any]:
    if key not in pcb:
        return []
    val = pcb[key]
    if not isinstance(val, list):
        errors.append(f"[L4] PCB「{pcb_name}」的 {key} 字段不是列表")
        return []
    return val


def run(
    pcb_geometry: list | None,
    spec_path: Path | None,
    geometry_errors: list[str] | None = None,
    *,
    strict: bool = False,
) -> L4Result:
    """执行 L4 电气间隙 / 沿面爬电几何量测与 spec 阈值判定。"""
    spec, spec_path_str, spec_sha256, spec_errors = _load_spec(spec_path)
    pre_errors: list[str] = list(spec_errors)

    if geometry_errors is not None:
        if not isinstance(geometry_errors, list):
            pre_errors.append("[L4] geometry_errors 字段不是列表")
        else:
            for err in geometry_errors:
                if err:
                    pre_errors.append(f"[L4] 采集 PCB 几何失败：{err}")

    if pcb_geometry is None or not isinstance(pcb_geometry, list) or len(pcb_geometry) == 0:
        pre_errors.append("[L4] 读不到 PCB 几何（pcb_geometry 为空）")

    if pre_errors or spec is None:
        return L4Result(
            status="ERROR",
            reasons=pre_errors,
            details=_base_details(
                spec_path=spec_path_str,
                spec_sha256=spec_sha256,
                groups=spec.groups if spec else {},
                note="L4 检查因输入或规格配置错误未能完成",
            ),
        )

    assert isinstance(pcb_geometry, list)
    errors: list[str] = []
    parsed_pcbs: list[dict[str, Any]] = []
    geometry_summary: list[dict[str, Any]] = []
    all_ignored_slots: list[dict[str, Any]] = []
    all_pcb_nets: set[str] = set()

    # 1. 逐板校验图元、解析板框与挖槽、构造每层各网络铜皮几何
    for pcb_idx, pcb in enumerate(pcb_geometry):
        if not isinstance(pcb, dict):
            errors.append(f"[L4] pcb_geometry[{pcb_idx}] 不是有效对象")
            continue

        pcb_name = str(pcb.get("name") or f"PCB#{pcb_idx + 1}")
        pcb_errors_before = len(errors)

        pads = _extract_primitive_list(pcb, "pads", pcb_name, errors)
        lines = _extract_primitive_list(pcb, "lines", pcb_name, errors)
        vias = _extract_primitive_list(pcb, "vias", pcb_name, errors)
        arcs = _extract_primitive_list(pcb, "arcs", pcb_name, errors)
        polylines = _extract_primitive_list(pcb, "polylines", pcb_name, errors)
        fills = _extract_primitive_list(pcb, "fills", pcb_name, errors)
        pours = _extract_primitive_list(pcb, "pours", pcb_name, errors)
        poureds = _extract_primitive_list(pcb, "poureds", pcb_name, errors)
        regions = _extract_primitive_list(pcb, "regions", pcb_name, errors)

        unsupported_counts: dict[str, int] = {}

        # 检查暂不支持的铜层图元：arcs / fills / pours / poureds
        for label, items in (
            ("arc", arcs),
            ("fill", fills),
            ("pour", pours),
            ("poured", poureds),
        ):
            for idx, item in enumerate(items):
                if not isinstance(item, dict):
                    errors.append(f"[L4] PCB「{pcb_name}」{label}[{idx}] 不是有效对象")
                    continue
                layer = item.get("layer")
                if not is_layer_id(layer):
                    errors.append(
                        f"[L4] PCB「{pcb_name}」{label}[{idx}] 缺少有效正整数 layer"
                    )
                    continue
                if layer in ALL_COPPER_LAYERS:
                    unsupported_counts[label] = unsupported_counts.get(label, 0) + 1

        # 检查 polylines：铜层折线暂不支持，layer 11 解析板框与挖槽
        outline_candidates: list[Polygon] = []
        for idx, item in enumerate(polylines):
            if not isinstance(item, dict):
                errors.append(f"[L4] PCB「{pcb_name}」polyline[{idx}] 不是有效对象")
                continue
            layer = item.get("layer")
            if not is_layer_id(layer):
                errors.append(
                    f"[L4] PCB「{pcb_name}」polyline[{idx}] 缺少有效正整数 layer"
                )
                continue
            if layer in ALL_COPPER_LAYERS:
                unsupported_counts["polyline"] = unsupported_counts.get("polyline", 0) + 1
                continue
            if layer == BOARD_OUTLINE_LAYER:
                poly, poly_err = _parse_outline_polyline(item, pcb_name, idx)
                if poly_err is not None:
                    errors.append(poly_err)
                elif poly is not None:
                    outline_candidates.append(poly)

        # 解析焊盘、走线、过孔
        layer_net_geoms: dict[int, dict[str, list[BaseGeometry]]] = {
            TOP_COPPER_LAYER: {},
            BOTTOM_COPPER_LAYER: {},
        }
        unnetted_copper_count = 0

        for idx, pad in enumerate(pads):
            if not isinstance(pad, dict):
                errors.append(f"[L4] PCB「{pcb_name}」焊盘[{idx}] 不是有效对象")
                continue
            geom, target_layers, net, err = _build_pad_geometry(
                pad, pcb_name, idx, unsupported_counts
            )
            if err is not None:
                errors.append(err)
                continue
            if geom is None:
                continue
            if net is None:
                unnetted_copper_count += 1
                continue
            all_pcb_nets.add(net)
            for lyr in target_layers:
                layer_net_geoms[lyr].setdefault(net, []).append(geom)

        for idx, line in enumerate(lines):
            if not isinstance(line, dict):
                errors.append(f"[L4] PCB「{pcb_name}」走线[{idx}] 不是有效对象")
                continue
            geom, target_layers, net, err = _build_line_geometry(
                line, pcb_name, idx, unsupported_counts
            )
            if err is not None:
                errors.append(err)
                continue
            if geom is None:
                continue
            if net is None:
                unnetted_copper_count += 1
                continue
            all_pcb_nets.add(net)
            for lyr in target_layers:
                layer_net_geoms[lyr].setdefault(net, []).append(geom)

        for idx, via in enumerate(vias):
            if not isinstance(via, dict):
                errors.append(f"[L4] PCB「{pcb_name}」过孔[{idx}] 不是有效对象")
                continue
            geom, target_layers, net, err = _build_via_geometry(
                via, pcb_name, idx, unsupported_counts
            )
            if err is not None:
                errors.append(err)
                continue
            if geom is None:
                continue
            if net is None:
                unnetted_copper_count += 1
                continue
            all_pcb_nets.add(net)
            for lyr in target_layers:
                layer_net_geoms[lyr].setdefault(net, []).append(geom)

        if unsupported_counts:
            summary_text = "、".join(
                f"{kind}×{count}" for kind, count in unsupported_counts.items()
            )
            errors.append(
                f"[L4] PCB「{pcb_name}」存在暂不支持的铜层图元：{summary_text}"
            )

        # 确定板框外框与内部挖槽
        outline: Polygon | None = None
        cutouts: list[Polygon] = []
        if len(outline_candidates) == 0:
            errors.append(f"[L4] PCB「{pcb_name}」缺少闭合的 layer 11 板框外框（点数需 ≥3）")
        else:
            sorted_polys = sorted(
                outline_candidates, key=lambda p: p.area, reverse=True
            )
            if (
                len(sorted_polys) >= 2
                and abs(sorted_polys[0].area - sorted_polys[1].area) <= _AREA_TIE_TOL_MM2
            ):
                errors.append(
                    f"[L4] PCB「{pcb_name}」存在多个面积相同的最大 layer 11 闭合折线，无法唯一确定外框"
                )
            else:
                outline = sorted_polys[0]
                outline_cov = outline.buffer(_CLOSED_TOL_MM)
                for candidate in sorted_polys[1:]:
                    if outline_cov.covers(candidate):
                        cutouts.append(candidate)

        effective_cutouts: list[Polygon] = []
        pcb_ignored_slots: list[dict[str, Any]] = []
        if cutouts:
            if spec.min_slot_width_mm is None:
                errors.append(
                    f"[L4] PCB「{pcb_name}」存在 {len(cutouts)} 处板框挖槽，但 spec 未配置 l4.min_slot_width_mm"
                )
            else:
                for slot_idx, slot in enumerate(cutouts):
                    short_side, long_side = _slot_min_max_dimensions(slot)
                    if short_side + _COMPARE_TOL_MM >= spec.min_slot_width_mm:
                        effective_cutouts.append(slot)
                    else:
                        ignored_info = {
                            "pcb": pcb_name,
                            "slot_index": slot_idx,
                            "min_width_mm": round(short_side, 4),
                            "length_mm": round(long_side, 4),
                            "area_mm2": round(float(slot.area), 4),
                            "min_slot_width_mm": spec.min_slot_width_mm,
                        }
                        pcb_ignored_slots.append(ignored_info)
                        all_ignored_slots.append(ignored_info)

        outline_size: dict[str, float] | None = None
        if outline is not None:
            min_x, min_y, max_x, max_y = outline.bounds
            outline_size = {
                "width": round(max_x - min_x, 4),
                "height": round(max_y - min_y, 4),
            }

        geometry_summary.append(
            {
                "pcb": pcb_name,
                "uuid": pcb.get("uuid"),
                "primitive_counts": {
                    "pads": len(pads),
                    "lines": len(lines),
                    "vias": len(vias),
                    "arcs": len(arcs),
                    "polylines": len(polylines),
                    "fills": len(fills),
                    "pours": len(pours),
                    "poureds": len(poureds),
                    "regions": len(regions),
                },
                "unnetted_copper_count": unnetted_copper_count,
                "outline_size_mm": outline_size,
                "cutout_count": len(cutouts),
                "effective_cutout_count": len(effective_cutouts),
                "ignored_slots": pcb_ignored_slots,
            }
        )

        if len(errors) == pcb_errors_before and outline is not None:
            parsed_pcbs.append(
                {
                    "name": pcb_name,
                    "outline": outline,
                    "effective_cutouts": effective_cutouts,
                    "layer_net_geoms": layer_net_geoms,
                }
            )

    # 2. 校验 PCB 实际网络与 spec 电压组网络双向完整覆盖
    if not errors:
        for net in sorted(all_pcb_nets):
            if net not in spec.net_to_group:
                errors.append(f"[L4] 网络 {net} 未归入任何电压组")
        for net in sorted(spec.net_to_group.keys()):
            if net not in all_pcb_nets:
                errors.append(f"[L4] spec 网络 {net} 在 PCB 中不存在")

    if errors:
        return L4Result(
            status="ERROR",
            reasons=errors,
            details=_base_details(
                spec_path=spec.spec_path,
                spec_sha256=spec.spec_sha256,
                groups=spec.groups,
                geometry_summary=geometry_summary,
                ignored_slots=all_ignored_slots,
                note="L4 检查因几何或网络归组错误未能完成",
            ),
        )

    # 3. 逐板、逐层、逐异网对测量电气间隙与沿面爬电距离
    net_pairs: list[dict[str, Any]] = []
    # 保存精确浮点值用于阈值判定，避免展示舍入影响边界判定
    raw_metrics: list[tuple[float, float | None]] = []

    for pcb_info in parsed_pcbs:
        pcb_name = pcb_info["name"]
        outline: Polygon = pcb_info["outline"]
        effective_cutouts: list[Polygon] = pcb_info["effective_cutouts"]
        layer_net_geoms: dict[int, dict[str, list[BaseGeometry]]] = pcb_info[
            "layer_net_geoms"
        ]

        if effective_cutouts:
            surface: BaseGeometry = outline.difference(unary_union(effective_cutouts))
        else:
            surface = outline
        prepared_surface = prep(surface.buffer(_SURFACE_COVER_TOL_MM))

        vis_nodes: list[tuple[float, float]] | None = None
        base_graph: nx.Graph | None = None

        for layer in (TOP_COPPER_LAYER, BOTTOM_COPPER_LAYER):
            nets_map = layer_net_geoms[layer]
            unioned: dict[str, BaseGeometry] = {
                net: unary_union(geoms) for net, geoms in nets_map.items() if geoms
            }
            sorted_nets = sorted(unioned.keys())

            for net_a, net_b in combinations(sorted_nets, 2):
                geom_a = unioned[net_a]
                geom_b = unioned[net_b]

                clearance_val = float(geom_a.distance(geom_b))
                pa_pt, pb_pt = nearest_points(geom_a, geom_b)
                pa_xy = (float(pa_pt.x), float(pa_pt.y))
                pb_xy = (float(pb_pt.x), float(pb_pt.y))

                if _segment_covered(prepared_surface, pa_xy, pb_xy):
                    creepage_val: float | None = clearance_val
                    creepage_path: list[list[float]] | None = [
                        _round_pt(pa_xy),
                        _round_pt(pb_xy),
                    ]
                    isolated = False
                else:
                    if vis_nodes is None or base_graph is None:
                        vis_nodes, base_graph = _build_visibility_base(
                            outline, effective_cutouts, prepared_surface
                        )
                    creepage_val, creepage_path, isolated = _compute_creepage(
                        geom_a=geom_a,
                        geom_b=geom_b,
                        clearance_mm=clearance_val,
                        p_a_direct=pa_xy,
                        p_b_direct=pb_xy,
                        prepared_surface=prepared_surface,
                        vis_nodes=vis_nodes,
                        base_graph=base_graph,
                    )

                clr_display = round(clearance_val, 6)
                crp_display = (
                    clr_display
                    if (creepage_val is not None and creepage_val == clearance_val)
                    else (round(creepage_val, 6) if creepage_val is not None else None)
                )

                net_pairs.append(
                    {
                        "pcb": pcb_name,
                        "layer": layer,
                        "net_a": net_a,
                        "net_b": net_b,
                        "group_a": spec.net_to_group[net_a],
                        "group_b": spec.net_to_group[net_b],
                        "clearance_mm": clr_display,
                        "clearance_points": [_round_pt(pa_xy), _round_pt(pb_xy)],
                        "creepage_mm": crp_display,
                        "creepage_path": creepage_path,
                        "isolated": isolated,
                    }
                )
                raw_metrics.append((clearance_val, creepage_val))

    # 4. 按 spec 隔离对规则判定 PASS / FAIL
    fail_reasons: list[str] = []
    pair_summaries: list[dict[str, Any]] = []
    has_no_same_layer = False

    for rule in spec.pairs:
        strict_fallback = False
        if strict:
            if rule.strict is not None:
                req_clearance = rule.strict.min_clearance_mm
                req_creepage = rule.strict.min_creepage_mm
                req_source = rule.strict.source
            else:
                req_clearance = rule.min_clearance_mm
                req_creepage = rule.min_creepage_mm
                req_source = rule.source
                strict_fallback = True
        else:
            req_clearance = rule.min_clearance_mm
            req_creepage = rule.min_creepage_mm
            req_source = rule.source

        matched: list[tuple[dict[str, Any], float, float | None]] = []
        for row, (clr_raw, crp_raw) in zip(net_pairs, raw_metrics):
            ga = row["group_a"]
            gb = row["group_b"]
            if (ga == rule.group_a and gb == rule.group_b) or (
                ga == rule.group_b and gb == rule.group_a
            ):
                matched.append((row, clr_raw, crp_raw))

        if not matched:
            has_no_same_layer = True
            no_copper_note = "该组对两侧在同层无共面铜皮，按无同层铜满足处理"
            if strict_fallback:
                no_copper_note = f"{no_copper_note}；严格门限未给，沿用基础门限"
            pair_summaries.append(
                {
                    "group_a": rule.group_a,
                    "group_b": rule.group_b,
                    "min_clearance_mm": req_clearance,
                    "min_creepage_mm": req_creepage,
                    "source": req_source,
                    "measured_min_clearance_mm": None,
                    "clearance_worst": None,
                    "measured_min_creepage_mm": None,
                    "creepage_worst": None,
                    "all_isolated": False,
                    "no_same_layer_copper": True,
                    "status": "PASS",
                    "note": no_copper_note,
                }
            )
            continue

        worst_clr_row, worst_clr_val, _ = min(matched, key=lambda item: item[1])
        creepage_candidates = [item for item in matched if item[2] is not None]
        if creepage_candidates:
            worst_crp_row, _, worst_crp_val = min(
                creepage_candidates,
                key=lambda item: float(item[2]),  # type: ignore[arg-type]
            )
            all_isolated = False
        else:
            worst_crp_row = None
            worst_crp_val = None
            all_isolated = True

        pair_failed = False
        if worst_clr_val + _COMPARE_TOL_MM < req_clearance:
            pair_failed = True
            p1, p2 = worst_clr_row["clearance_points"]
            fail_reasons.append(
                f"[L4] 组 {rule.group_a}–{rule.group_b} 电气间隙 "
                f"{worst_clr_val:.3f} mm 低于 spec 要求 {req_clearance:.3f} mm"
                f"（网络 {worst_clr_row['net_a']}–{worst_clr_row['net_b']}，"
                f"{format_layer(worst_clr_row['layer'])}，"
                f"坐标 ({p1[0]:.4f},{p1[1]:.4f})->({p2[0]:.4f},{p2[1]:.4f})）"
            )

        if (
            worst_crp_val is not None
            and worst_crp_row is not None
            and worst_crp_val + _COMPARE_TOL_MM < req_creepage
        ):
            pair_failed = True
            path = worst_crp_row["creepage_path"]
            q1 = path[0]
            q2 = path[-1]
            fail_reasons.append(
                f"[L4] 组 {rule.group_a}–{rule.group_b} 沿面爬电 "
                f"{worst_crp_val:.3f} mm 低于 spec 要求 {req_creepage:.3f} mm"
                f"（网络 {worst_crp_row['net_a']}–{worst_crp_row['net_b']}，"
                f"{format_layer(worst_crp_row['layer'])}，"
                f"坐标 ({q1[0]:.4f},{q1[1]:.4f})->({q2[0]:.4f},{q2[1]:.4f})）"
            )

        note_parts: list[str] = []
        if all_isolated:
            note_parts.append(
                "该组对两侧沿板面完全不连通（被有效挖槽隔断），沿面爬电视为满足"
            )
        if strict_fallback:
            note_parts.append("严格门限未给，沿用基础门限")
        pair_note = "；".join(note_parts)

        pair_summaries.append(
            {
                "group_a": rule.group_a,
                "group_b": rule.group_b,
                "min_clearance_mm": req_clearance,
                "min_creepage_mm": req_creepage,
                "source": req_source,
                "measured_min_clearance_mm": worst_clr_row["clearance_mm"],
                "clearance_worst": {
                    "pcb": worst_clr_row["pcb"],
                    "layer": worst_clr_row["layer"],
                    "net_a": worst_clr_row["net_a"],
                    "net_b": worst_clr_row["net_b"],
                    "points": worst_clr_row["clearance_points"],
                },
                "measured_min_creepage_mm": (
                    worst_crp_row["creepage_mm"] if worst_crp_row is not None else None
                ),
                "creepage_worst": (
                    {
                        "pcb": worst_crp_row["pcb"],
                        "layer": worst_crp_row["layer"],
                        "net_a": worst_crp_row["net_a"],
                        "net_b": worst_crp_row["net_b"],
                        "path": worst_crp_row["creepage_path"],
                    }
                    if worst_crp_row is not None
                    else None
                ),
                "all_isolated": all_isolated,
                "no_same_layer_copper": False,
                "status": "FAIL" if pair_failed else "PASS",
                "note": pair_note,
            }
        )

    if fail_reasons:
        status: Literal["PASS", "FAIL", "ERROR"] = "FAIL"
        note = "存在隔离对未满足 spec 阈值"
    else:
        status = "PASS"
        if len(spec.groups) == 1:
            note = "仅一个电压组，无需隔离对"
        elif len(spec.pairs) == 0:
            note = "spec 显式声明无隔离对"
        elif has_no_same_layer:
            note = "全部隔离对满足 spec 阈值（部分隔离对无同层铜皮）"
        else:
            note = "全部隔离对满足 spec 阈值"

    return L4Result(
        status=status,
        reasons=fail_reasons,
        details=_base_details(
            spec_path=spec.spec_path,
            spec_sha256=spec.spec_sha256,
            groups=spec.groups,
            pairs=pair_summaries,
            net_pairs=net_pairs,
            geometry_summary=geometry_summary,
            ignored_slots=all_ignored_slots,
            note=note,
        ),
    )
