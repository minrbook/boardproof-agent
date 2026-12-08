"""L6 变异自证：对内存中的采集原始数据施加已知缺陷并重跑 L1–L4 判定，验证检查器检出能力。"""

import base64
import binascii
from collections.abc import Callable
import copy
import csv
from dataclasses import dataclass
import hashlib
import io
import json
import math
from pathlib import Path
from typing import Any, Literal

import yaml
from shapely.geometry.base import BaseGeometry
from shapely.ops import nearest_points, unary_union

from boardproof import l1, l2, l3, l4
from boardproof.layers import is_layer_id

VALID_LAYERS: tuple[str, ...] = ("L1", "L2", "L3", "L4")
VALID_CATEGORIES: frozenset[str] = frozenset(
    {"net_open", "net_move", "attr_set", "bom_clear_lcsc", "clearance_shrink"}
)

SCOPE_NOTE = (
    "变异仅在内存中对采集到的原始数据施加并重跑 L1–L4 判定："
    "L1 只重判采集结果（BOM、ERC/DRC 摘要），不重跑官方 ERC/DRC；"
    "clearance_shrink 在内存中平移 PCB 几何；"
    "未修改真实工程，「改真实工程并用 lceda-pro 重跑」暂缓。"
)


@dataclass(frozen=True)
class L6Result:
    """L6 变异自证结果。"""

    status: Literal["PASS", "FAIL", "ERROR"]
    reasons: list[str]
    conditionals: list[str]
    min_kill_rate: float | None  # spec 中读到的门限；ERROR 时可为 None
    kill_rate: float | None
    details: dict[str, Any]


@dataclass(frozen=True)
class _ApplyOutcome:
    """单条变异施加结果：已施加、运行时不适用或无法施加（无效）。"""

    status: Literal["APPLIED", "NOT_APPLICABLE", "INVALID"]
    reason: str | None = None
    evidence: dict[str, Any] | None = None


def _is_non_empty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _compose_note(spec_note: str | None) -> str:
    if spec_note and spec_note.strip():
        return f"{SCOPE_NOTE} spec 说明：{spec_note.strip()}"
    return SCOPE_NOTE


def _build_details(
    *,
    spec_path: Path | None,
    spec_sha256: str | None,
    note: str,
    integrity_before: str | None,
    integrity_after: str | None,
    baseline: dict[str, dict[str, Any]] | None,
    mutants: list[dict[str, Any]],
) -> dict[str, Any]:
    total = len(mutants)
    not_applicable = sum(1 for item in mutants if item["status"] == "NOT_APPLICABLE")
    invalid = sum(1 for item in mutants if item["status"] == "INVALID")
    valid = sum(1 for item in mutants if item["status"] in ("KILLED", "SURVIVED"))
    killed = sum(1 for item in mutants if item["status"] == "KILLED")
    return {
        "spec_path": str(spec_path) if spec_path is not None else None,
        "spec_sha256": spec_sha256,
        "note": note,
        "integrity": {
            "before": integrity_before,
            "after": integrity_after,
        },
        "baseline": baseline,
        "mutants": mutants,
        "counts": {
            "total": total,
            "valid": valid,
            "killed": killed,
            "not_applicable": not_applicable,
            "invalid": invalid,
        },
    }


def _validate_target(
    mutant_id: str,
    category: str,
    target: Any,
    *,
    l4_spec: l4._ParsedSpec | None = None,
    l4_spec_errors: list[str] | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    if not isinstance(target, dict):
        return None, f"[L6] 变异 {mutant_id} 缺少或非法 target（必须为映射）"

    required_non_empty: tuple[str, ...]
    if category == "net_open":
        required_non_empty = ("designator", "pin")
    elif category == "net_move":
        required_non_empty = ("designator", "from_net", "to_net")
    elif category == "attr_set":
        required_non_empty = ("designator", "attr")
    elif category == "bom_clear_lcsc":
        required_non_empty = ("designator",)
    elif category == "clearance_shrink":
        required_non_empty = ("group_a", "group_b")
    else:
        return None, f"[L6] 变异 {mutant_id} 使用了不支持的 category：{category!r}"

    for key in required_non_empty:
        if key not in target or not _is_non_empty_str(target[key]):
            return (
                None,
                f"[L6] 变异 {mutant_id}（{category}）的 target 缺少字段或类型错误：{key}",
            )

    if category == "attr_set":
        if "value" not in target or not isinstance(target["value"], str):
            return (
                None,
                f"[L6] 变异 {mutant_id}（attr_set）的 target 缺少字段或类型错误：value",
            )

    if category == "clearance_shrink":
        to_mm_raw = target.get("to_mm")
        if "to_mm" not in target or not l4._is_positive_finite(to_mm_raw):
            return (
                None,
                f"[L6] 变异 {mutant_id}（clearance_shrink）的 target.to_mm 必须为正有限数：{to_mm_raw!r}",
            )
        if l4_spec is None:
            detail = (
                f"（{'；'.join(l4_spec_errors)}）"
                if l4_spec_errors
                else "（缺少有效的 l4 配置段）"
            )
            return (
                None,
                f"[L6] 变异 {mutant_id}（clearance_shrink）依赖 spec l4 配置，但 l4 无效{detail}",
            )
        group_a = target["group_a"]
        group_b = target["group_b"]
        if group_a not in l4_spec.groups:
            return (
                None,
                f"[L6] 变异 {mutant_id}（clearance_shrink）的 target.group_a 不在 spec l4.groups 中：{group_a!r}",
            )
        if group_b not in l4_spec.groups:
            return (
                None,
                f"[L6] 变异 {mutant_id}（clearance_shrink）的 target.group_b 不在 spec l4.groups 中：{group_b!r}",
            )
        if group_a == group_b:
            return (
                None,
                f"[L6] 变异 {mutant_id}（clearance_shrink）的 target.group_a 与 group_b 不能相同：{group_a!r}",
            )
        pair_exists = any(
            (rule.group_a == group_a and rule.group_b == group_b)
            or (rule.group_a == group_b and rule.group_b == group_a)
            for rule in l4_spec.pairs
        )
        if not pair_exists:
            return (
                None,
                f"[L6] 变异 {mutant_id}（clearance_shrink）的电压组对 ({group_a}, {group_b}) 不在 spec l4.pairs 中",
            )
        validated = copy.deepcopy(target)
        validated["to_mm"] = float(to_mm_raw)
        return validated, None

    return copy.deepcopy(target), None


def _load_and_validate_spec(
    spec_path: Path | None,
) -> tuple[dict[str, Any] | None, Path | None, str | None, str, str | None]:
    """读取并校验 spec 中的 l6 段，返回 (cfg, resolved_path, sha256, note, error)。"""
    if spec_path is None:
        return None, None, None, SCOPE_NOTE, "[L6] 未提供验收规格文件，无法执行变异自证"

    resolved = Path(spec_path).expanduser().resolve()
    if not resolved.is_file():
        return (
            None,
            resolved,
            None,
            SCOPE_NOTE,
            f"[L6] 验收规格文件不存在：{resolved}",
        )

    try:
        raw_bytes = resolved.read_bytes()
    except OSError as exc:
        return (
            None,
            resolved,
            None,
            SCOPE_NOTE,
            f"[L6] 无法读取验收规格文件 {resolved}：{exc}",
        )

    spec_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    try:
        doc = yaml.safe_load(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        return (
            None,
            resolved,
            spec_sha256,
            SCOPE_NOTE,
            f"[L6] 验收规格文件解析失败：{exc}",
        )

    if not isinstance(doc, dict):
        return (
            None,
            resolved,
            spec_sha256,
            SCOPE_NOTE,
            "[L6] 验收规格文件顶层必须为映射",
        )

    if "l6" not in doc or doc["l6"] is None:
        return (
            None,
            resolved,
            spec_sha256,
            SCOPE_NOTE,
            "[L6] 验收规格文件缺少 l6 配置段",
        )

    l6_raw = doc["l6"]
    if not isinstance(l6_raw, dict):
        return (
            None,
            resolved,
            spec_sha256,
            SCOPE_NOTE,
            "[L6] 验收规格文件 l6 配置段必须为映射",
        )

    spec_note_raw = l6_raw.get("note")
    if spec_note_raw is not None and not isinstance(spec_note_raw, str):
        return (
            None,
            resolved,
            spec_sha256,
            SCOPE_NOTE,
            "[L6] l6.note 必须为字符串",
        )
    note = _compose_note(spec_note_raw)

    if "min_kill_rate" not in l6_raw:
        return (
            None,
            resolved,
            spec_sha256,
            note,
            "[L6] 验收规格文件缺少 l6.min_kill_rate",
        )

    raw_min = l6_raw["min_kill_rate"]
    if isinstance(raw_min, bool) or not isinstance(raw_min, (int, float)):
        return (
            None,
            resolved,
            spec_sha256,
            note,
            f"[L6] l6.min_kill_rate 非法（必须为 0~1 闭区间有限数）：{raw_min!r}",
        )
    min_kill_rate = float(raw_min)
    if not math.isfinite(min_kill_rate) or min_kill_rate < 0.0 or min_kill_rate > 1.0:
        return (
            None,
            resolved,
            spec_sha256,
            note,
            f"[L6] l6.min_kill_rate 超出有效范围 [0, 1]：{raw_min!r}",
        )

    raw_mutants = l6_raw.get("mutants")
    if not isinstance(raw_mutants, list):
        return (
            None,
            resolved,
            spec_sha256,
            note,
            "[L6] 验收规格文件缺少或非法 l6.mutants（必须为列表）",
        )

    seen_ids: set[str] = set()
    parsed_mutants: list[dict[str, Any]] = []
    l4_spec_loaded = False
    l4_spec: l4._ParsedSpec | None = None
    l4_spec_errors: list[str] = []
    for idx, entry in enumerate(raw_mutants):
        if not isinstance(entry, dict):
            return (
                None,
                resolved,
                spec_sha256,
                note,
                f"[L6] l6.mutants 第 {idx + 1} 项必须为映射",
            )

        mutant_id = entry.get("id")
        if not _is_non_empty_str(mutant_id):
            return (
                None,
                resolved,
                spec_sha256,
                note,
                f"[L6] l6.mutants 第 {idx + 1} 项缺少有效字符串 id",
            )
        if mutant_id in seen_ids:
            return (
                None,
                resolved,
                spec_sha256,
                note,
                f"[L6] l6.mutants 中存在重复的变异 id：{mutant_id}",
            )
        seen_ids.add(mutant_id)

        category = entry.get("category")
        if not _is_non_empty_str(category):
            return (
                None,
                resolved,
                spec_sha256,
                note,
                f"[L6] 变异 {mutant_id} 缺少有效字符串 category",
            )

        summary = entry.get("summary")
        if not _is_non_empty_str(summary):
            return (
                None,
                resolved,
                spec_sha256,
                note,
                f"[L6] 变异 {mutant_id} 缺少有效字符串 summary",
            )

        expected_layer = entry.get("expected_layer")
        if not isinstance(expected_layer, str) or expected_layer not in VALID_LAYERS:
            return (
                None,
                resolved,
                spec_sha256,
                note,
                f"[L6] 变异 {mutant_id} 的 expected_layer 非法（仅允许 L1|L2|L3|L4）：{expected_layer!r}",
            )

        if "not_applicable" in entry and entry["not_applicable"] is not None:
            na_reason = entry["not_applicable"]
            if not _is_non_empty_str(na_reason):
                return (
                    None,
                    resolved,
                    spec_sha256,
                    note,
                    f"[L6] 变异 {mutant_id} 的 not_applicable 必须为非空原因文本",
                )
            parsed_mutants.append(
                {
                    "id": mutant_id,
                    "category": category,
                    "summary": summary,
                    "expected_layer": expected_layer,
                    "target": copy.deepcopy(entry.get("target")),
                    "not_applicable": na_reason,
                }
            )
            continue

        if category not in VALID_CATEGORIES:
            return (
                None,
                resolved,
                spec_sha256,
                note,
                f"[L6] 变异 {mutant_id} 的 category 不支持：{category!r}",
            )

        if category == "clearance_shrink" and not l4_spec_loaded:
            l4_spec, _, _, l4_spec_errors = l4._load_spec(resolved)
            l4_spec_loaded = True

        validated_target, target_err = _validate_target(
            mutant_id,
            category,
            entry.get("target"),
            l4_spec=l4_spec,
            l4_spec_errors=l4_spec_errors,
        )
        if target_err is not None:
            return None, resolved, spec_sha256, note, target_err

        parsed_mutants.append(
            {
                "id": mutant_id,
                "category": category,
                "summary": summary,
                "expected_layer": expected_layer,
                "target": validated_target,
                "not_applicable": None,
            }
        )

    return (
        {
            "min_kill_rate": min_kill_rate,
            "mutants": parsed_mutants,
            "l4_spec": l4_spec,
        },
        resolved,
        spec_sha256,
        note,
        None,
    )


def _parse_enet(raw_data: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    enet_text = raw_data.get("enet")
    if not isinstance(enet_text, str) or not enet_text.strip():
        return None, "原始数据缺少 .enet 网表文本"
    try:
        enet_obj = json.loads(enet_text)
    except json.JSONDecodeError as exc:
        return None, f".enet 无法解析为 JSON：{exc}"
    if not isinstance(enet_obj, dict) or not isinstance(enet_obj.get("components"), dict):
        return None, ".enet 缺少有效的 components 映射"
    return enet_obj, None


def _find_components_by_designator(
    components: dict[str, Any], designator: str
) -> list[dict[str, Any]]:
    target = designator.strip()
    matched: list[dict[str, Any]] = []
    for comp in components.values():
        if not isinstance(comp, dict):
            continue
        props = comp.get("props")
        if not isinstance(props, dict):
            continue
        des = props.get("Designator")
        if isinstance(des, str) and des.strip() == target:
            matched.append(comp)
    return matched


def _apply_net_open(
    raw_copy: dict[str, Any], mutant_id: str, target: dict[str, Any]
) -> str | None:
    enet_obj, err = _parse_enet(raw_copy)
    if err is not None or enet_obj is None:
        return err

    designator = target["designator"].strip()
    pin = target["pin"].strip()
    comps = _find_components_by_designator(enet_obj["components"], designator)
    if not comps:
        return f"网表中不存在位号 {designator}"

    new_net = f"__{mutant_id}_OPEN"
    matched_pin: dict[str, Any] | None = None
    for comp in comps:
        pin_map = comp.get("pinInfoMap")
        if not isinstance(pin_map, dict):
            continue
        direct = pin_map.get(pin)
        if isinstance(direct, dict):
            matched_pin = direct
            break
        for pinfo in pin_map.values():
            if isinstance(pinfo, dict) and str(pinfo.get("number", "")).strip() == pin:
                matched_pin = pinfo
                break
        if matched_pin is not None:
            break

    if matched_pin is None:
        return f"元件 {designator} 不存在引脚 {pin}"

    matched_pin["net"] = new_net
    raw_copy["enet"] = json.dumps(enet_obj, ensure_ascii=False)
    return None


def _apply_net_move(raw_copy: dict[str, Any], target: dict[str, Any]) -> str | None:
    enet_obj, err = _parse_enet(raw_copy)
    if err is not None or enet_obj is None:
        return err

    designator = target["designator"].strip()
    from_net = target["from_net"]
    to_net = target["to_net"]
    components = enet_obj["components"]

    comps = _find_components_by_designator(components, designator)
    if not comps:
        return f"网表中不存在位号 {designator}"

    existing_nets: set[str] = set()
    for comp in components.values():
        if not isinstance(comp, dict):
            continue
        pin_map = comp.get("pinInfoMap")
        if not isinstance(pin_map, dict):
            continue
        for pinfo in pin_map.values():
            if isinstance(pinfo, dict):
                net_name = pinfo.get("net")
                if isinstance(net_name, str) and net_name:
                    existing_nets.add(net_name)

    if to_net not in existing_nets:
        return f"网表中不存在目标网络 {to_net}"

    moved = 0
    for comp in comps:
        pin_map = comp.get("pinInfoMap")
        if not isinstance(pin_map, dict):
            continue
        for pinfo in pin_map.values():
            if isinstance(pinfo, dict) and pinfo.get("net") == from_net:
                pinfo["net"] = to_net
                moved += 1

    if moved == 0:
        return f"元件 {designator} 上不存在位于网络 {from_net} 的引脚"

    raw_copy["enet"] = json.dumps(enet_obj, ensure_ascii=False)
    return None


def _apply_attr_set(raw_copy: dict[str, Any], target: dict[str, Any]) -> str | None:
    enet_obj, err = _parse_enet(raw_copy)
    if err is not None or enet_obj is None:
        return err

    designator = target["designator"].strip()
    attr = target["attr"]
    value = target["value"]
    comps = _find_components_by_designator(enet_obj["components"], designator)
    if not comps:
        return f"网表中不存在位号 {designator}"

    updated = 0
    for comp in comps:
        props = comp.get("props")
        if isinstance(props, dict) and attr in props and props[attr] is not None:
            props[attr] = value
            updated += 1

    if updated == 0:
        return f"元件 {designator} 原本不存在属性 {attr}"

    raw_copy["enet"] = json.dumps(enet_obj, ensure_ascii=False)
    return None


def _apply_bom_clear_lcsc(raw_copy: dict[str, Any], target: dict[str, Any]) -> str | None:
    bom_b64 = raw_copy.get("bom_b64")
    if not isinstance(bom_b64, str) or not bom_b64.strip():
        return "原始数据缺少 BOM（bom_b64）"

    cleaned_b64 = "".join(bom_b64.split())
    try:
        bom_bytes = base64.b64decode(cleaned_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        return f"BOM base64 解码失败：{exc}"

    try:
        text = bom_bytes.decode("utf-16-le")
    except UnicodeDecodeError as exc:
        return f"BOM UTF-16LE 解码失败：{exc}"

    has_bom = text.startswith("\ufeff")
    body = text[1:] if has_bom else text
    lineterminator = "\r\n" if "\r\n" in body else "\n"
    has_trailing_nl = body.endswith("\r\n") or body.endswith("\n")

    rows = list(csv.reader(io.StringIO(body, newline=""), delimiter="\t"))
    if not rows:
        return "BOM 内容为空"

    header = [col.strip() for col in rows[0]]
    if "Designator" not in header:
        return "BOM 表头缺少 Designator 列"
    if "Supplier Part" not in header:
        return "BOM 表头缺少 Supplier Part 列"

    des_idx = header.index("Designator")
    sp_idx = header.index("Supplier Part")
    target_designator = target["designator"].strip()

    matched_rows = 0
    for row in rows[1:]:
        if not row or des_idx >= len(row):
            continue
        designators = [item.strip() for item in row[des_idx].split(",") if item.strip()]
        if target_designator in designators:
            if len(row) <= sp_idx:
                row.extend([""] * (sp_idx + 1 - len(row)))
            row[sp_idx] = ""
            matched_rows += 1

    if matched_rows == 0:
        return f"BOM 中不存在位号 {target_designator} 所在行"

    out_buf = io.StringIO()
    writer = csv.writer(out_buf, delimiter="\t", lineterminator=lineterminator)
    writer.writerows(rows)
    out_body = out_buf.getvalue()
    if not has_trailing_nl and out_body.endswith(lineterminator):
        out_body = out_body[: -len(lineterminator)]

    out_text = ("\ufeff" + out_body) if has_bom else out_body
    raw_copy["bom_b64"] = base64.b64encode(out_text.encode("utf-16-le")).decode("ascii")
    return None


def _collect_pcb_group_copper(
    pcb: dict[str, Any],
    pcb_name: str,
    group_a_nets: frozenset[str],
    group_b_nets: frozenset[str],
) -> tuple[dict[str, Any] | None, str | None]:
    """复用 L4 几何构造逻辑解析单块 PCB 上两电压组的铜图元与最小电气间隙。"""
    errors: list[str] = []
    pads = l4._extract_primitive_list(pcb, "pads", pcb_name, errors)
    lines = l4._extract_primitive_list(pcb, "lines", pcb_name, errors)
    vias = l4._extract_primitive_list(pcb, "vias", pcb_name, errors)
    if errors:
        return None, "；".join(errors)

    layer_geoms_a: dict[int, list[BaseGeometry]] = {
        l4.TOP_COPPER_LAYER: [],
        l4.BOTTOM_COPPER_LAYER: [],
    }
    layer_geoms_b: dict[int, list[BaseGeometry]] = {
        l4.TOP_COPPER_LAYER: [],
        l4.BOTTOM_COPPER_LAYER: [],
    }
    group_b_pads: list[dict[str, Any]] = []
    group_b_lines: list[dict[str, Any]] = []
    group_b_vias: list[dict[str, Any]] = []
    group_b_present_nets: set[str] = set()
    unsupported_counts: dict[str, int] = {}

    for idx, pad in enumerate(pads):
        if not isinstance(pad, dict):
            return None, f"PCB「{pcb_name}」焊盘[{idx}] 不是有效对象"
        geom, target_layers, net, err = l4._build_pad_geometry(
            pad, pcb_name, idx, unsupported_counts
        )
        if err is not None:
            return None, err
        if geom is None or net is None:
            continue
        if net in group_a_nets:
            for lyr in target_layers:
                layer_geoms_a[lyr].append(geom)
        elif net in group_b_nets:
            group_b_pads.append(pad)
            group_b_present_nets.add(net)
            for lyr in target_layers:
                layer_geoms_b[lyr].append(geom)

    for idx, line in enumerate(lines):
        if not isinstance(line, dict):
            return None, f"PCB「{pcb_name}」走线[{idx}] 不是有效对象"
        geom, target_layers, net, err = l4._build_line_geometry(
            line, pcb_name, idx, unsupported_counts
        )
        if err is not None:
            return None, err
        if geom is None or net is None:
            continue
        if net in group_a_nets:
            for lyr in target_layers:
                layer_geoms_a[lyr].append(geom)
        elif net in group_b_nets:
            group_b_lines.append(line)
            group_b_present_nets.add(net)
            for lyr in target_layers:
                layer_geoms_b[lyr].append(geom)

    for idx, via in enumerate(vias):
        if not isinstance(via, dict):
            return None, f"PCB「{pcb_name}」过孔[{idx}] 不是有效对象"
        geom, target_layers, net, err = l4._build_via_geometry(
            via, pcb_name, idx, unsupported_counts
        )
        if err is not None:
            return None, err
        if geom is None or net is None:
            continue
        if net in group_a_nets:
            for lyr in target_layers:
                layer_geoms_a[lyr].append(geom)
        elif net in group_b_nets:
            group_b_vias.append(via)
            group_b_present_nets.add(net)
            for lyr in target_layers:
                layer_geoms_b[lyr].append(geom)

    if unsupported_counts:
        summary_text = "、".join(
            f"{kind}×{count}" for kind, count in unsupported_counts.items()
        )
        return None, f"PCB「{pcb_name}」存在暂不支持的铜层图元：{summary_text}"

    best_d: float | None = None
    best_pa: tuple[float, float] | None = None
    best_pb: tuple[float, float] | None = None
    best_layer: int | None = None

    for layer in (l4.TOP_COPPER_LAYER, l4.BOTTOM_COPPER_LAYER):
        geoms_a = layer_geoms_a[layer]
        geoms_b = layer_geoms_b[layer]
        if not geoms_a or not geoms_b:
            continue
        union_a = unary_union(geoms_a)
        union_b = unary_union(geoms_b)
        dist_val = float(union_a.distance(union_b))
        pa_pt, pb_pt = nearest_points(union_a, union_b)
        pa_xy = (float(pa_pt.x), float(pa_pt.y))
        pb_xy = (float(pb_pt.x), float(pb_pt.y))
        if best_d is None or dist_val < best_d:
            best_d = dist_val
            best_pa = pa_xy
            best_pb = pb_xy
            best_layer = layer

    return (
        {
            "pcb_name": pcb_name,
            "d_mm": best_d,
            "pa_xy": best_pa,
            "pb_xy": best_pb,
            "layer": best_layer,
            "group_b_pads": group_b_pads,
            "group_b_lines": group_b_lines,
            "group_b_vias": group_b_vias,
            "group_b_nets": group_b_present_nets,
        },
        None,
    )


def _apply_clearance_shrink(
    raw_copy: dict[str, Any],
    target: dict[str, Any],
    l4_spec: l4._ParsedSpec | None,
) -> _ApplyOutcome:
    pcb_geometry = raw_copy.get("pcb_geometry")
    if not isinstance(pcb_geometry, list) or len(pcb_geometry) == 0:
        return _ApplyOutcome(status="INVALID", reason="原始数据缺少有效的 pcb_geometry")
    if l4_spec is None:
        return _ApplyOutcome(status="INVALID", reason="缺少解析后的 l4 规格配置")

    group_a = target["group_a"]
    group_b = target["group_b"]
    to_mm = float(target["to_mm"])
    group_a_nets = frozenset(l4_spec.groups[group_a])
    group_b_nets = frozenset(l4_spec.groups[group_b])

    pcb_infos: list[dict[str, Any]] = []
    for pcb_idx, pcb in enumerate(pcb_geometry):
        if not isinstance(pcb, dict):
            return _ApplyOutcome(
                status="INVALID", reason=f"pcb_geometry[{pcb_idx}] 不是有效对象"
            )
        pcb_name = str(pcb.get("name") or f"PCB#{pcb_idx + 1}")
        info, err = _collect_pcb_group_copper(
            pcb, pcb_name, group_a_nets, group_b_nets
        )
        if err is not None or info is None:
            return _ApplyOutcome(
                status="INVALID", reason=err or f"解析 PCB「{pcb_name}」几何失败"
            )
        pcb_infos.append(info)

    measurable = [info for info in pcb_infos if info["d_mm"] is not None]
    if not measurable:
        return _ApplyOutcome(
            status="NOT_APPLICABLE",
            reason=f"组 {group_a}–{group_b} 在所有 PCB 上均无同层共面铜皮，无法缩小间隙",
            evidence={
                "d_before_mm": None,
                "to_mm": to_mm,
                "shift_mm": 0.0,
                "direction": None,
                "shifted_nets": [],
                "shifted_primitive_count": 0,
                "shifted_primitives_by_type": {"pads": 0, "lines": 0, "vias": 0},
                "pcbs": [],
            },
        )

    for info in measurable:
        if not is_layer_id(info["layer"]):
            return _ApplyOutcome(
                status="INVALID",
                reason=f"PCB「{info['pcb_name']}」最小间距所在层号非法：{info['layer']!r}",
            )

    worst_info = min(measurable, key=lambda item: float(item["d_mm"]))
    min_d = float(worst_info["d_mm"])
    if min_d <= to_mm + l4._COMPARE_TOL_MM:
        pcbs_na = [
            {
                "pcb": info["pcb_name"],
                "layer": info["layer"],
                "d_before_mm": round(float(info["d_mm"]), 6),
                "to_mm": to_mm,
                "shift_mm": 0.0,
                "direction": None,
                "pa_mm": l4._round_pt(info["pa_xy"]),
                "pb_mm": l4._round_pt(info["pb_xy"]),
                "shifted_nets": [],
                "shifted_primitive_count": 0,
                "shifted_primitives_by_type": {"pads": 0, "lines": 0, "vias": 0},
            }
            for info in measurable
        ]
        return _ApplyOutcome(
            status="NOT_APPLICABLE",
            reason=(
                f"组 {group_a}–{group_b} 实测最小电气间隙 {min_d:.4f} mm "
                f"已不大于目标 {to_mm:.4f} mm，无需缩小"
            ),
            evidence={
                "d_before_mm": round(min_d, 6),
                "to_mm": to_mm,
                "shift_mm": 0.0,
                "direction": None,
                "shifted_nets": [],
                "shifted_primitive_count": 0,
                "shifted_primitives_by_type": {"pads": 0, "lines": 0, "vias": 0},
                "pcbs": pcbs_na,
            },
        )

    pcbs_evidence: list[dict[str, Any]] = []
    all_shifted_nets: set[str] = set()
    total_pads = 0
    total_lines = 0
    total_vias = 0

    for info in measurable:
        d_pcb = float(info["d_mm"])
        pa_xy: tuple[float, float] = info["pa_xy"]
        pb_xy: tuple[float, float] = info["pb_xy"]
        vx = pa_xy[0] - pb_xy[0]
        vy = pa_xy[1] - pb_xy[1]
        vec_len = math.hypot(vx, vy)
        if vec_len <= 0.0 or not math.isfinite(vec_len):
            return _ApplyOutcome(
                status="INVALID",
                reason=f"PCB「{info['pcb_name']}」最近点距离异常，无法计算平移方向向量",
            )
        ux = vx / vec_len
        uy = vy / vec_len
        shift_mm = d_pcb - to_mm
        dx_mil = (ux * shift_mm) / l4.MIL_TO_MM
        dy_mil = (uy * shift_mm) / l4.MIL_TO_MM

        for pad in info["group_b_pads"]:
            pad["x"] = float(pad["x"]) + dx_mil
            pad["y"] = float(pad["y"]) + dy_mil
        for line in info["group_b_lines"]:
            line["startX"] = float(line["startX"]) + dx_mil
            line["startY"] = float(line["startY"]) + dy_mil
            line["endX"] = float(line["endX"]) + dx_mil
            line["endY"] = float(line["endY"]) + dy_mil
        for via in info["group_b_vias"]:
            via["x"] = float(via["x"]) + dx_mil
            via["y"] = float(via["y"]) + dy_mil

        pcb_pads_cnt = len(info["group_b_pads"])
        pcb_lines_cnt = len(info["group_b_lines"])
        pcb_vias_cnt = len(info["group_b_vias"])
        pcb_prim_cnt = pcb_pads_cnt + pcb_lines_cnt + pcb_vias_cnt
        pcb_nets = sorted(info["group_b_nets"])

        all_shifted_nets.update(pcb_nets)
        total_pads += pcb_pads_cnt
        total_lines += pcb_lines_cnt
        total_vias += pcb_vias_cnt

        pcbs_evidence.append(
            {
                "pcb": info["pcb_name"],
                "layer": info["layer"],
                "d_before_mm": round(d_pcb, 6),
                "to_mm": to_mm,
                "shift_mm": round(shift_mm, 6),
                "direction": [round(ux, 6), round(uy, 6)],
                "pa_mm": l4._round_pt(pa_xy),
                "pb_mm": l4._round_pt(pb_xy),
                "shifted_nets": pcb_nets,
                "shifted_primitive_count": pcb_prim_cnt,
                "shifted_primitives_by_type": {
                    "pads": pcb_pads_cnt,
                    "lines": pcb_lines_cnt,
                    "vias": pcb_vias_cnt,
                },
            }
        )

    primary_ev = min(pcbs_evidence, key=lambda item: float(item["d_before_mm"]))
    evidence = {
        "d_before_mm": primary_ev["d_before_mm"],
        "to_mm": to_mm,
        "shift_mm": primary_ev["shift_mm"],
        "direction": list(primary_ev["direction"]),
        "shifted_nets": sorted(all_shifted_nets),
        "shifted_primitive_count": total_pads + total_lines + total_vias,
        "shifted_primitives_by_type": {
            "pads": total_pads,
            "lines": total_lines,
            "vias": total_vias,
        },
        "pcbs": pcbs_evidence,
    }
    return _ApplyOutcome(status="APPLIED", evidence=evidence)


def _apply_mutant(
    raw_copy: dict[str, Any],
    mutant: dict[str, Any],
    *,
    l4_spec: l4._ParsedSpec | None = None,
) -> _ApplyOutcome:
    category = mutant["category"]
    target = mutant["target"]
    if category == "net_open":
        err = _apply_net_open(raw_copy, mutant["id"], target)
    elif category == "net_move":
        err = _apply_net_move(raw_copy, target)
    elif category == "attr_set":
        err = _apply_attr_set(raw_copy, target)
    elif category == "bom_clear_lcsc":
        err = _apply_bom_clear_lcsc(raw_copy, target)
    elif category == "clearance_shrink":
        return _apply_clearance_shrink(raw_copy, target, l4_spec)
    else:
        return _ApplyOutcome(status="INVALID", reason=f"不支持的变异类型：{category}")

    if err is not None:
        return _ApplyOutcome(status="INVALID", reason=err)
    return _ApplyOutcome(status="APPLIED")


def _run_layers(
    raw_data: dict[str, Any],
    spec_path: Path,
    disabled_layers: frozenset[str],
    *,
    profile_path: Path | l3.ResolvedProfile | None = None,
    strict: bool = False,
) -> dict[str, dict[str, Any]]:
    results: dict[str, dict[str, Any]] = {}

    if "L1" in disabled_layers:
        results["L1"] = {"status": "PASS", "reasons": []}
    else:
        l1_res = l1.judge(raw_data)
        results["L1"] = {"status": l1_res.status, "reasons": list(l1_res.reasons)}

    l2_res = None
    if "L2" not in disabled_layers or "L3" not in disabled_layers:
        l2_res = l2.run(
            raw_data.get("enet"),
            spec_path,
            raw_data.get("enet_errors"),
        )

    if "L2" in disabled_layers:
        results["L2"] = {"status": "PASS", "reasons": []}
    else:
        assert l2_res is not None
        results["L2"] = {"status": l2_res.status, "reasons": list(l2_res.reasons)}

    if "L3" in disabled_layers:
        results["L3"] = {"status": "PASS", "reasons": []}
    else:
        l3_res = l3.run(
            raw_data.get("enet"),
            spec_path,
            l2_res,
            profile_path=profile_path,
        )
        results["L3"] = {"status": l3_res.status, "reasons": list(l3_res.reasons)}

    if "L4" in disabled_layers:
        results["L4"] = {"status": "PASS", "reasons": []}
    else:
        l4_res = l4.run(
            raw_data.get("pcb_geometry"),
            spec_path,
            raw_data.get("geometry_errors"),
            strict=strict,
        )
        results["L4"] = {"status": l4_res.status, "reasons": list(l4_res.reasons)}

    return results


def _evaluate_caught_by(
    baseline: dict[str, dict[str, Any]],
    mutant_layers: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    caught_by: list[dict[str, Any]] = []
    for layer_name in VALID_LAYERS:
        m_info = mutant_layers[layer_name]
        m_status = m_info["status"]
        if m_status not in ("FAIL", "ERROR"):
            continue
        base_reason_set = set(baseline[layer_name]["reasons"])
        new_reasons = [
            reason for reason in m_info["reasons"] if reason not in base_reason_set
        ]
        if new_reasons:
            kind = "rule" if m_status == "FAIL" else "layer_error"
            caught_by.append(
                {
                    "layer": layer_name,
                    "kind": kind,
                    "reasons": new_reasons,
                }
            )
    return caught_by


def _execute_l6(
    raw: dict[str, Any] | None,
    spec_path: Path | None,
    disabled_layers: frozenset[str],
    *,
    profile_path: Path | l3.ResolvedProfile | None = None,
    strict: bool = False,
) -> tuple[
    Literal["PASS", "FAIL", "ERROR"],
    list[str],
    list[str],
    float | None,
    float | None,
    Path | None,
    str | None,
    str,
    dict[str, dict[str, Any]] | None,
    list[dict[str, Any]],
]:
    cfg, resolved_spec_path, spec_sha256, note, spec_err = _load_and_validate_spec(
        spec_path
    )
    if spec_err is not None or cfg is None or resolved_spec_path is None:
        return (
            "ERROR",
            [spec_err or "[L6] 验收规格文件校验失败"],
            [],
            None,
            None,
            resolved_spec_path,
            spec_sha256,
            note,
            None,
            [],
        )

    min_kill_rate: float = cfg["min_kill_rate"]
    if not isinstance(raw, dict):
        return (
            "ERROR",
            ["[L6] 缺少有效的原始采集数据（raw 必须为 dict）"],
            [],
            min_kill_rate,
            None,
            resolved_spec_path,
            spec_sha256,
            note,
            None,
            [],
        )

    baseline = _run_layers(
        copy.deepcopy(raw),
        resolved_spec_path,
        disabled_layers,
        profile_path=profile_path,
        strict=strict,
    )
    error_layers = [
        layer_name
        for layer_name in VALID_LAYERS
        if baseline[layer_name]["status"] == "ERROR"
    ]
    if error_layers:
        err_text = f"[L6] 基线存在层错误，无法自证（错误层：{'、'.join(error_layers)}）"
        return (
            "ERROR",
            [err_text],
            [],
            min_kill_rate,
            None,
            resolved_spec_path,
            spec_sha256,
            note,
            baseline,
            [],
        )

    mutant_records: list[dict[str, Any]] = []
    conditionals: list[str] = []
    l4_spec: l4._ParsedSpec | None = cfg.get("l4_spec")

    for mutant in cfg["mutants"]:
        mid = mutant["id"]
        category = mutant["category"]
        summary = mutant["summary"]
        expected_layer = mutant["expected_layer"]
        target = mutant["target"]
        na_reason = mutant["not_applicable"]

        if na_reason is not None:
            mutant_records.append(
                {
                    "id": mid,
                    "category": category,
                    "summary": summary,
                    "expected_layer": expected_layer,
                    "target": copy.deepcopy(target),
                    "status": "NOT_APPLICABLE",
                    "killed": False,
                    "caught_by": [],
                    "caught_by_layer_error_only": False,
                    "layers": None,
                    "not_applicable_reason": na_reason,
                    "invalid_reason": None,
                    "evidence": None,
                }
            )
            continue

        mutated_raw = copy.deepcopy(raw)
        outcome = _apply_mutant(mutated_raw, mutant, l4_spec=l4_spec)
        if outcome.status == "NOT_APPLICABLE":
            mutant_records.append(
                {
                    "id": mid,
                    "category": category,
                    "summary": summary,
                    "expected_layer": expected_layer,
                    "target": copy.deepcopy(target),
                    "status": "NOT_APPLICABLE",
                    "killed": False,
                    "caught_by": [],
                    "caught_by_layer_error_only": False,
                    "layers": None,
                    "not_applicable_reason": outcome.reason,
                    "invalid_reason": None,
                    "evidence": outcome.evidence,
                }
            )
            continue

        if outcome.status == "INVALID":
            invalid_reason = outcome.reason or "变异无法施加"
            conditionals.append(
                f"[L6] 变异 {mid} 无法施加：{invalid_reason}（不计入击杀率分母）"
            )
            mutant_records.append(
                {
                    "id": mid,
                    "category": category,
                    "summary": summary,
                    "expected_layer": expected_layer,
                    "target": copy.deepcopy(target),
                    "status": "INVALID",
                    "killed": False,
                    "caught_by": [],
                    "caught_by_layer_error_only": False,
                    "layers": None,
                    "not_applicable_reason": None,
                    "invalid_reason": invalid_reason,
                    "evidence": outcome.evidence,
                }
            )
            continue

        mutant_layers = _run_layers(
            mutated_raw,
            resolved_spec_path,
            disabled_layers,
            profile_path=profile_path,
            strict=strict,
        )
        caught_by = _evaluate_caught_by(baseline, mutant_layers)
        killed = any(item["layer"] == expected_layer for item in caught_by)
        caught_by_layer_error_only = bool(
            killed and caught_by and all(item["kind"] == "layer_error" for item in caught_by)
        )
        mutant_records.append(
            {
                "id": mid,
                "category": category,
                "summary": summary,
                "expected_layer": expected_layer,
                "target": copy.deepcopy(target),
                "status": "KILLED" if killed else "SURVIVED",
                "killed": killed,
                "caught_by": caught_by,
                "caught_by_layer_error_only": caught_by_layer_error_only,
                "layers": mutant_layers,
                "not_applicable_reason": None,
                "invalid_reason": None,
                "evidence": outcome.evidence,
            }
        )

    valid_records = [
        item for item in mutant_records if item["status"] in ("KILLED", "SURVIVED")
    ]
    if not valid_records:
        return (
            "FAIL",
            ["[L6] 无有效变异，无法自证"],
            conditionals,
            min_kill_rate,
            None,
            resolved_spec_path,
            spec_sha256,
            note,
            baseline,
            mutant_records,
        )

    killed_count = sum(1 for item in valid_records if item["status"] == "KILLED")
    kill_rate = killed_count / len(valid_records)
    if kill_rate < min_kill_rate:
        reasons = [
            f"[L6] 变异 {item['id']}（{item['summary']}）未被预期层 {item['expected_layer']} 抓到"
            for item in valid_records
            if item["status"] == "SURVIVED"
        ]
        reasons.append(f"[L6] 变异击杀率 {kill_rate} 低于 spec 要求 {min_kill_rate}")
        return (
            "FAIL",
            reasons,
            conditionals,
            min_kill_rate,
            kill_rate,
            resolved_spec_path,
            spec_sha256,
            note,
            baseline,
            mutant_records,
        )

    return (
        "PASS",
        [],
        conditionals,
        min_kill_rate,
        kill_rate,
        resolved_spec_path,
        spec_sha256,
        note,
        baseline,
        mutant_records,
    )


def run(
    raw: dict | None,
    spec_path: Path | None,
    integrity_check: Callable[[], str],
    *,
    profile_path: Path | l3.ResolvedProfile | None = None,
    strict: bool = False,
    _disabled_layers: frozenset[str] = frozenset(),
) -> L6Result:
    """运行 L6 变异自证并返回 ``L6Result``。

    说明：
    - 变异仅在内存中对深拷贝后的 ``raw`` 施加，不修改原 ``raw`` 也不写任何文件；
    - 运行前后各调用一次 ``integrity_check``，若不一致则判层错误（``SANDBOX_INTEGRITY_VIOLATION``）；
    - ``_disabled_layers`` 仅供测试：用于屏蔽指定层（在基线与变异中均视为 PASS 且无原因），
      以验证检查器失明时可正确触发 ``UNVERIFIED_CHECKER``，CLI 与 verify 不暴露此参数。
    """
    integrity_before: str | None = None
    integrity_after: str | None = None
    integrity_errors: list[str] = []

    try:
        integrity_before = integrity_check()
    except Exception as exc:
        integrity_errors.append(
            f"[L6] SANDBOX_INTEGRITY_VIOLATION：运行前工程哈希计算失败：{exc}"
        )

    disabled = frozenset(_disabled_layers)
    (
        status,
        reasons,
        conditionals,
        min_kill_rate,
        kill_rate,
        resolved_spec_path,
        spec_sha256,
        note,
        baseline,
        mutant_records,
    ) = _execute_l6(
        raw,
        spec_path,
        disabled,
        profile_path=profile_path,
        strict=strict,
    )

    try:
        integrity_after = integrity_check()
    except Exception as exc:
        integrity_errors.append(
            f"[L6] SANDBOX_INTEGRITY_VIOLATION：运行后工程哈希计算失败：{exc}"
        )

    if not integrity_errors and integrity_before != integrity_after:
        integrity_errors.append(
            "[L6] SANDBOX_INTEGRITY_VIOLATION：L6 运行前后工程哈希不一致"
            f"（before={integrity_before}，after={integrity_after}）"
        )

    if integrity_errors:
        status = "ERROR"
        reasons = [*reasons, *integrity_errors]
        kill_rate = None

    details = _build_details(
        spec_path=resolved_spec_path,
        spec_sha256=spec_sha256,
        note=note,
        integrity_before=integrity_before,
        integrity_after=integrity_after,
        baseline=baseline,
        mutants=mutant_records,
    )
    return L6Result(
        status=status,
        reasons=reasons,
        conditionals=conditionals,
        min_kill_rate=min_kill_rate,
        kill_rate=kill_rate,
        details=details,
    )
