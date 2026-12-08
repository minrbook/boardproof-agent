"""L5 走线 I²R 直流物理估算：按 spec 网络与铜厚配置、profile 环境温度与预警门限估算各铜层走线压降与电流密度。"""

from dataclasses import dataclass
import hashlib
import math
from pathlib import Path
from typing import Any, Literal

import yaml

from boardproof import l3
from boardproof.layers import COPPER_LAYERS, format_layer, is_layer_id

MIL_TO_MM: float = 0.0254

# 退火铜 20°C 直流电阻率与温度系数
# 出处：NBS Handbook 100《Copper Wire Tables》(1966)，https://nvlpubs.nist.gov/nistpubs/Legacy/hb/nbshandbook100.pdf
COPPER_RHO20_OHM_M: float = 1.7241e-8
COPPER_ALPHA_PER_C: float = 0.00393
COPPER_CONSTANTS_SOURCE: str = (
    "NBS Handbook 100《Copper Wire Tables》(1966)，"
    "https://nvlpubs.nist.gov/nistpubs/Legacy/hb/nbshandbook100.pdf"
)

# 暂不支持的铜层图元字段
UNSUPPORTED_PRIMITIVE_KEYS: tuple[str, ...] = (
    "arcs",
    "polylines",
    "fills",
    "pours",
    "poureds",
    "regions",
)

L5_NOTE: str = (
    "仅为简单直流物理估算，未考虑铺铜散热、过孔热阻与环境对流，不可等同于 PCB 热仿真；"
    "等效长度为同网络同层线段累加、忽略覆铜，是偏保守的上限"
)


@dataclass(frozen=True)
class L5Result:
    status: Literal["PASS", "WARN", "ERROR"]
    reasons: list[str]
    conditionals: list[str]
    details: dict[str, Any]


def _is_finite_number(value: Any) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except OverflowError:
        return False


def _is_finite_positive(value: Any) -> bool:
    return _is_finite_number(value) and float(value) > 0.0


def _load_yaml_dict(
    file_path: Path, label: str
) -> tuple[dict[str, Any] | None, str | None, str | None]:
    """读取并解析 YAML 映射文件，返回 (doc, sha256, error_msg)。"""
    if not file_path.is_file():
        return None, None, f"[L5] {label}文件不存在：{file_path}"
    try:
        raw_bytes = file_path.read_bytes()
    except OSError as exc:
        return None, None, f"[L5] 无法读取{label}文件（{file_path}）：{exc}"

    digest = hashlib.sha256(raw_bytes).hexdigest()
    try:
        text = raw_bytes.decode("utf-8")
        doc = yaml.safe_load(text)
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        return None, digest, f"[L5] 解析{label} YAML 失败（{file_path}）：{exc}"

    if not isinstance(doc, dict):
        return None, digest, f"[L5] {label}文件根节点必须为映射：{file_path}"
    return doc, digest, None


def _parse_profile(
    profile_doc: dict[str, Any],
) -> tuple[dict[str, Any] | None, list[str]]:
    """校验并提取 profile 中的环境温度与 L5 预警门限。"""
    errors: list[str] = []

    ambient_cfg = profile_doc.get("ambient_c")
    ambient_val: float | None = None
    if not isinstance(ambient_cfg, dict) or "value" not in ambient_cfg:
        errors.append("[L5] profile 缺少 ambient_c.value")
    elif not _is_finite_number(ambient_cfg["value"]):
        errors.append(
            f"[L5] profile ambient_c.value 必须为有限数值：{ambient_cfg['value']!r}"
        )
    else:
        ambient_val = float(ambient_cfg["value"])
        if 1.0 + COPPER_ALPHA_PER_C * (ambient_val - 20.0) <= 0.0:
            errors.append(f"[L5] profile ambient_c.value 超出物理有效范围：{ambient_val}")

    l5_cfg = profile_doc.get("l5")
    max_drop_pct: float | None = None
    max_current_density: float | None = None
    drop_source: Any = None
    j_source: Any = None

    if not isinstance(l5_cfg, dict):
        errors.append("[L5] profile 缺少 l5 段")
    else:
        drop_cfg = l5_cfg.get("max_drop_pct")
        if not isinstance(drop_cfg, dict) or "value" not in drop_cfg:
            errors.append("[L5] profile 缺少 l5.max_drop_pct.value")
        elif not _is_finite_positive(drop_cfg["value"]):
            errors.append(
                f"[L5] profile l5.max_drop_pct.value 必须为有限正数：{drop_cfg['value']!r}"
            )
        else:
            max_drop_pct = float(drop_cfg["value"])
            drop_source = drop_cfg.get("source")

        j_cfg = l5_cfg.get("max_current_density_a_per_mm2")
        if not isinstance(j_cfg, dict) or "value" not in j_cfg:
            errors.append("[L5] profile 缺少 l5.max_current_density_a_per_mm2.value")
        elif not _is_finite_positive(j_cfg["value"]):
            errors.append(
                "[L5] profile l5.max_current_density_a_per_mm2.value 必须为有限正数："
                f"{j_cfg['value']!r}"
            )
        else:
            max_current_density = float(j_cfg["value"])
            j_source = j_cfg.get("source")

    if errors:
        return None, errors

    return (
        {
            "ambient_c": ambient_val,
            "max_drop_pct": max_drop_pct,
            "max_current_density_a_per_mm2": max_current_density,
            "thresholds_source": {
                "max_drop_pct": drop_source,
                "max_current_density_a_per_mm2": j_source,
            },
        },
        [],
    )


def _parse_spec(
    spec_doc: dict[str, Any],
) -> tuple[dict[str, Any] | None, list[str]]:
    """校验并提取 spec.l5 中的铜厚配置与待估算网络列表。"""
    errors: list[str] = []
    l5_spec = spec_doc.get("l5")
    if not isinstance(l5_spec, dict):
        return None, ["[L5] acceptance_spec 缺少 l5 段"]

    raw_thickness = l5_spec.get("copper_thickness_mm")
    copper_thickness_mm: dict[int, float] = {}
    if not isinstance(raw_thickness, dict) or not raw_thickness:
        errors.append("[L5] spec.l5 缺少或非法的 copper_thickness_mm 映射")
    else:
        for layer_key, thickness_val in raw_thickness.items():
            if not is_layer_id(layer_key):
                errors.append(
                    f"[L5] spec.l5.copper_thickness_mm 层号键必须为正整数：{layer_key!r}"
                )
                continue
            if not _is_finite_positive(thickness_val):
                errors.append(
                    f"[L5] spec.l5.copper_thickness_mm {format_layer(layer_key)} 铜厚必须为有限正数："
                    f"{thickness_val!r}"
                )
                continue
            copper_thickness_mm[layer_key] = float(thickness_val)

    raw_nets = l5_spec.get("nets")
    parsed_nets: list[dict[str, Any]] = []
    seen_nets: set[str] = set()
    if not isinstance(raw_nets, list) or not raw_nets:
        errors.append("[L5] spec.l5 缺少或为空的 nets 列表")
    else:
        for idx, item in enumerate(raw_nets):
            if not isinstance(item, dict):
                errors.append(f"[L5] spec.l5.nets[{idx}] 必须为映射")
                continue

            net_name = item.get("net")
            if not isinstance(net_name, str) or not net_name.strip():
                errors.append(f"[L5] spec.l5.nets[{idx}] 缺少非空字符串字段 net")
                continue

            if net_name in seen_nets:
                errors.append(f"[L5] spec.l5.nets 存在重名网络：「{net_name}」")
                continue
            seen_nets.add(net_name)

            current_a = item.get("current_a")
            if not _is_finite_positive(current_a):
                errors.append(
                    f"[L5] 网络「{net_name}」的 current_a 必须为有限正数：{current_a!r}"
                )
                continue

            nominal_v = item.get("nominal_v")
            if not _is_finite_positive(nominal_v):
                errors.append(
                    f"[L5] 网络「{net_name}」的 nominal_v 必须为有限正数：{nominal_v!r}"
                )
                continue

            basis = item.get("basis")
            if not isinstance(basis, str) or not basis.strip():
                errors.append(f"[L5] 网络「{net_name}」缺少非空字符串字段 basis")
                continue

            parsed_nets.append(
                {
                    "net": net_name,
                    "current_a": float(current_a),
                    "nominal_v": float(nominal_v),
                    "basis": basis,
                }
            )

    if errors:
        return None, errors

    return (
        {
            "copper_thickness_mm": copper_thickness_mm,
            "copper_thickness_source": l5_spec.get("copper_thickness_source"),
            "nets": parsed_nets,
        },
        [],
    )


def _base_details(
    *,
    spec_path: Path | None,
    spec_sha256: str | None,
    profile_path: Path | None,
    profile_sha256: str | None,
    ambient_c: float | None = None,
    thresholds: dict[str, Any] | None = None,
    copper_thickness_mm: dict[int, float] | None = None,
    rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "spec_path": str(spec_path) if spec_path is not None else None,
        "spec_sha256": spec_sha256,
        "profile_path": str(profile_path) if profile_path is not None else None,
        "profile_sha256": profile_sha256,
        "ambient_c": ambient_c,
        "constants": {
            "rho20_ohm_m": COPPER_RHO20_OHM_M,
            "alpha_per_c": COPPER_ALPHA_PER_C,
            "source": COPPER_CONSTANTS_SOURCE,
        },
        "thresholds": thresholds,
        "copper_thickness_mm": (
            dict(copper_thickness_mm) if copper_thickness_mm is not None else {}
        ),
        "note": L5_NOTE,
        "rows": rows if rows is not None else [],
    }


def run(
    pcb_geometry: list | None,
    spec_path: Path | None,
    geometry_errors: list[str] | None = None,
    profile_path: Path | l3.ResolvedProfile | None = None,
) -> L5Result:
    """执行 L5 走线 I²R 直流物理估算，返回 L5Result（PASS / WARN / ERROR，不产出 FAIL）。"""
    errors: list[str] = []

    resolved_spec_path: Path | None = (
        Path(spec_path).expanduser().resolve() if spec_path is not None else None
    )
    spec_sha256: str | None = None
    spec_parsed: dict[str, Any] | None = None

    resolved_profile_path: Path | None = None
    profile_sha256: str | None = None
    profile_parsed: dict[str, Any] | None = None

    # 1. 解析 profile
    profile_resolve_err: str | None = None
    if isinstance(profile_path, l3.ResolvedProfile):
        resolved_profile_path = profile_path.path
        profile_sha256 = profile_path.sha256
        if profile_path.error is not None or resolved_profile_path is None:
            profile_resolve_err = profile_path.error or f"无效的 profile：{profile_path.raw}"
            errors.append(f"[L5] {profile_resolve_err}")
    else:
        try:
            resolved_profile_path = (
                Path(profile_path).expanduser().resolve()
                if profile_path is not None
                else Path(l3.profile_path(l3.DEFAULT_PROFILE)).expanduser().resolve()
            )
        except Exception as exc:
            errors.append(f"[L5] 无法定位默认 profile：{exc}")

    if profile_resolve_err is None and resolved_profile_path is not None:
        profile_doc, profile_sha256, prof_load_err = _load_yaml_dict(
            resolved_profile_path, "profile"
        )
        if prof_load_err is not None:
            errors.append(prof_load_err)
        elif profile_doc is not None:
            profile_parsed, prof_parse_errs = _parse_profile(profile_doc)
            errors.extend(prof_parse_errs)

    # 2. 解析 spec
    if resolved_spec_path is None:
        errors.append("[L5] 缺少验收规格文件（acceptance_spec.yaml）")
    else:
        spec_doc, spec_sha256, spec_load_err = _load_yaml_dict(
            resolved_spec_path, "验收规格"
        )
        if spec_load_err is not None:
            errors.append(spec_load_err)
        elif spec_doc is not None:
            spec_parsed, spec_parse_errs = _parse_spec(spec_doc)
            errors.extend(spec_parse_errs)

    # 3. 检查几何采集错误与 PCB 数量
    if geometry_errors is not None:
        if not isinstance(geometry_errors, list):
            errors.append("[L5] geometry_errors 必须为列表")
        elif geometry_errors:
            joined = "；".join(str(item) for item in geometry_errors)
            errors.append(f"[L5] PCB 几何采集存在错误：{joined}")

    pcb: dict[str, Any] | None = None
    if not isinstance(pcb_geometry, list) or len(pcb_geometry) == 0:
        errors.append("[L5] 缺少 PCB 几何数据（pcb_geometry 为空）")
    elif len(pcb_geometry) != 1:
        errors.append(
            f"[L5] 仅支持单块 PCB 估算，当前 pcb_geometry 包含 {len(pcb_geometry)} 块 PCB"
        )
    elif not isinstance(pcb_geometry[0], dict):
        errors.append("[L5] pcb_geometry[0] 必须为映射对象")
    else:
        pcb = pcb_geometry[0]

    ambient_c = profile_parsed["ambient_c"] if profile_parsed is not None else None
    thresholds = (
        {
            "max_drop_pct": profile_parsed["max_drop_pct"],
            "max_current_density_a_per_mm2": profile_parsed[
                "max_current_density_a_per_mm2"
            ],
            "source": profile_parsed["thresholds_source"],
        }
        if profile_parsed is not None
        else None
    )
    copper_thickness_mm = (
        spec_parsed["copper_thickness_mm"] if spec_parsed is not None else {}
    )

    if errors or spec_parsed is None or profile_parsed is None or pcb is None:
        return L5Result(
            status="ERROR",
            reasons=errors,
            conditionals=[],
            details=_base_details(
                spec_path=resolved_spec_path,
                spec_sha256=spec_sha256,
                profile_path=resolved_profile_path,
                profile_sha256=profile_sha256,
                ambient_c=ambient_c,
                thresholds=thresholds,
                copper_thickness_mm=copper_thickness_mm,
            ),
        )

    # 4. 校验几何图元并按网络、铜层汇总走线
    spec_nets: list[dict[str, Any]] = spec_parsed["nets"]
    target_net_set: set[str] = {entry["net"] for entry in spec_nets}

    pads_raw = pcb.get("pads")
    lines_raw = pcb.get("lines")
    if pads_raw is not None and not isinstance(pads_raw, list):
        errors.append("[L5] PCB 几何字段 pads 必须为列表")
    if lines_raw is not None and not isinstance(lines_raw, list):
        errors.append("[L5] PCB 几何字段 lines 必须为列表")

    pads: list[Any] = pads_raw if isinstance(pads_raw, list) else []
    lines: list[Any] = lines_raw if isinstance(lines_raw, list) else []

    # 收集几何中出现过的所有网络（焊盘 + 走线）
    known_nets: set[str] = set()
    for pad in pads:
        if not isinstance(pad, dict):
            errors.append("[L5] PCB 几何 pads 中存在非对象元素")
            continue
        pad_net = pad.get("net")
        if isinstance(pad_net, str) and pad_net:
            known_nets.add(pad_net)

    # 检查目标网络在铜层是否存在暂不支持的图元
    unsupported_nets: set[str] = set()
    reported_unsupported: set[tuple[str, int | None, str]] = set()
    for prim_key in UNSUPPORTED_PRIMITIVE_KEYS:
        prim_list = pcb.get(prim_key)
        if prim_list is None:
            continue
        if not isinstance(prim_list, list):
            errors.append(f"[L5] PCB 几何字段 {prim_key} 必须为列表")
            continue
        for item in prim_list:
            if not isinstance(item, dict):
                errors.append(f"[L5] PCB 几何 {prim_key} 中存在非对象元素")
                continue
            prim_net = item.get("net")
            if not isinstance(prim_net, str) or prim_net not in target_net_set:
                continue
            layer = item.get("layer")
            if not is_layer_id(layer):
                key_sig = (prim_net, None, prim_key)
                if key_sig not in reported_unsupported:
                    reported_unsupported.add(key_sig)
                    errors.append(
                        f"[L5] 暂不支持：网络「{prim_net}」存在层号非法的 {prim_key} 图元（{layer!r}）"
                    )
                unsupported_nets.add(prim_net)
                continue
            if layer in COPPER_LAYERS:
                key_sig = (prim_net, layer, prim_key)
                if key_sig not in reported_unsupported:
                    reported_unsupported.add(key_sig)
                    prim_type = item.get("primitiveType") or prim_key
                    errors.append(
                        f"[L5] 暂不支持：网络「{prim_net}」在铜层 {layer} 存在 {prim_key} 图元（{prim_type}）"
                    )
                unsupported_nets.add(prim_net)

    # 按网络和铜层收集 Line 线段
    lines_by_net_layer: dict[str, dict[int, list[tuple[float, float]]]] = {}
    for idx, line in enumerate(lines):
        if not isinstance(line, dict):
            errors.append(f"[L5] PCB 几何 lines[{idx}] 必须为对象")
            continue
        line_net = line.get("net")
        if isinstance(line_net, str) and line_net:
            known_nets.add(line_net)
        if not isinstance(line_net, str) or line_net not in target_net_set:
            continue

        layer = line.get("layer")
        if not is_layer_id(layer):
            errors.append(
                f"[L5] 网络「{line_net}」的走线 lines[{idx}] 层号非法：{layer!r}"
            )
            continue
        if layer not in COPPER_LAYERS:
            continue

        start_x = line.get("startX")
        start_y = line.get("startY")
        end_x = line.get("endX")
        end_y = line.get("endY")
        line_width = line.get("lineWidth")
        if not (
            _is_finite_number(start_x)
            and _is_finite_number(start_y)
            and _is_finite_number(end_x)
            and _is_finite_number(end_y)
        ):
            errors.append(
                f"[L5] 网络「{line_net}」{format_layer(layer)} 走线 lines[{idx}] 端点坐标非法"
            )
            continue
        if not _is_finite_positive(line_width):
            errors.append(
                f"[L5] 网络「{line_net}」{format_layer(layer)} 走线 lines[{idx}] 线宽非法：{line_width!r}"
            )
            continue

        seg_len_mm = (
            math.hypot(float(end_x) - float(start_x), float(end_y) - float(start_y))
            * MIL_TO_MM
        )
        seg_width_mm = float(line_width) * MIL_TO_MM
        lines_by_net_layer.setdefault(line_net, {}).setdefault(layer, []).append(
            (seg_len_mm, seg_width_mm)
        )

    # 逐网络校验存在性、走线存在性与铜厚配置完整性
    for entry in spec_nets:
        net_name = entry["net"]
        if net_name in unsupported_nets:
            continue
        if net_name not in known_nets:
            errors.append(
                f"[L5] spec 中的网络「{net_name}」在 PCB 几何中不存在"
                "（任何焊盘或走线均未出现该网络，请检查网络名）"
            )
            continue
        layer_map = lines_by_net_layer.get(net_name)
        if not layer_map:
            errors.append(f"[L5] 网络「{net_name}」在铜层没有任何走线（Line），无法估算")
            continue
        for layer in sorted(layer_map):
            if layer not in copper_thickness_mm:
                errors.append(
                    f"[L5] 网络「{net_name}」走线所在{format_layer(layer)}未在 spec.l5.copper_thickness_mm 中配置铜厚"
                )

    if errors:
        return L5Result(
            status="ERROR",
            reasons=errors,
            conditionals=[],
            details=_base_details(
                spec_path=resolved_spec_path,
                spec_sha256=spec_sha256,
                profile_path=resolved_profile_path,
                profile_sha256=profile_sha256,
                ambient_c=ambient_c,
                thresholds=thresholds,
                copper_thickness_mm=copper_thickness_mm,
            ),
        )

    # 5. 逐网络、逐铜层执行直流物理估算
    assert ambient_c is not None
    max_drop_pct: float = profile_parsed["max_drop_pct"]
    max_current_density: float = profile_parsed["max_current_density_a_per_mm2"]
    rho_ohm_m = COPPER_RHO20_OHM_M * (1.0 + COPPER_ALPHA_PER_C * (ambient_c - 20.0))

    rows: list[dict[str, Any]] = []
    warnings: list[str] = []

    for entry in spec_nets:
        net_name = entry["net"]
        current_a: float = entry["current_a"]
        nominal_v: float = entry["nominal_v"]
        basis: str = entry["basis"]
        layer_map = lines_by_net_layer[net_name]

        for layer in sorted(layer_map):
            segments = layer_map[layer]
            segment_count = len(segments)
            length_mm = sum(seg_len for seg_len, _ in segments)
            min_width_mm = min(seg_w for _, seg_w in segments)
            thickness_mm = copper_thickness_mm[layer]
            area_mm2 = min_width_mm * thickness_mm

            # 长度 mm → m（×1e-3），截面积 mm² → m²（×1e-6）
            r_ohm = rho_ohm_m * (length_mm * 1.0e-3) / (area_mm2 * 1.0e-6)
            drop_v = current_a * r_ohm
            drop_pct = (drop_v / nominal_v) * 100.0
            power_w = current_a * current_a * r_ohm
            j_a_per_mm2 = current_a / area_mm2
            drop_ratio = drop_pct / max_drop_pct
            j_ratio = j_a_per_mm2 / max_current_density

            row_warns: list[str] = []
            if drop_pct > max_drop_pct:
                row_warns.append(
                    f"[L5] 网络 {net_name} {format_layer(layer)} 压降估算 "
                    f"{drop_v:.4f}V（{drop_pct:.2f}%）超过预警门限 {max_drop_pct:g}%，"
                    f"是门限的 {drop_ratio:.1f} 倍"
                )
            if j_a_per_mm2 > max_current_density:
                row_warns.append(
                    f"[L5] 网络 {net_name} {format_layer(layer)} 电流密度估算 "
                    f"{j_a_per_mm2:.2f} A/mm² 超过预警门限 {max_current_density:g} A/mm²，"
                    f"是门限的 {j_ratio:.1f} 倍"
                )

            row_status: Literal["PASS", "WARN"] = "WARN" if row_warns else "PASS"
            warnings.extend(row_warns)
            rows.append(
                {
                    "net": net_name,
                    "layer": layer,
                    "current_a": current_a,
                    "basis": basis,
                    "nominal_v": nominal_v,
                    "segment_count": segment_count,
                    "length_mm": length_mm,
                    "min_width_mm": min_width_mm,
                    "thickness_mm": thickness_mm,
                    "area_mm2": area_mm2,
                    "rho_ohm_m": rho_ohm_m,
                    "r_ohm": r_ohm,
                    "drop_v": drop_v,
                    "drop_pct": drop_pct,
                    "drop_ratio": drop_ratio,
                    "power_w": power_w,
                    "j_a_per_mm2": j_a_per_mm2,
                    "j_ratio": j_ratio,
                    "status": row_status,
                }
            )

    details = _base_details(
        spec_path=resolved_spec_path,
        spec_sha256=spec_sha256,
        profile_path=resolved_profile_path,
        profile_sha256=profile_sha256,
        ambient_c=ambient_c,
        thresholds=thresholds,
        copper_thickness_mm=copper_thickness_mm,
        rows=rows,
    )

    if warnings:
        return L5Result(
            status="WARN",
            reasons=list(warnings),
            conditionals=list(warnings),
            details=details,
        )
    return L5Result(
        status="PASS",
        reasons=[],
        conditionals=[],
        details=details,
    )
