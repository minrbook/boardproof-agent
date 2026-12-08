"""L3 降额判定层（依据 NASA/TP—2003–212242 / EEE-INST-002）。

所有降额系数与环境温度均从 profile YAML 读取，所有器件额定值均从立创库属性或
acceptance_spec.yaml 的 l3.parts 回落表读取；代码中不内置任何降额系数、温度或额定值。
"""

from collections.abc import Callable
import copy
from dataclasses import dataclass
import hashlib
from importlib import resources
import json
import math
from pathlib import Path
import re
from typing import Any, Literal

import yaml

from boardproof.l2 import L2Result

DEFAULT_PROFILE = "desktop"
BUILTIN_PROFILES: tuple[str, ...] = ("desktop", "strict")


@dataclass(frozen=True)
class ResolvedProfile:
    """已解析的 profile 配置信息（内置名或 YAML 文件路径）。"""

    raw: str
    name: str
    path: Path | None
    is_builtin: bool
    artifact_name: str | None
    sha256: str | None
    error: str | None = None

_STRESS_SOURCE = "L2 .op（各工况点取最差值）"

_SUPPORTED_CATEGORIES: frozenset[str] = frozenset(
    {"resistor", "capacitor", "led", "diode", "relay", "linear_regulator", "connector"}
)

# 各类别所需额定键 -> (立创库属性名或 None, 期望单位类型 "W"|"V"|"A"|"C"|"C/W")
# 此处仅映射属性名与单位类型，不含任何阈值、温度或额定值。
_CATEGORY_RATING_SPECS: dict[str, tuple[tuple[str, str | None, str], ...]] = {
    "resistor": (
        ("power_w", "Power(Watts)", "W"),
        ("voltage_max_v", "Voltage-Supply(Max)", "V"),
        ("temp_max_c", "Operating Temperature", "C"),
    ),
    "capacitor": (
        ("voltage_v", "Voltage Rating", "V"),
        ("temp_max_c", None, "C"),
    ),
    "led": (
        ("if_max_a", "Forward Current", "A"),
        ("pd_max_w", "Power(Watts)", "W"),
        ("vr_max_v", None, "V"),
        ("temp_max_c", "Operating Temperature", "C"),
    ),
    "diode": (
        ("vr_max_v", None, "V"),
        ("if_max_a", None, "A"),
        ("pd_max_w", None, "W"),
    ),
    "relay": (
        ("contact_current_a", None, "A"),
        ("contact_voltage_dc_v", None, "V"),
        ("coil_voltage_max_v", None, "V"),
    ),
    "linear_regulator": (
        ("vin_abs_max_v", "Voltage - Supply", "V"),
        ("vin_recommended_v", None, "V"),
        ("iout_max_a", "Output Current", "A"),
        ("vin_vout_max_v", None, "V"),
        ("tj_operating_max_c", "Operating Temperature", "C"),
        ("tj_abs_max_c", None, "C"),
        ("theta_ja_c_per_w", None, "C/W"),
        ("iq_max_a", "standby current", "A"),
    ),
    "connector": (
        ("current_a", "Current Rating", "A"),
        ("voltage_working_v", "Voltage Rating (Max)", "V"),
        ("dwv_v", None, "V"),
        ("temp_max_c", "Operating Temperature", "C"),
    ),
}

# LED 结温核算所需的附加额定键（无立创库属性，缺失时按 profile 的 if_missing 策略处理）
_LED_THERMAL_RATING_SPECS: tuple[tuple[str, str | None, str], ...] = (
    ("tj_max_c", None, "C"),
    ("theta_ja_c_per_w", None, "C/W"),
)

_SI_PREFIXES: dict[str, float] = {
    "p": 1e-12,
    "n": 1e-9,
    "u": 1e-6,
    "µ": 1e-6,  # U+00B5
    "μ": 1e-6,  # U+03BC
    "m": 1e-3,
    "": 1.0,
    "k": 1e3,
    "M": 1e6,
}

_UNIT_RE = re.compile(
    r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([pnuµμmkM]?)(W|V|A)\s*$"
)
_TEMP_RANGE_RE = re.compile(
    r"^\s*[+-]?(?:\d+(?:\.\d*)?|\.\d+)\s*(?:℃|°C)?\s*~\s*"
    r"([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*(?:℃|°C)(?:\s*@.*)?\s*$"
)
_TEMP_SINGLE_RE = re.compile(
    r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*(?:℃|°C)(?:\s*@.*)?\s*$"
)


@dataclass(frozen=True)
class L3Result:
    """L3 降额判定结果。"""

    status: Literal["PASS", "WARN", "FAIL", "ERROR"]
    reasons: list[str]
    conditionals: list[str]
    details: dict[str, Any]


def _builtin_profile_resource(name: str) -> Any:
    return resources.files("boardproof") / "profiles" / f"{name}.yaml"


def profile_path(name: str) -> Path:
    """返回包内降额 profile 文件路径（profiles/<name>.yaml）。"""
    return Path(str(_builtin_profile_resource(name)))


def _safe_artifact_stem(path: Path) -> str:
    stem = path.stem.strip()
    if stem and stem not in (".", "..") and "/" not in stem and "\\" not in stem:
        return stem
    fallback = path.name.strip()
    if fallback and fallback not in (".", "..") and "/" not in fallback and "\\" not in fallback:
        return fallback
    return "custom"


def resolve_profile(profile: str | Path | ResolvedProfile | None = None) -> ResolvedProfile:
    """解析 --profile 参数（内置名 desktop/strict 或 YAML 文件路径）；失败不静默回退 desktop。"""
    if isinstance(profile, ResolvedProfile):
        return profile

    if profile is None:
        raw_val: str | Path = DEFAULT_PROFILE
    else:
        raw_val = profile

    is_path_obj = isinstance(raw_val, Path)
    raw_str = str(raw_val)
    stripped = raw_str.strip()
    if not stripped:
        supported = "、".join(BUILTIN_PROFILES)
        return ResolvedProfile(
            raw=raw_str,
            name=raw_str,
            path=None,
            is_builtin=False,
            artifact_name=None,
            sha256=None,
            error=f"profile 名称或路径不能为空（内置仅支持：{supported}）",
        )

    if (not is_path_obj) and stripped in BUILTIN_PROFILES:
        builtin_file = profile_path(stripped).expanduser().resolve()
        if not builtin_file.is_file():
            return ResolvedProfile(
                raw=raw_str,
                name=stripped,
                path=builtin_file,
                is_builtin=True,
                artifact_name=None,
                sha256=None,
                error=f"内置 profile 文件缺失：{builtin_file}",
            )
        try:
            sha256 = hashlib.sha256(builtin_file.read_bytes()).hexdigest()
        except OSError as exc:
            return ResolvedProfile(
                raw=raw_str,
                name=stripped,
                path=builtin_file,
                is_builtin=True,
                artifact_name=None,
                sha256=None,
                error=f"读取内置 profile「{stripped}」失败：{exc}",
            )
        return ResolvedProfile(
            raw=raw_str,
            name=stripped,
            path=builtin_file,
            is_builtin=True,
            artifact_name=f"profile_{stripped}.yaml",
            sha256=sha256,
            error=None,
        )

    candidate = raw_val.expanduser() if is_path_obj else Path(stripped).expanduser()
    if candidate.is_file():
        resolved = candidate.resolve()
        try:
            sha256 = hashlib.sha256(resolved.read_bytes()).hexdigest()
        except OSError as exc:
            return ResolvedProfile(
                raw=raw_str,
                name=str(resolved),
                path=resolved,
                is_builtin=False,
                artifact_name=None,
                sha256=None,
                error=f"读取 profile 文件失败（{resolved}）：{exc}",
            )
        stem = _safe_artifact_stem(resolved)
        return ResolvedProfile(
            raw=raw_str,
            name=str(resolved),
            path=resolved,
            is_builtin=False,
            artifact_name=f"profile_{stem}.yaml",
            sha256=sha256,
            error=None,
        )

    looks_like_path = (
        is_path_obj
        or "/" in stripped
        or "\\" in stripped
        or stripped.startswith(".")
        or stripped.lower().endswith((".yaml", ".yml"))
    )
    if candidate.exists():
        resolved_dir = candidate.resolve()
        return ResolvedProfile(
            raw=raw_str,
            name=str(resolved_dir),
            path=resolved_dir,
            is_builtin=False,
            artifact_name=None,
            sha256=None,
            error=f"profile 路径不是普通文件：{resolved_dir}",
        )
    if looks_like_path:
        resolved_missing = candidate.resolve()
        return ResolvedProfile(
            raw=raw_str,
            name=str(resolved_missing),
            path=resolved_missing,
            is_builtin=False,
            artifact_name=None,
            sha256=None,
            error=f"profile 文件不存在：{resolved_missing}",
        )

    supported = "、".join(BUILTIN_PROFILES)
    return ResolvedProfile(
        raw=raw_str,
        name=stripped,
        path=None,
        is_builtin=False,
        artifact_name=None,
        sha256=None,
        error=f"未知的内置 profile「{stripped}」（内置仅支持：{supported}），且未找到对应 YAML 文件",
    )


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def _fmt_num(val: float) -> str:
    return f"{val:.4g}"


def _fmt_ratio(val: float | None) -> str:
    if val is None:
        return "∞"
    return f"{val:.4g}"


def _fmt_mult(val: float | None) -> str:
    if val is None:
        return "∞"
    return f"{val:.1f}"


def _fmt_rated_ratio(val: float | None) -> str:
    if val is None:
        return "∞"
    if val == 0 or val >= 0.01:
        return f"{val:.2f}"
    return f"{val:.4g}"


def _build_profile_source(
    entry: dict[str, Any],
    *,
    category_choice: str | None = None,
) -> dict[str, Any]:
    src = entry.get("source")
    out: dict[str, Any] = copy.deepcopy(src) if isinstance(src, dict) else {}
    choice = entry.get("desktop_choice")
    if isinstance(choice, str) and choice:
        out["desktop_choice"] = choice
    elif category_choice:
        out["desktop_choice"] = category_choice
    for reason_key in ("reason", "reason_t", "reason_r", "reason_l"):
        reason_val = entry.get(reason_key)
        if isinstance(reason_val, str) and reason_val.strip():
            out[reason_key] = reason_val
    return out


def _load_profile(
    custom_path: Path | ResolvedProfile | None,
) -> tuple[dict[str, Any] | None, dict[str, Any], list[str]]:
    """读取并校验降额 profile，返回 (profile_dict, profile_meta, errors)。"""
    meta: dict[str, Any] = {
        "name": None,
        "path": None,
        "sha256": None,
        "boundary": None,
        "reference": None,
    }
    if isinstance(custom_path, ResolvedProfile):
        meta["name"] = custom_path.name
        meta["path"] = str(custom_path.path) if custom_path.path is not None else None
        meta["sha256"] = custom_path.sha256
        if custom_path.error is not None or custom_path.path is None:
            err = custom_path.error or f"无效的 profile：{custom_path.raw}"
            return None, meta, [f"[L3] {err}"]
        target_path: Path | None = custom_path.path
    else:
        target_path = custom_path

    try:
        if target_path is None:
            res = _builtin_profile_resource(DEFAULT_PROFILE)
            raw_bytes = res.read_bytes()
            meta["path"] = str(res.resolve()) if isinstance(res, Path) else str(res)
        else:
            resolved = Path(target_path).expanduser().resolve()
            meta["path"] = str(resolved)
            raw_bytes = resolved.read_bytes()
    except Exception as exc:
        return None, meta, [f"[L3] 读取降额 profile 失败：{exc}"]

    meta["sha256"] = hashlib.sha256(raw_bytes).hexdigest()
    try:
        data = yaml.safe_load(raw_bytes.decode("utf-8"))
    except Exception as exc:
        return None, meta, [f"[L3] 解析降额 profile YAML 失败：{exc}"]

    if not isinstance(data, dict):
        return None, meta, ["[L3] 降额 profile 顶层必须为 YAML 映射"]

    errors: list[str] = []
    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        errors.append("[L3] 降额 profile 缺少有效字段 name")
    else:
        meta["name"] = name.strip()

    boundary = data.get("boundary")
    if boundary not in ("absolute", "derated"):
        errors.append(
            "[L3] 降额 profile 缺少或非法字段 boundary（仅支持 absolute/derated）"
        )
    else:
        meta["boundary"] = boundary

    if isinstance(data.get("reference"), dict):
        meta["reference"] = copy.deepcopy(data["reference"])

    ambient = data.get("ambient_c")
    if not isinstance(ambient, dict) or not _is_number(ambient.get("value")):
        errors.append("[L3] 降额 profile 缺少有效数值字段 ambient_c.value")

    _validate_profile_sections(data, errors)
    if errors:
        return None, meta, errors
    return data, meta, []


def _require_dict(
    parent: dict[str, Any], key: str, path_prefix: str, errors: list[str]
) -> dict[str, Any] | None:
    val = parent.get(key)
    if not isinstance(val, dict):
        errors.append(f"[L3] 降额 profile 缺少映射字段 {path_prefix}{key}")
        return None
    return val


def _require_number(
    parent: dict[str, Any],
    key: str,
    path_prefix: str,
    errors: list[str],
    *,
    positive: bool = False,
) -> float | None:
    val = parent.get(key)
    if not _is_number(val) or (positive and val <= 0):
        errors.append(f"[L3] 降额 profile 缺少或非法数值字段 {path_prefix}{key}")
        return None
    return float(val)


def _require_bool(
    parent: dict[str, Any], key: str, path_prefix: str, errors: list[str]
) -> bool | None:
    val = parent.get(key)
    if not isinstance(val, bool):
        errors.append(f"[L3] 降额 profile 缺少或非法布尔字段 {path_prefix}{key}")
        return None
    return val


def _require_nonempty_str(
    parent: dict[str, Any], key: str, path_prefix: str, errors: list[str]
) -> str | None:
    val = parent.get(key)
    if not isinstance(val, str) or not val.strip():
        errors.append(f"[L3] 降额 profile 缺少或非法非空字符串字段 {path_prefix}{key}")
        return None
    return val.strip()


def _validate_profile_sections(data: dict[str, Any], errors: list[str]) -> None:
    # resistor
    res = _require_dict(data, "resistor", "", errors)
    if res is not None:
        pwr = _require_dict(res, "power", "resistor.", errors)
        if pwr is not None:
            _require_number(pwr, "factor", "resistor.power.", errors, positive=True)
        pt = _require_dict(res, "power_temperature", "resistor.", errors)
        if pt is not None:
            t1 = _require_number(pt, "t1_c", "resistor.power_temperature.", errors)
            t2 = _require_number(pt, "t2_c", "resistor.power_temperature.", errors)
            if t1 is not None and t2 is not None and t2 <= t1:
                errors.append("[L3] 降额 profile 中 resistor.power_temperature.t2_c 必须大于 t1_c")
        vol = _require_dict(res, "voltage", "resistor.", errors)
        if vol is not None:
            _require_number(vol, "factor", "resistor.voltage.", errors, positive=True)
            _require_bool(vol, "sqrt_power_resistance", "resistor.voltage.", errors)

    # capacitor
    cap = _require_dict(data, "capacitor", "", errors)
    if cap is not None:
        cvol = _require_dict(cap, "voltage", "capacitor.", errors)
        if cvol is not None:
            _require_number(cvol, "factor", "capacitor.voltage.", errors, positive=True)
        mamb = _require_dict(cap, "max_ambient", "capacitor.", errors)
        if mamb is not None:
            _require_number(mamb, "value", "capacitor.max_ambient.", errors)
        lv = _require_dict(cap, "low_voltage_min_rating", "capacitor.", errors)
        if lv is not None:
            enabled = _require_bool(lv, "enabled", "capacitor.low_voltage_min_rating.", errors)
            if enabled:
                _require_number(
                    lv, "below_v", "capacitor.low_voltage_min_rating.", errors, positive=True
                )
                _require_number(
                    lv,
                    "min_rated_v",
                    "capacitor.low_voltage_min_rating.",
                    errors,
                    positive=True,
                )

    # led
    led = _require_dict(data, "led", "", errors)
    if led is not None:
        for k in ("forward_current", "reverse_voltage", "power"):
            sub = _require_dict(led, k, "led.", errors)
            if sub is not None:
                _require_number(sub, "factor", f"led.{k}.", errors, positive=True)
        jt = _require_dict(led, "junction_temperature", "led.", errors)
        if jt is not None:
            _require_number(jt, "factor", "led.junction_temperature.", errors, positive=True)
            _require_number(jt, "cap_c", "led.junction_temperature.", errors)
            _require_number(jt, "below_rated_c", "led.junction_temperature.", errors)
            if jt.get("if_missing") not in ("unchecked", "error"):
                errors.append(
                    "[L3] 降额 profile 缺少或非法字段 led.junction_temperature.if_missing（仅支持 unchecked/error）"
                )
        amb = _require_dict(led, "ambient_check", "led.", errors)
        if amb is not None:
            _require_bool(amb, "enabled", "led.ambient_check.", errors)

    # linear_regulator
    ldo = _require_dict(data, "linear_regulator", "", errors)
    if ldo is not None:
        iv = _require_dict(ldo, "input_voltage", "linear_regulator.", errors)
        if iv is not None:
            _require_number(iv, "factor", "linear_regulator.input_voltage.", errors, positive=True)
            if iv.get("basis") not in ("recommended", "abs_max"):
                errors.append(
                    "[L3] 降额 profile 缺少或非法字段 linear_regulator.input_voltage.basis（仅支持 recommended/abs_max）"
                )
        oc = _require_dict(ldo, "output_current", "linear_regulator.", errors)
        if oc is not None:
            _require_number(
                oc, "factor", "linear_regulator.output_current.", errors, positive=True
            )
        jt = _require_dict(ldo, "junction_temperature", "linear_regulator.", errors)
        if jt is not None:
            _require_number(
                jt, "factor", "linear_regulator.junction_temperature.", errors, positive=True
            )
            _require_number(jt, "cap_c", "linear_regulator.junction_temperature.", errors)
        vv = _require_dict(ldo, "vin_vout", "linear_regulator.", errors)
        if vv is not None:
            _require_number(vv, "factor", "linear_regulator.vin_vout.", errors, positive=True)

    # connector
    conn = _require_dict(data, "connector", "", errors)
    if conn is not None:
        cv = _require_dict(conn, "voltage", "connector.", errors)
        if cv is not None:
            mode = cv.get("mode")
            if mode not in ("dwv_only", "lower_of"):
                errors.append(
                    "[L3] 降额 profile 缺少或非法字段 connector.voltage.mode（仅支持 dwv_only/lower_of）"
                )
            _require_number(cv, "dwv_fraction", "connector.voltage.", errors, positive=True)
            if mode == "lower_of":
                _require_number(
                    cv, "working_fraction", "connector.voltage.", errors, positive=True
                )
        cc = _require_dict(conn, "current", "connector.", errors)
        if cc is not None:
            cmode = cc.get("mode")
            if cmode not in ("manufacturer_rating", "wire_table"):
                errors.append(
                    "[L3] 降额 profile 缺少或非法字段 connector.current.mode（仅支持 manufacturer_rating/wire_table）"
                )
            elif cmode == "manufacturer_rating":
                _require_number(cc, "factor", "connector.current.", errors, positive=True)
        ct = _require_dict(conn, "temperature", "connector.", errors)
        if ct is not None:
            dc = _require_number(ct, "derate_c", "connector.temperature.", errors)
            if dc is not None and dc < 0:
                errors.append("[L3] 降额 profile 中 connector.temperature.derate_c 不能为负")

    # diode
    diode = _require_dict(data, "diode", "", errors)
    if diode is not None:
        for k in ("forward_current", "reverse_voltage", "power"):
            sub = _require_dict(diode, k, "diode.", errors)
            if sub is not None:
                _require_number(sub, "factor", f"diode.{k}.", errors, positive=True)
                _require_nonempty_str(sub, "reason", f"diode.{k}.", errors)
        djt = _require_dict(diode, "junction_temperature", "diode.", errors)
        if djt is not None:
            _require_number(
                djt, "factor", "diode.junction_temperature.", errors, positive=True
            )
            _require_number(djt, "cap_c", "diode.junction_temperature.", errors)
            _require_number(djt, "below_rated_c", "diode.junction_temperature.", errors)
            if djt.get("if_missing") not in ("unchecked", "error"):
                errors.append(
                    "[L3] 降额 profile 缺少或非法字段 diode.junction_temperature.if_missing（仅支持 unchecked/error）"
                )
            _require_nonempty_str(djt, "reason", "diode.junction_temperature.", errors)
        dsc = _require_dict(diode, "surge_current", "diode.", errors)
        if dsc is not None:
            _require_number(dsc, "factor", "diode.surge_current.", errors, positive=True)
            if dsc.get("check") not in ("unchecked", "skip"):
                errors.append(
                    "[L3] 降额 profile 缺少或非法字段 diode.surge_current.check（仅支持 unchecked/skip）"
                )
            _require_nonempty_str(dsc, "reason", "diode.surge_current.", errors)

    # relay
    relay = _require_dict(data, "relay", "", errors)
    if relay is not None:
        rcc = _require_dict(relay, "contact_current", "relay.", errors)
        if rcc is not None:
            _require_number(
                rcc, "factor_t", "relay.contact_current.", errors, positive=True
            )
            _require_number(
                rcc, "factor_r", "relay.contact_current.", errors, positive=True
            )
            _require_number(
                rcc, "factor_l", "relay.contact_current.", errors, positive=True
            )
            _require_nonempty_str(rcc, "reason_t", "relay.contact_current.", errors)
            _require_nonempty_str(rcc, "reason_r", "relay.contact_current.", errors)
            _require_nonempty_str(rcc, "reason_l", "relay.contact_current.", errors)
        rcv_contact = _require_dict(relay, "contact_voltage", "relay.", errors)
        if rcv_contact is not None:
            _require_number(
                rcv_contact, "factor", "relay.contact_voltage.", errors, positive=True
            )
            _require_nonempty_str(rcv_contact, "reason", "relay.contact_voltage.", errors)
        rcv_coil = _require_dict(relay, "coil_voltage", "relay.", errors)
        if rcv_coil is not None:
            _require_number(
                rcv_coil, "factor", "relay.coil_voltage.", errors, positive=True
            )
            _require_nonempty_str(rcv_coil, "reason", "relay.coil_voltage.", errors)


def _parse_attr_value(raw: str, unit_kind: str) -> float | None:
    """按期望单位类型解析立创库属性字符串，失败返回 None。"""
    text = raw.strip()
    if not text:
        return None
    if unit_kind in ("W", "V", "A"):
        m = _UNIT_RE.match(text)
        if not m:
            return None
        num_str, prefix, unit = m.groups()
        if unit != unit_kind:
            return None
        val = float(num_str) * _SI_PREFIXES[prefix]
        if not math.isfinite(val) or val <= 0:
            return None
        return val
    if unit_kind == "C":
        m = _TEMP_RANGE_RE.match(text)
        if m:
            val = float(m.group(1))
            return val if math.isfinite(val) else None
        m = _TEMP_SINGLE_RE.match(text)
        if m:
            val = float(m.group(1))
            return val if math.isfinite(val) else None
        return None
    return None


def _resolve_rating(
    des: str,
    props: dict[str, Any],
    spec_ratings: dict[str, Any],
    key: str,
    attr_name: str | None,
    unit_kind: str,
    rating_notes: list[str],
    errors: list[str],
    *,
    required: bool = True,
) -> tuple[float | None, dict[str, Any] | None]:
    """按「先立创库属性、再 spec 回落」解析单个额定值。"""
    attr_val: float | None = None
    raw_attr_str: str | None = None
    if attr_name is not None and attr_name in props:
        raw_val = props.get(attr_name)
        if isinstance(raw_val, str) and raw_val.strip():
            raw_attr_str = raw_val
            parsed = _parse_attr_value(raw_val, unit_kind)
            if parsed is not None:
                attr_val = parsed
            else:
                rating_notes.append(
                    f"元件 {des} 额定 {key}：立创库属性「{attr_name}」值「{raw_val}」无法解析，回落 spec"
                )

    spec_val: float | None = None
    spec_source: Any = None
    if key in spec_ratings:
        entry = spec_ratings[key]
        if not isinstance(entry, dict) or not _is_number(entry.get("value")):
            errors.append(f"[L3] 元件 {des} 在 spec 中的额定值 {key} 缺少有效数值")
            return None, None
        spec_val = float(entry["value"])
        spec_source = entry.get("source")

    if attr_val is not None:
        if spec_val is not None:
            denom = max(abs(attr_val), abs(spec_val))
            if denom > 0 and abs(attr_val - spec_val) / denom > 1e-9:
                rating_notes.append(
                    f"元件 {des} 额定 {key}：立创库属性 {attr_val:g}（{raw_attr_str}）与 spec {spec_val:g} 不一致，按规则采用立创库属性"
                )
        record = {
            "value": attr_val,
            "from": "lcsc_attr",
            "attr": attr_name,
            "raw": raw_attr_str,
        }
        return attr_val, record

    if spec_val is not None:
        record = {
            "value": spec_val,
            "from": "spec",
            "source": copy.deepcopy(spec_source),
        }
        return spec_val, record

    if required:
        errors.append(f"[L3] 元件 {des} 缺少额定值 {key}（立创库属性与 spec 均无）")
    return None, None


def _parse_enet_components(
    enet_text: str | None,
) -> tuple[dict[str, dict[str, Any]] | None, list[str]]:
    """解析 .enet JSON，返回 {designator: {"props": dict, "pin_nets": list[str]}}。"""
    if not isinstance(enet_text, str) or not enet_text.strip():
        return None, ["[L3] 缺少 .enet 网表数据"]
    try:
        obj = json.loads(enet_text)
    except Exception as exc:
        return None, [f"[L3] .enet 网表不是合法 JSON：{exc}"]
    if not isinstance(obj, dict):
        return None, ["[L3] .enet 网表顶层必须为 JSON 对象"]

    comps_raw = obj.get("components")
    if not isinstance(comps_raw, dict) or not comps_raw:
        return None, ["[L3] .enet 网表缺少有效的 components 字段"]

    result: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    for comp_id, comp in comps_raw.items():
        if not isinstance(comp, dict):
            errors.append(f"[L3] .enet 元件 {comp_id} 结构非法")
            continue
        props = comp.get("props")
        if not isinstance(props, dict):
            errors.append(f"[L3] .enet 元件 {comp_id} 缺少 props 字段")
            continue
        des = props.get("Designator")
        if not isinstance(des, str) or not des.strip():
            errors.append(f"[L3] .enet 元件 {comp_id} 缺少 Designator")
            continue
        des = des.strip()
        if des in result:
            errors.append(f"[L3] .enet 中存在重复位号：{des}")
            continue
        pin_nets: list[str] = []
        pin_map = comp.get("pinInfoMap")
        if isinstance(pin_map, dict):
            for pin_info in pin_map.values():
                if isinstance(pin_info, dict):
                    net = pin_info.get("net")
                    if isinstance(net, str) and net.strip():
                        pin_nets.append(net.strip())
        result[des] = {"props": props, "pin_nets": pin_nets}

    if errors:
        return None, errors
    return result, []


def _validate_l2_points(
    l2_result: L2Result | None,
) -> tuple[list[dict[str, Any]] | None, dict[str, dict[str, Any]], list[str]]:
    """校验 L2 结果并返回 (points, models_by_designator, errors)。"""
    err_msg = "[L3] 上游 L2 未产出完整工作点，无法取工作应力"
    if l2_result is None or l2_result.status == "ERROR":
        return None, {}, [err_msg]
    l2_details = l2_result.details
    if not isinstance(l2_details, dict):
        return None, {}, [err_msg]
    points = l2_details.get("points")
    if not isinstance(points, list) or not points:
        return None, {}, [err_msg]

    for pt in points:
        if not isinstance(pt, dict):
            return None, {}, [err_msg]
        if "error" in pt:
            return None, {}, [err_msg]
        if not _is_number(pt.get("vin_v")):
            return None, {}, [err_msg]
        op = pt.get("op")
        if not isinstance(op, dict):
            return None, {}, [err_msg]
        if not isinstance(op.get("nodes"), dict) or not isinstance(op.get("elements"), dict):
            return None, {}, [err_msg]

    models_map: dict[str, dict[str, Any]] = {}
    models_raw = l2_details.get("models")
    if isinstance(models_raw, list):
        for item in models_raw:
            if isinstance(item, dict) and isinstance(item.get("designator"), str):
                models_map[item["designator"]] = item

    return points, models_map, []


def _worst_of(
    points: list[dict[str, Any]],
    extractor: Callable[[dict[str, Any]], float],
) -> tuple[float, float]:
    """在所有工况点上取最大值并记录首次出现时的 vin_v。"""
    best_val = extractor(points[0])
    best_vin = float(points[0]["vin_v"])
    for pt in points[1:]:
        val = extractor(pt)
        if val > best_val:
            best_val = val
            best_vin = float(pt["vin_v"])
    return best_val, best_vin


def _make_row(
    *,
    des: str,
    category: str,
    item: str,
    stress: float,
    unit: str,
    worst_vin_v: float | None,
    rated: float,
    derated_limit: float,
    factor: float | None,
    boundary: str,
    profile_name: str,
    profile_source: dict[str, Any],
    blockers: list[str],
    conditionals: list[str],
    stress_source: str = _STRESS_SOURCE,
    note: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if rated <= 0:
        ratio_to_rated: float | None = None
        over_rated = True
    else:
        ratio_to_rated = stress / rated
        over_rated = stress > rated

    if derated_limit <= 0:
        ratio_to_derated: float | None = None
        over_derated = True
    else:
        ratio_to_derated = stress / derated_limit
        over_derated = stress > derated_limit

    if over_rated:
        status = "OVER_RATED"
        blockers.append(
            f"[L3] {des} 的 {item} 应力 {_fmt_num(stress)} {unit} 超过额定 "
            f"{_fmt_num(rated)} {unit}（是额定的 {_fmt_mult(ratio_to_rated)} 倍，"
            f"应力比 {_fmt_ratio(ratio_to_rated)}）"
        )
    elif over_derated:
        if boundary == "absolute":
            status = "GRAY"
            conditionals.append(
                f"[L3] {des} 的 {item} 应力 {_fmt_num(stress)} {unit} 超过降额限 "
                f"{_fmt_num(derated_limit)} {unit} 但未超过额定 {_fmt_num(rated)} {unit}"
                f"（是降额限的 {_fmt_mult(ratio_to_derated)} 倍，"
                f"额定应力比 {_fmt_rated_ratio(ratio_to_rated)}）"
            )
        else:
            status = "OVER_DERATED"
            blockers.append(
                f"[L3] {des} 的 {item} 应力 {_fmt_num(stress)} {unit} 超过降额限 "
                f"{_fmt_num(derated_limit)} {unit}"
                f"（是降额限的 {_fmt_mult(ratio_to_derated)} 倍，profile={profile_name}）"
            )
    else:
        status = "PASS"

    row: dict[str, Any] = {
        "designator": des,
        "category": category,
        "item": item,
        "stress": stress,
        "unit": unit,
        "worst_vin_v": worst_vin_v,
        "rated": rated,
        "derated_limit": derated_limit,
        "factor": factor,
        "ratio_to_rated": ratio_to_rated,
        "ratio_to_derated": ratio_to_derated,
        "status": status,
        "stress_source": stress_source,
        "profile_source": profile_source,
    }
    if note is not None:
        row["note"] = note
    if extra:
        row.update(extra)
    return row


def run(
    enet_text: str | None,
    spec_path: Path | None,
    l2_result: L2Result,
    profile_path: Path | ResolvedProfile | None = None,
) -> L3Result:
    """执行 L3 降额判定并返回 L3Result。"""
    rows: list[dict[str, Any]] = []
    unchecked: list[dict[str, Any]] = []
    ratings_record: dict[str, dict[str, Any]] = {}
    rating_notes: list[str] = []
    skipped_rules: list[dict[str, Any]] = []

    def _base_details(
        prof_meta: dict[str, Any],
        amb: float | None,
        sp: Path | None,
        s_sha: str | None,
    ) -> dict[str, Any]:
        return {
            "profile": prof_meta,
            "ambient_c": amb,
            "spec_path": str(sp) if sp is not None else None,
            "spec_sha256": s_sha,
            "stress_source": _STRESS_SOURCE,
            "rows": rows,
            "unchecked": unchecked,
            "ratings": ratings_record,
            "rating_notes": rating_notes,
            "skipped_rules": skipped_rules,
        }

    # 1. 读取并校验 profile
    prof, prof_meta, prof_errors = _load_profile(profile_path)
    resolved_spec: Path | None = (
        Path(spec_path).expanduser().resolve() if spec_path is not None else None
    )
    if prof_errors or prof is None:
        return L3Result(
            status="ERROR",
            reasons=prof_errors,
            conditionals=[],
            details=_base_details(prof_meta, None, resolved_spec, None),
        )

    ambient_c = float(prof["ambient_c"]["value"])
    boundary: str = prof["boundary"]
    prof_name: str = prof_meta["name"]

    # 2. 读取并校验 spec 的 l3 段
    if resolved_spec is None:
        return L3Result(
            status="ERROR",
            reasons=["[L3] 缺少验收规格文件 acceptance_spec.yaml"],
            conditionals=[],
            details=_base_details(prof_meta, ambient_c, None, None),
        )
    try:
        spec_bytes = resolved_spec.read_bytes()
    except Exception as exc:
        return L3Result(
            status="ERROR",
            reasons=[f"[L3] 读取验收规格文件失败：{exc}"],
            conditionals=[],
            details=_base_details(prof_meta, ambient_c, resolved_spec, None),
        )
    spec_sha256 = hashlib.sha256(spec_bytes).hexdigest()
    try:
        spec_doc = yaml.safe_load(spec_bytes.decode("utf-8"))
    except Exception as exc:
        return L3Result(
            status="ERROR",
            reasons=[f"[L3] 解析验收规格文件 YAML 失败：{exc}"],
            conditionals=[],
            details=_base_details(prof_meta, ambient_c, resolved_spec, spec_sha256),
        )
    if not isinstance(spec_doc, dict):
        return L3Result(
            status="ERROR",
            reasons=["[L3] acceptance_spec.yaml 顶层必须为 YAML 映射"],
            conditionals=[],
            details=_base_details(prof_meta, ambient_c, resolved_spec, spec_sha256),
        )
    l3_spec = spec_doc.get("l3")
    if not isinstance(l3_spec, dict):
        return L3Result(
            status="ERROR",
            reasons=["[L3] acceptance_spec.yaml 缺少 l3 段"],
            conditionals=[],
            details=_base_details(prof_meta, ambient_c, resolved_spec, spec_sha256),
        )
    parts_spec = l3_spec.get("parts")
    if not isinstance(parts_spec, dict) or not parts_spec:
        return L3Result(
            status="ERROR",
            reasons=["[L3] acceptance_spec.yaml 缺少 l3.parts 映射"],
            conditionals=[],
            details=_base_details(prof_meta, ambient_c, resolved_spec, spec_sha256),
        )

    # 3. 解析 .enet
    enet_comps, enet_errors = _parse_enet_components(enet_text)
    if enet_errors or enet_comps is None:
        return L3Result(
            status="ERROR",
            reasons=enet_errors,
            conditionals=[],
            details=_base_details(prof_meta, ambient_c, resolved_spec, spec_sha256),
        )

    # 4. 校验上游 L2 工作点
    points, models_map, l2_errors = _validate_l2_points(l2_result)
    if l2_errors or points is None:
        return L3Result(
            status="ERROR",
            reasons=l2_errors,
            conditionals=[],
            details=_base_details(prof_meta, ambient_c, resolved_spec, spec_sha256),
        )

    # 5. 校验位号映射、类别、额定值与 L2 数据完整性（任一缺失均判层 ERROR，不出判定行）
    errors: list[str] = []
    designators = sorted(enet_comps.keys())
    categories: dict[str, str] = {}

    for des in designators:
        ps = parts_spec.get(des)
        if not isinstance(ps, dict) or not isinstance(ps.get("category"), str) or not ps["category"].strip():
            errors.append(f"[L3] 元件 {des} 缺少降额类别映射")
            continue
        cat = ps["category"].strip()
        if cat not in _SUPPORTED_CATEGORIES:
            errors.append(f"[L3] 元件 {des} 的降额类别不支持：{cat}")
            continue
        categories[des] = cat

    for spec_des in sorted(str(k) for k in parts_spec.keys()):
        if spec_des not in enet_comps:
            errors.append(f"[L3] spec l3.parts 中的元件 {spec_des} 在 .enet 网表中不存在")

    if errors:
        return L3Result(
            status="ERROR",
            reasons=errors,
            conditionals=[],
            details=_base_details(prof_meta, ambient_c, resolved_spec, spec_sha256),
        )

    resolved_ratings: dict[str, dict[str, float]] = {}
    resolved_operating: dict[str, dict[str, dict[str, Any]]] = {}
    resistor_ohms: dict[str, float] = {}

    for des in designators:
        cat = categories[des]
        props = enet_comps[des]["props"]
        raw_spec_ratings = parts_spec[des].get("ratings")
        if raw_spec_ratings is None:
            spec_ratings: dict[str, Any] = {}
        elif isinstance(raw_spec_ratings, dict):
            spec_ratings = raw_spec_ratings
        else:
            errors.append(f"[L3] 元件 {des} 在 spec 中的 ratings 必须为映射")
            continue

        part_operating: dict[str, dict[str, Any]] = {}
        raw_operating = parts_spec[des].get("operating")
        if raw_operating is not None:
            if not isinstance(raw_operating, dict):
                errors.append(f"[L3] 元件 {des} 在 spec 中的 operating 必须为映射")
            else:
                for op_key, op_entry in raw_operating.items():
                    if not isinstance(op_entry, dict):
                        errors.append(
                            f"[L3] 元件 {des} 在 spec 中的 operating.{op_key} 必须为映射"
                        )
                        continue
                    op_val = op_entry.get("value")
                    op_src = op_entry.get("source")
                    op_ok = True
                    if not _is_number(op_val) or float(op_val) < 0:
                        errors.append(
                            f"[L3] 元件 {des} 在 spec 中的 operating.{op_key}.value 必须为有限非负数"
                        )
                        op_ok = False
                    if not isinstance(op_src, str) or not op_src.strip():
                        errors.append(
                            f"[L3] 元件 {des} 在 spec 中的 operating.{op_key}.source 必须为非空字符串"
                        )
                        op_ok = False
                    if op_ok:
                        part_operating[str(op_key)] = {
                            "value": float(op_val),
                            "source": op_src.strip(),
                        }
        if cat == "relay":
            for req_op_key in ("contact_current_a", "contact_voltage_v"):
                if (
                    raw_operating is None
                    or (isinstance(raw_operating, dict) and req_op_key not in raw_operating)
                ):
                    errors.append(
                        f"[L3] 继电器 {des} 缺少必需字段 operating.{req_op_key}"
                    )
        resolved_operating[des] = part_operating

        part_vals: dict[str, float] = {}
        part_rec: dict[str, Any] = {}

        for key, attr_name, unit_kind in _CATEGORY_RATING_SPECS[cat]:
            val, rec = _resolve_rating(
                des,
                props,
                spec_ratings,
                key,
                attr_name,
                unit_kind,
                rating_notes,
                errors,
                required=True,
            )
            if val is not None and rec is not None:
                part_vals[key] = val
                part_rec[key] = rec

        if cat in ("led", "diode"):
            jt_required = prof[cat]["junction_temperature"]["if_missing"] != "unchecked"
            for key, attr_name, unit_kind in _LED_THERMAL_RATING_SPECS:
                val, rec = _resolve_rating(
                    des,
                    props,
                    spec_ratings,
                    key,
                    attr_name,
                    unit_kind,
                    rating_notes,
                    errors,
                    required=jt_required,
                )
                if val is not None and rec is not None:
                    part_vals[key] = val
                    part_rec[key] = rec

        resolved_ratings[des] = part_vals
        ratings_record[des] = part_rec

        # 校验 L2 工作点与模型数据是否齐全
        if cat == "resistor":
            model_entry = models_map.get(des)
            r_val = (
                model_entry.get("params", {}).get("value")
                if isinstance(model_entry, dict) and isinstance(model_entry.get("params"), dict)
                else None
            )
            if not _is_number(r_val) or float(r_val) <= 0:
                errors.append(f"[L3] 元件 {des} 在 L2 models 中缺少有效阻值")
            else:
                resistor_ohms[des] = float(r_val)
            for pt in points:
                elem = pt["op"]["elements"].get(des)
                if not isinstance(elem, dict) or not _is_number(elem.get("p")) or not _is_number(elem.get("v")):
                    errors.append(f"[L3] 元件 {des} 在 L2 工作点中缺失")
                    break
        elif cat == "capacitor":
            for pt in points:
                elem = pt["op"]["elements"].get(des)
                if not isinstance(elem, dict) or not _is_number(elem.get("v")):
                    errors.append(f"[L3] 元件 {des} 在 L2 工作点中缺失")
                    break
        elif cat in ("led", "diode"):
            for pt in points:
                elem = pt["op"]["elements"].get(des)
                if (
                    not isinstance(elem, dict)
                    or not _is_number(elem.get("v"))
                    or not _is_number(elem.get("i"))
                    or not _is_number(elem.get("p"))
                ):
                    errors.append(f"[L3] 元件 {des} 在 L2 工作点中缺失")
                    break
        elif cat == "relay":
            for pt in points:
                elem = pt["op"]["elements"].get(des)
                if (
                    not isinstance(elem, dict)
                    or elem.get("kind") != "relay_coil"
                    or not _is_number(elem.get("v"))
                ):
                    errors.append(
                        f"[L3] 继电器 {des} 在 L2 工作点中缺失或模型类型不是 relay_coil"
                    )
                    break
        elif cat == "linear_regulator":
            for pt in points:
                elem = pt["op"]["elements"].get(des)
                if (
                    not isinstance(elem, dict)
                    or not _is_number(elem.get("v_in"))
                    or not _is_number(elem.get("v_out"))
                    or not _is_number(elem.get("i_out"))
                ):
                    errors.append(f"[L3] 元件 {des} 在 L2 工作点中缺失")
                    break
        elif cat == "connector":
            if "voltage_v" not in part_operating:
                pin_nets = enet_comps[des]["pin_nets"]
                if not pin_nets:
                    errors.append(f"[L3] 连接器 {des} 缺少引脚网络信息")
                else:
                    missing_net: str | None = None
                    for pt in points:
                        nodes = pt["op"]["nodes"]
                        for net in pin_nets:
                            if net not in nodes or not _is_number(nodes[net]):
                                missing_net = net
                                break
                        if missing_net is not None:
                            break
                    if missing_net is not None:
                        errors.append(
                            f"[L3] 连接器 {des} 的引脚网络「{missing_net}」不在 L2 工作点 nodes 中"
                        )

    if errors:
        return L3Result(
            status="ERROR",
            reasons=errors,
            conditionals=[],
            details=_base_details(prof_meta, ambient_c, resolved_spec, spec_sha256),
        )

    # 6. 逐元件、逐应力项判定
    blockers: list[str] = []
    conditionals: list[str] = []
    first_vin = float(points[0]["vin_v"])

    for des in designators:
        cat = categories[des]
        r_vals = resolved_ratings[des]

        if cat == "resistor":
            res_cfg = prof["resistor"]
            pwr_cfg = res_cfg["power"]
            pt_cfg = res_cfg["power_temperature"]
            vol_cfg = res_cfg["voltage"]

            t1 = float(pt_cfg["t1_c"])
            t2 = float(pt_cfg["t2_c"])
            if ambient_c <= t1:
                temp_factor = 1.0
            elif ambient_c >= t2:
                temp_factor = 0.0
            else:
                temp_factor = (t2 - ambient_c) / (t2 - t1)

            pwr_factor = float(pwr_cfg["factor"])
            pwr_rated = r_vals["power_w"]
            pwr_derated = pwr_factor * pwr_rated * temp_factor
            pwr_stress, pwr_vin = _worst_of(
                points, lambda pt, d=des: abs(float(pt["op"]["elements"][d]["p"]))
            )
            rows.append(
                _make_row(
                    des=des,
                    category=cat,
                    item="power",
                    stress=pwr_stress,
                    unit="W",
                    worst_vin_v=pwr_vin,
                    rated=pwr_rated,
                    derated_limit=pwr_derated,
                    factor=pwr_factor * temp_factor,
                    boundary=boundary,
                    profile_name=prof_name,
                    profile_source=_build_profile_source(pwr_cfg),
                    blockers=blockers,
                    conditionals=conditionals,
                )
            )

            v_factor = float(vol_cfg["factor"])
            v_rated = r_vals["voltage_max_v"]
            v_derated = v_factor * v_rated
            if vol_cfg["sqrt_power_resistance"]:
                v_derated = min(
                    v_derated,
                    math.sqrt(max(0.0, pwr_derated * resistor_ohms[des])),
                )
            v_stress, v_vin = _worst_of(
                points, lambda pt, d=des: abs(float(pt["op"]["elements"][d]["v"]))
            )
            rows.append(
                _make_row(
                    des=des,
                    category=cat,
                    item="voltage",
                    stress=v_stress,
                    unit="V",
                    worst_vin_v=v_vin,
                    rated=v_rated,
                    derated_limit=v_derated,
                    factor=v_factor,
                    boundary=boundary,
                    profile_name=prof_name,
                    profile_source=_build_profile_source(vol_cfg),
                    blockers=blockers,
                    conditionals=conditionals,
                )
            )

            rows.append(
                _make_row(
                    des=des,
                    category=cat,
                    item="ambient",
                    stress=ambient_c,
                    unit="°C",
                    worst_vin_v=first_vin,
                    rated=r_vals["temp_max_c"],
                    derated_limit=t2,
                    factor=None,
                    boundary=boundary,
                    profile_name=prof_name,
                    profile_source=_build_profile_source(pt_cfg),
                    blockers=blockers,
                    conditionals=conditionals,
                )
            )

        elif cat == "capacitor":
            cap_cfg = prof["capacitor"]
            v_cfg = cap_cfg["voltage"]
            amb_cfg = cap_cfg["max_ambient"]
            lv_cfg = cap_cfg["low_voltage_min_rating"]

            v_factor = float(v_cfg["factor"])
            v_rated = r_vals["voltage_v"]
            v_stress, v_vin = _worst_of(
                points, lambda pt, d=des: abs(float(pt["op"]["elements"][d]["v"]))
            )
            rows.append(
                _make_row(
                    des=des,
                    category=cat,
                    item="voltage",
                    stress=v_stress,
                    unit="V",
                    worst_vin_v=v_vin,
                    rated=v_rated,
                    derated_limit=v_factor * v_rated,
                    factor=v_factor,
                    boundary=boundary,
                    profile_name=prof_name,
                    profile_source=_build_profile_source(v_cfg),
                    blockers=blockers,
                    conditionals=conditionals,
                )
            )

            t_rated = r_vals["temp_max_c"]
            t_derated = min(float(amb_cfg["value"]), t_rated)
            rows.append(
                _make_row(
                    des=des,
                    category=cat,
                    item="ambient",
                    stress=ambient_c,
                    unit="°C",
                    worst_vin_v=first_vin,
                    rated=t_rated,
                    derated_limit=t_derated,
                    factor=None,
                    boundary=boundary,
                    profile_name=prof_name,
                    profile_source=_build_profile_source(amb_cfg),
                    blockers=blockers,
                    conditionals=conditionals,
                )
            )

            if lv_cfg["enabled"]:
                below_v = float(lv_cfg["below_v"])
                min_rated_v = float(lv_cfg["min_rated_v"])
                violated = v_stress < below_v and v_rated < min_rated_v
                lv_status = "OVER_DERATED" if violated else "PASS"
                if violated:
                    blockers.append(
                        f"[L3] {des} 的工作电压 {_fmt_num(v_stress)} V 低于 "
                        f"{_fmt_num(below_v)}V，额定 {_fmt_num(v_rated)}V 未达到 "
                        f"profile 要求的至少 {_fmt_num(min_rated_v)}V（硬条件）"
                    )
                rows.append(
                    {
                        "designator": des,
                        "category": cat,
                        "item": "low_voltage_min_rating",
                        "stress": v_rated,
                        "unit": "V",
                        "worst_vin_v": v_vin,
                        "rated": None,
                        "derated_limit": min_rated_v,
                        "factor": None,
                        "ratio_to_rated": None,
                        "ratio_to_derated": None,
                        "status": lv_status,
                        "stress_source": _STRESS_SOURCE,
                        "profile_source": _build_profile_source(lv_cfg),
                    }
                )
            else:
                skipped_rules.append(
                    {
                        "designator": des,
                        "category": cat,
                        "rule": "low_voltage_min_rating",
                        "desktop_choice": lv_cfg.get("desktop_choice"),
                        "profile_source": _build_profile_source(lv_cfg),
                    }
                )

        elif cat == "led":
            led_cfg = prof["led"]
            led_choice = (
                led_cfg.get("desktop_choice")
                if isinstance(led_cfg.get("desktop_choice"), str)
                else None
            )

            if_cfg = led_cfg["forward_current"]
            if_factor = float(if_cfg["factor"])
            if_rated = r_vals["if_max_a"]
            if_stress, if_vin = _worst_of(
                points,
                lambda pt, d=des: max(0.0, float(pt["op"]["elements"][d]["i"])),
            )
            rows.append(
                _make_row(
                    des=des,
                    category=cat,
                    item="forward_current",
                    stress=if_stress,
                    unit="A",
                    worst_vin_v=if_vin,
                    rated=if_rated,
                    derated_limit=if_factor * if_rated,
                    factor=if_factor,
                    boundary=boundary,
                    profile_name=prof_name,
                    profile_source=_build_profile_source(if_cfg, category_choice=led_choice),
                    blockers=blockers,
                    conditionals=conditionals,
                )
            )

            vr_cfg = led_cfg["reverse_voltage"]
            vr_factor = float(vr_cfg["factor"])
            vr_rated = r_vals["vr_max_v"]
            vr_stress, vr_vin = _worst_of(
                points,
                lambda pt, d=des: max(0.0, -float(pt["op"]["elements"][d]["v"])),
            )
            rows.append(
                _make_row(
                    des=des,
                    category=cat,
                    item="reverse_voltage",
                    stress=vr_stress,
                    unit="V",
                    worst_vin_v=vr_vin,
                    rated=vr_rated,
                    derated_limit=vr_factor * vr_rated,
                    factor=vr_factor,
                    boundary=boundary,
                    profile_name=prof_name,
                    profile_source=_build_profile_source(vr_cfg, category_choice=led_choice),
                    blockers=blockers,
                    conditionals=conditionals,
                )
            )

            pd_cfg = led_cfg["power"]
            pd_factor = float(pd_cfg["factor"])
            pd_rated = r_vals["pd_max_w"]
            pd_stress, pd_vin = _worst_of(
                points,
                lambda pt, d=des: max(0.0, float(pt["op"]["elements"][d]["p"])),
            )
            rows.append(
                _make_row(
                    des=des,
                    category=cat,
                    item="power",
                    stress=pd_stress,
                    unit="W",
                    worst_vin_v=pd_vin,
                    rated=pd_rated,
                    derated_limit=pd_factor * pd_rated,
                    factor=pd_factor,
                    boundary=boundary,
                    profile_name=prof_name,
                    profile_source=_build_profile_source(pd_cfg, category_choice=led_choice),
                    blockers=blockers,
                    conditionals=conditionals,
                )
            )

            amb_cfg = led_cfg["ambient_check"]
            if amb_cfg["enabled"]:
                t_rated = r_vals["temp_max_c"]
                rows.append(
                    _make_row(
                        des=des,
                        category=cat,
                        item="ambient",
                        stress=ambient_c,
                        unit="°C",
                        worst_vin_v=first_vin,
                        rated=t_rated,
                        derated_limit=t_rated,
                        factor=None,
                        boundary=boundary,
                        profile_name=prof_name,
                        profile_source=_build_profile_source(
                            amb_cfg, category_choice=led_choice
                        ),
                        blockers=blockers,
                        conditionals=conditionals,
                    )
                )

            jt_cfg = led_cfg["junction_temperature"]
            missing_thermal = [
                k for k in ("tj_max_c", "theta_ja_c_per_w") if k not in r_vals
            ]
            if missing_thermal:
                missing_str = "、".join(missing_thermal)
                msg = (
                    f"[L3] {des} 结温未检：器件手册未给出 Tjmax/热阻"
                    f"（缺 {missing_str}），不编造数值，也不视为通过"
                )
                conditionals.append(msg)
                unchecked.append(
                    {
                        "designator": des,
                        "item": "junction_temperature",
                        "reason": msg,
                    }
                )
            else:
                tj_max = r_vals["tj_max_c"]
                theta_ja = r_vals["theta_ja_c_per_w"]
                jt_factor = float(jt_cfg["factor"])
                jt_derated = min(
                    jt_factor * tj_max,
                    float(jt_cfg["cap_c"]),
                    tj_max - float(jt_cfg["below_rated_c"]),
                )
                tj_stress = ambient_c + pd_stress * theta_ja
                rows.append(
                    _make_row(
                        des=des,
                        category=cat,
                        item="junction_temperature",
                        stress=tj_stress,
                        unit="°C",
                        worst_vin_v=pd_vin,
                        rated=tj_max,
                        derated_limit=jt_derated,
                        factor=jt_factor,
                        boundary=boundary,
                        profile_name=prof_name,
                        profile_source=_build_profile_source(
                            jt_cfg, category_choice=led_choice
                        ),
                        blockers=blockers,
                        conditionals=conditionals,
                    )
                )

        elif cat == "diode":
            diode_cfg = prof["diode"]

            if_cfg = diode_cfg["forward_current"]
            if_factor = float(if_cfg["factor"])
            if_rated = r_vals["if_max_a"]
            if_stress, if_vin = _worst_of(
                points,
                lambda pt, d=des: max(0.0, float(pt["op"]["elements"][d]["i"])),
            )
            rows.append(
                _make_row(
                    des=des,
                    category=cat,
                    item="forward_current",
                    stress=if_stress,
                    unit="A",
                    worst_vin_v=if_vin,
                    rated=if_rated,
                    derated_limit=if_factor * if_rated,
                    factor=if_factor,
                    boundary=boundary,
                    profile_name=prof_name,
                    profile_source=_build_profile_source(if_cfg),
                    blockers=blockers,
                    conditionals=conditionals,
                )
            )

            vr_cfg = diode_cfg["reverse_voltage"]
            vr_factor = float(vr_cfg["factor"])
            vr_rated = r_vals["vr_max_v"]
            vr_stress, vr_vin = _worst_of(
                points,
                lambda pt, d=des: max(0.0, -float(pt["op"]["elements"][d]["v"])),
            )
            rows.append(
                _make_row(
                    des=des,
                    category=cat,
                    item="reverse_voltage",
                    stress=vr_stress,
                    unit="V",
                    worst_vin_v=vr_vin,
                    rated=vr_rated,
                    derated_limit=vr_factor * vr_rated,
                    factor=vr_factor,
                    boundary=boundary,
                    profile_name=prof_name,
                    profile_source=_build_profile_source(vr_cfg),
                    blockers=blockers,
                    conditionals=conditionals,
                )
            )

            pd_cfg = diode_cfg["power"]
            pd_factor = float(pd_cfg["factor"])
            pd_rated = r_vals["pd_max_w"]
            pd_stress, pd_vin = _worst_of(
                points,
                lambda pt, d=des: max(0.0, float(pt["op"]["elements"][d]["p"])),
            )
            rows.append(
                _make_row(
                    des=des,
                    category=cat,
                    item="power",
                    stress=pd_stress,
                    unit="W",
                    worst_vin_v=pd_vin,
                    rated=pd_rated,
                    derated_limit=pd_factor * pd_rated,
                    factor=pd_factor,
                    boundary=boundary,
                    profile_name=prof_name,
                    profile_source=_build_profile_source(pd_cfg),
                    blockers=blockers,
                    conditionals=conditionals,
                )
            )

            jt_cfg = diode_cfg["junction_temperature"]
            missing_thermal = [
                k for k in ("tj_max_c", "theta_ja_c_per_w") if k not in r_vals
            ]
            if missing_thermal:
                missing_str = "、".join(missing_thermal)
                msg = (
                    f"[L3] {des} 结温未检：器件手册未给出 Tjmax/热阻"
                    f"（缺 {missing_str}），不编造数值，也不视为通过"
                )
                conditionals.append(msg)
                unchecked.append(
                    {
                        "designator": des,
                        "item": "junction_temperature",
                        "reason": msg,
                        "profile_source": _build_profile_source(jt_cfg),
                    }
                )
            else:
                tj_max = r_vals["tj_max_c"]
                theta_ja = r_vals["theta_ja_c_per_w"]
                jt_factor = float(jt_cfg["factor"])
                jt_derated = min(
                    jt_factor * tj_max,
                    float(jt_cfg["cap_c"]),
                    tj_max - float(jt_cfg["below_rated_c"]),
                )
                tj_stress = ambient_c + pd_stress * theta_ja
                rows.append(
                    _make_row(
                        des=des,
                        category=cat,
                        item="junction_temperature",
                        stress=tj_stress,
                        unit="°C",
                        worst_vin_v=pd_vin,
                        rated=tj_max,
                        derated_limit=jt_derated,
                        factor=jt_factor,
                        boundary=boundary,
                        profile_name=prof_name,
                        profile_source=_build_profile_source(jt_cfg),
                        blockers=blockers,
                        conditionals=conditionals,
                    )
                )

            sc_cfg = diode_cfg["surge_current"]
            if sc_cfg.get("check") == "unchecked":
                sc_factor = float(sc_cfg["factor"])
                sc_source = _build_profile_source(sc_cfg)
                sc_msg = (
                    f"[L3] {des} 浪涌/续流电流未检：L2 只做稳态工作点，"
                    f"不仿真开关瞬态（NASA S1 Table 4 Surge Current {sc_factor:.2f}）"
                )
                conditionals.append(sc_msg)
                unchecked.append(
                    {
                        "designator": des,
                        "item": "surge_current",
                        "reason": sc_msg,
                        "profile_source": sc_source,
                    }
                )
                rows.append(
                    {
                        "designator": des,
                        "category": cat,
                        "item": "surge_current",
                        "stress": None,
                        "unit": "A",
                        "worst_vin_v": None,
                        "rated": None,
                        "derated_limit": None,
                        "factor": sc_factor,
                        "ratio_to_rated": None,
                        "ratio_to_derated": None,
                        "status": "UNCHECKED",
                        "stress_source": None,
                        "note": sc_msg,
                        "profile_source": sc_source,
                    }
                )

        elif cat == "relay":
            relay_cfg = prof["relay"]
            part_op = resolved_operating[des]

            rc_cfg = relay_cfg["contact_current"]
            factor_t = float(rc_cfg["factor_t"])
            factor_r = float(rc_cfg["factor_r"])
            factor_l = float(rc_cfg["factor_l"])
            rc_factor = factor_t * factor_r * factor_l
            rc_rated = r_vals["contact_current_a"]
            rc_op = part_op["contact_current_a"]
            rows.append(
                _make_row(
                    des=des,
                    category=cat,
                    item="contact_current",
                    stress=rc_op["value"],
                    unit="A",
                    worst_vin_v=None,
                    rated=rc_rated,
                    derated_limit=rc_rated * rc_factor,
                    factor=rc_factor,
                    boundary=boundary,
                    profile_name=prof_name,
                    profile_source=_build_profile_source(rc_cfg),
                    blockers=blockers,
                    conditionals=conditionals,
                    stress_source=f"spec operating：{rc_op['source']}",
                    extra={
                        "factor_t": factor_t,
                        "factor_r": factor_r,
                        "factor_l": factor_l,
                    },
                )
            )

            rv_cfg = relay_cfg["contact_voltage"]
            rv_factor = float(rv_cfg["factor"])
            rv_rated = r_vals["contact_voltage_dc_v"]
            rv_op = part_op["contact_voltage_v"]
            rows.append(
                _make_row(
                    des=des,
                    category=cat,
                    item="contact_voltage",
                    stress=rv_op["value"],
                    unit="V",
                    worst_vin_v=None,
                    rated=rv_rated,
                    derated_limit=rv_factor * rv_rated,
                    factor=rv_factor,
                    boundary=boundary,
                    profile_name=prof_name,
                    profile_source=_build_profile_source(rv_cfg),
                    blockers=blockers,
                    conditionals=conditionals,
                    stress_source=f"spec operating：{rv_op['source']}",
                )
            )

            coil_cfg = relay_cfg["coil_voltage"]
            coil_factor = float(coil_cfg["factor"])
            coil_rated = r_vals["coil_voltage_max_v"]
            coil_stress, coil_vin = _worst_of(
                points,
                lambda pt, d=des: abs(float(pt["op"]["elements"][d]["v"])),
            )
            rows.append(
                _make_row(
                    des=des,
                    category=cat,
                    item="coil_voltage",
                    stress=coil_stress,
                    unit="V",
                    worst_vin_v=coil_vin,
                    rated=coil_rated,
                    derated_limit=coil_factor * coil_rated,
                    factor=coil_factor,
                    boundary=boundary,
                    profile_name=prof_name,
                    profile_source=_build_profile_source(coil_cfg),
                    blockers=blockers,
                    conditionals=conditionals,
                )
            )

        elif cat == "linear_regulator":
            ldo_cfg = prof["linear_regulator"]

            iv_cfg = ldo_cfg["input_voltage"]
            iv_factor = float(iv_cfg["factor"])
            iv_basis = (
                r_vals["vin_recommended_v"]
                if iv_cfg["basis"] == "recommended"
                else r_vals["vin_abs_max_v"]
            )
            vin_stress, vin_vin = _worst_of(
                points, lambda pt, d=des: float(pt["op"]["elements"][d]["v_in"])
            )
            rows.append(
                _make_row(
                    des=des,
                    category=cat,
                    item="input_voltage",
                    stress=vin_stress,
                    unit="V",
                    worst_vin_v=vin_vin,
                    rated=r_vals["vin_abs_max_v"],
                    derated_limit=iv_factor * iv_basis,
                    factor=iv_factor,
                    boundary=boundary,
                    profile_name=prof_name,
                    profile_source=_build_profile_source(iv_cfg),
                    blockers=blockers,
                    conditionals=conditionals,
                )
            )

            oc_cfg = ldo_cfg["output_current"]
            oc_factor = float(oc_cfg["factor"])
            iout_rated = r_vals["iout_max_a"]
            iout_stress, iout_vin = _worst_of(
                points, lambda pt, d=des: float(pt["op"]["elements"][d]["i_out"])
            )
            rows.append(
                _make_row(
                    des=des,
                    category=cat,
                    item="output_current",
                    stress=iout_stress,
                    unit="A",
                    worst_vin_v=iout_vin,
                    rated=iout_rated,
                    derated_limit=oc_factor * iout_rated,
                    factor=oc_factor,
                    boundary=boundary,
                    profile_name=prof_name,
                    profile_source=_build_profile_source(oc_cfg),
                    blockers=blockers,
                    conditionals=conditionals,
                )
            )

            vv_cfg = ldo_cfg["vin_vout"]
            vv_factor = float(vv_cfg["factor"])
            vv_rated = r_vals["vin_vout_max_v"]
            vv_stress, vv_vin = _worst_of(
                points,
                lambda pt, d=des: float(pt["op"]["elements"][d]["v_in"])
                - float(pt["op"]["elements"][d]["v_out"]),
            )
            rows.append(
                _make_row(
                    des=des,
                    category=cat,
                    item="vin_vout",
                    stress=vv_stress,
                    unit="V",
                    worst_vin_v=vv_vin,
                    rated=vv_rated,
                    derated_limit=vv_factor * vv_rated,
                    factor=vv_factor,
                    boundary=boundary,
                    profile_name=prof_name,
                    profile_source=_build_profile_source(vv_cfg),
                    blockers=blockers,
                    conditionals=conditionals,
                )
            )

            jt_cfg = ldo_cfg["junction_temperature"]
            jt_factor = float(jt_cfg["factor"])
            iq_max = r_vals["iq_max_a"]
            max_pd, pd_vin = _worst_of(
                points,
                lambda pt, d=des, iq=iq_max: (
                    float(pt["op"]["elements"][d]["v_in"])
                    - float(pt["op"]["elements"][d]["v_out"])
                )
                * float(pt["op"]["elements"][d]["i_out"])
                + float(pt["op"]["elements"][d]["v_in"]) * iq,
            )
            tj_stress = ambient_c + max_pd * r_vals["theta_ja_c_per_w"]
            jt_derated = min(
                jt_factor * r_vals["tj_operating_max_c"],
                float(jt_cfg["cap_c"]),
            )
            rows.append(
                _make_row(
                    des=des,
                    category=cat,
                    item="junction_temperature",
                    stress=tj_stress,
                    unit="°C",
                    worst_vin_v=pd_vin,
                    rated=r_vals["tj_abs_max_c"],
                    derated_limit=jt_derated,
                    factor=jt_factor,
                    boundary=boundary,
                    profile_name=prof_name,
                    profile_source=_build_profile_source(jt_cfg),
                    blockers=blockers,
                    conditionals=conditionals,
                    note="Pd 含静态电流 Iq_max×Vin；L2 理想 LDO 不含静态电流，此处按手册最大值补上（保守）",
                    extra={"pd_w": max_pd},
                )
            )

        elif cat == "connector":
            conn_cfg = prof["connector"]
            part_op = resolved_operating[des]
            pin_nets: list[str] = enet_comps[des]["pin_nets"]
            pin_net_set = set(pin_nets)

            cv_cfg = conn_cfg["voltage"]
            dwv_frac = float(cv_cfg["dwv_fraction"])
            v_rated = r_vals["voltage_working_v"]
            if cv_cfg["mode"] == "dwv_only":
                v_derated = dwv_frac * r_vals["dwv_v"]
                v_factor: float | None = dwv_frac
            else:
                v_derated = min(
                    dwv_frac * r_vals["dwv_v"],
                    float(cv_cfg["working_fraction"]) * v_rated,
                )
                v_factor = None

            if "voltage_v" in part_op:
                op_v = part_op["voltage_v"]
                v_stress = op_v["value"]
                v_vin: float | None = None
                v_stress_source = f"spec operating：{op_v['source']}"
            else:

                def _conn_v_diff(pt: dict[str, Any], nets: list[str] = pin_nets) -> float:
                    nodes = pt["op"]["nodes"]
                    voltages = [float(nodes[n]) for n in nets]
                    return max(voltages) - min(voltages)

                v_stress, v_vin = _worst_of(points, _conn_v_diff)
                v_stress_source = _STRESS_SOURCE

            rows.append(
                _make_row(
                    des=des,
                    category=cat,
                    item="voltage",
                    stress=v_stress,
                    unit="V",
                    worst_vin_v=v_vin,
                    rated=v_rated,
                    derated_limit=v_derated,
                    factor=v_factor,
                    boundary=boundary,
                    profile_name=prof_name,
                    profile_source=_build_profile_source(cv_cfg),
                    blockers=blockers,
                    conditionals=conditionals,
                    stress_source=v_stress_source,
                )
            )

            cc_cfg = conn_cfg["current"]
            if cc_cfg["mode"] == "manufacturer_rating":
                if "current_a" in part_op:
                    op_c = part_op["current_a"]
                    c_factor = float(cc_cfg["factor"])
                    c_rated = r_vals["current_a"]
                    rows.append(
                        _make_row(
                            des=des,
                            category=cat,
                            item="current",
                            stress=op_c["value"],
                            unit="A",
                            worst_vin_v=None,
                            rated=c_rated,
                            derated_limit=c_factor * c_rated,
                            factor=c_factor,
                            boundary=boundary,
                            profile_name=prof_name,
                            profile_source=_build_profile_source(cc_cfg),
                            blockers=blockers,
                            conditionals=conditionals,
                            stress_source=f"spec operating：{op_c['source']}",
                        )
                    )
                else:
                    has_supply = all(
                        isinstance(pt["op"].get("supply"), dict)
                        and pt["op"]["supply"].get("net") in pin_net_set
                        and _is_number(pt["op"]["supply"].get("i"))
                        for pt in points
                    )
                    if has_supply:
                        c_factor = float(cc_cfg["factor"])
                        c_rated = r_vals["current_a"]
                        c_stress, c_vin = _worst_of(
                            points, lambda pt: abs(float(pt["op"]["supply"]["i"]))
                        )
                        rows.append(
                            _make_row(
                                des=des,
                                category=cat,
                                item="current",
                                stress=c_stress,
                                unit="A",
                                worst_vin_v=c_vin,
                                rated=c_rated,
                                derated_limit=c_factor * c_rated,
                                factor=c_factor,
                                boundary=boundary,
                                profile_name=prof_name,
                                profile_source=_build_profile_source(cc_cfg),
                                blockers=blockers,
                                conditionals=conditionals,
                            )
                        )
                    else:
                        msg = f"[L3] {des} 的电流未检：仿真中无法确定其电流"
                        conditionals.append(msg)
                        unchecked.append(
                            {"designator": des, "item": "current", "reason": msg}
                        )
            else:
                msg = (
                    f"[L3] {des} 的触点电流未检：{prof_name} profile 要求按 "
                    f"Section W1 Table 4A 按线规降额，工程未给出触点线规"
                )
                conditionals.append(msg)
                unchecked.append(
                    {"designator": des, "item": "current", "reason": msg}
                )

            ct_cfg = conn_cfg["temperature"]
            t_rated = r_vals["temp_max_c"]
            t_derated = t_rated - float(ct_cfg["derate_c"])
            rows.append(
                _make_row(
                    des=des,
                    category=cat,
                    item="temperature",
                    stress=ambient_c,
                    unit="°C",
                    worst_vin_v=first_vin,
                    rated=t_rated,
                    derated_limit=t_derated,
                    factor=None,
                    boundary=boundary,
                    profile_name=prof_name,
                    profile_source=_build_profile_source(ct_cfg),
                    blockers=blockers,
                    conditionals=conditionals,
                )
            )

    details = _base_details(prof_meta, ambient_c, resolved_spec, spec_sha256)
    if blockers:
        return L3Result(
            status="FAIL",
            reasons=blockers,
            conditionals=conditionals,
            details=details,
        )
    if conditionals:
        return L3Result(
            status="WARN",
            reasons=[],
            conditionals=conditionals,
            details=details,
        )
    return L3Result(
        status="PASS",
        reasons=[],
        conditionals=[],
        details=details,
    )
