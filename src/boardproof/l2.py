"""L2 ngspice 批处理仿真层：基于 .enet 网表与 acceptance_spec 执行直流工作点与瞬态断言。"""

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import tempfile
from typing import Any, Literal

import yaml

# 物理常数与 ngspice 默认基准温度（TNOM = 27℃ = 300.15K）
K_BOLTZMANN = 1.380649e-23
Q_ELECTRON = 1.602176634e-19
TNOM_K = 300.15

TRAN_NOTE = "瞬态从 .op 工作点起跑，不含上电过程"
LOG_TAIL_CHARS = 3000

NGSPICE_FATAL_PATTERNS: tuple[str, ...] = (
    "timestep too small",
    "singular matrix",
    "no convergence",
    "gmin stepping failed",
    "source stepping failed",
    "simulation(s) aborted",
)

_ERROR_LINE_RE = re.compile(r"^\s*error\b", re.IGNORECASE)
_VALUE_LINE_RE = re.compile(
    r"^\s*([^\s=]+)\s*=\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)(?:\s+.*)?$"
)
_IDENT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
_DESIGNATOR_RE = re.compile(r"^[A-Za-z0-9_]+$")
_PASSIVE_VALUE_RE = re.compile(
    r"^([0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)\s*([pnuµμmkKMG])?$"
)

_SI_PREFIXES: dict[str, float] = {
    "p": 1e-12,
    "n": 1e-9,
    "u": 1e-6,
    "µ": 1e-6,
    "μ": 1e-6,
    "m": 1e-3,
    "k": 1e3,
    "K": 1e3,
    "M": 1e6,
    "G": 1e9,
}


@dataclass(frozen=True)
class L2Result:
    """L2 仿真判定结果。"""

    status: Literal["PASS", "FAIL", "ERROR"]
    reasons: list[str]
    details: dict[str, Any]


@dataclass(frozen=True)
class _VoltageAssertionSpec:
    id: str
    net: str
    nominal_v: float
    tolerance_pct: float


@dataclass(frozen=True)
class _CurrentAssertionSpec:
    id: str
    element: str
    nominal_a: float
    tolerance_pct: float


_AssertionSpec = _VoltageAssertionSpec | _CurrentAssertionSpec


@dataclass(frozen=True)
class _ParsedSpec:
    supply_net: str
    ground_net: str
    vin_points_v: list[float]
    tran_step_s: float
    tran_stop_s: float
    ngspice_timeout_s: float
    assertions: list[_AssertionSpec]
    models: dict[str, dict[str, Any]]


@dataclass(frozen=True)
class _SimElement:
    designator: str
    kind: Literal["R", "C", "diode_vf", "ideal_ldo", "relay_coil"]
    spice_name: str
    nets: dict[str, str]
    value_si: float | None = None
    query_var: str | None = None


def _l2_msg(text: str) -> str:
    return text if text.startswith("[L2] ") else f"[L2] {text}"


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _probe_ngspice_version() -> str | None:
    """读取 ngspice 版本首行；失败返回 None，不作为判定依据。"""
    try:
        proc = subprocess.run(
            ["ngspice", "--version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    for line in proc.stdout.splitlines():
        stripped = line.strip()
        if stripped and "ngspice" in stripped.lower():
            return stripped
    return None


def _run_ngspice(deck_text: str, timeout_s: float) -> tuple[int, str]:
    """在临时目录写入网表并调用 ngspice 批处理执行，返回 (退出码, 合并日志)。"""
    with tempfile.TemporaryDirectory(prefix="boardproof_l2_") as tmp_dir:
        deck_path = Path(tmp_dir) / "deck.cir"
        deck_path.write_text(deck_text, encoding="utf-8")
        proc = subprocess.run(
            ["ngspice", "-b", str(deck_path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
        )
        return proc.returncode, proc.stdout


def _parse_spec(
    spec_path: Path | None,
) -> tuple[_ParsedSpec | None, str | None, list[str]]:
    """加载并严格校验 acceptance_spec.yaml，禁止内置任何默认值。"""
    if spec_path is None:
        return None, None, [_l2_msg("缺少 acceptance_spec（失败即关闭）")]

    path = Path(spec_path)
    if not path.is_file():
        return None, None, [_l2_msg(f"缺少 acceptance_spec（失败即关闭）：{path}")]

    try:
        raw_bytes = path.read_bytes()
    except OSError as exc:
        return None, None, [_l2_msg(f"读取 acceptance_spec 失败：{exc}")]

    spec_sha256 = hashlib.sha256(raw_bytes).hexdigest()

    try:
        text = raw_bytes.decode("utf-8")
        data = yaml.safe_load(text)
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        return None, spec_sha256, [_l2_msg(f"acceptance_spec YAML 解析失败：{exc}")]

    if not isinstance(data, dict):
        return None, spec_sha256, [_l2_msg("acceptance_spec 顶层必须是 YAML 映射对象")]

    if "schema_version" in data and data["schema_version"] != 1:
        return (
            None,
            spec_sha256,
            [_l2_msg(f"不支持的 acceptance_spec schema_version：{data['schema_version']}")],
        )

    l2_cfg = data.get("l2")
    if not isinstance(l2_cfg, dict):
        return None, spec_sha256, [_l2_msg("acceptance_spec 缺少必需字段：l2")]

    errors: list[str] = []

    # 1. supply 校验
    supply_net = ""
    ground_net = ""
    vin_points_v: list[float] = []
    supply_cfg = l2_cfg.get("supply")
    if not isinstance(supply_cfg, dict):
        errors.append(_l2_msg("acceptance_spec 缺少必需字段：l2.supply"))
    else:
        raw_net = supply_cfg.get("net")
        if not isinstance(raw_net, str) or not raw_net.strip():
            errors.append(_l2_msg("acceptance_spec 缺少必需字段：l2.supply.net"))
        else:
            supply_net = raw_net.strip()

        raw_gnd = supply_cfg.get("ground_net")
        if not isinstance(raw_gnd, str) or not raw_gnd.strip():
            errors.append(_l2_msg("acceptance_spec 缺少必需字段：l2.supply.ground_net"))
        else:
            ground_net = raw_gnd.strip()

        if supply_net and ground_net and supply_net == ground_net:
            errors.append(_l2_msg("l2.supply.net 与 l2.supply.ground_net 不能相同"))

        raw_vins = supply_cfg.get("vin_points_v")
        if not isinstance(raw_vins, list) or not raw_vins:
            errors.append(
                _l2_msg("acceptance_spec 缺少必需字段或为空：l2.supply.vin_points_v")
            )
        else:
            for idx, item in enumerate(raw_vins):
                if not _is_finite_number(item):
                    errors.append(
                        _l2_msg(f"l2.supply.vin_points_v[{idx}] 必须是有限数值")
                    )
                else:
                    vin_points_v.append(float(item))

    # 2. tran 校验
    tran_step_s = 0.0
    tran_stop_s = 0.0
    tran_cfg = l2_cfg.get("tran")
    if not isinstance(tran_cfg, dict):
        errors.append(_l2_msg("acceptance_spec 缺少必需字段：l2.tran"))
    else:
        raw_step = tran_cfg.get("step_s")
        if not _is_finite_number(raw_step) or float(raw_step) <= 0:
            errors.append(_l2_msg("acceptance_spec 缺少有效正数字段：l2.tran.step_s"))
        else:
            tran_step_s = float(raw_step)

        raw_stop = tran_cfg.get("stop_s")
        if not _is_finite_number(raw_stop) or float(raw_stop) <= 0:
            errors.append(_l2_msg("acceptance_spec 缺少有效正数字段：l2.tran.stop_s"))
        else:
            tran_stop_s = float(raw_stop)

        if tran_step_s > 0 and tran_stop_s > 0 and tran_step_s > tran_stop_s:
            errors.append(_l2_msg("l2.tran.step_s 不能大于 l2.tran.stop_s"))

    # 3. ngspice_timeout_s 校验
    ngspice_timeout_s = 0.0
    raw_timeout = l2_cfg.get("ngspice_timeout_s")
    if not _is_finite_number(raw_timeout) or float(raw_timeout) <= 0:
        errors.append(
            _l2_msg("acceptance_spec 缺少有效正数字段：l2.ngspice_timeout_s")
        )
    else:
        ngspice_timeout_s = float(raw_timeout)

    # 4. assertions 校验（空列表也视为缺失；每项必须在 net 电压断言与 element 电流断言间二选一）
    assertions: list[_AssertionSpec] = []
    seen_ids: set[str] = set()
    raw_assertions = l2_cfg.get("assertions")
    if not isinstance(raw_assertions, list) or not raw_assertions:
        errors.append(_l2_msg("acceptance_spec 缺少必需字段或为空：l2.assertions"))
    else:
        for idx, item in enumerate(raw_assertions):
            prefix = f"l2.assertions[{idx}]"
            if not isinstance(item, dict):
                errors.append(_l2_msg(f"{prefix} 必须是映射对象"))
                continue

            raw_id = item.get("id")
            aid = ""
            id_valid = False
            if not isinstance(raw_id, str) or not raw_id.strip():
                errors.append(_l2_msg(f"acceptance_spec 缺少必需字段：{prefix}.id"))
            else:
                aid = raw_id.strip()
                if not _IDENT_RE.fullmatch(aid):
                    errors.append(
                        _l2_msg(f"{prefix}.id「{aid}」必须为字母开头的字母数字下划线标识符")
                    )
                elif aid.lower() in seen_ids:
                    errors.append(_l2_msg(f"{prefix}.id「{aid}」重复（忽略大小写）"))
                else:
                    seen_ids.add(aid.lower())
                    id_valid = True

            has_net = "net" in item and item.get("net") is not None
            has_element = "element" in item and item.get("element") is not None

            if has_net and has_element:
                errors.append(_l2_msg(f"{prefix} 不能同时指定 net 与 element"))
                continue
            if not has_net and not has_element:
                errors.append(
                    _l2_msg(
                        f"acceptance_spec 缺少必需字段：{prefix} 必须二选一指定 net 或 element"
                    )
                )
                continue

            if has_net:
                raw_anet = item.get("net")
                anet = ""
                if not isinstance(raw_anet, str) or not raw_anet.strip():
                    errors.append(_l2_msg(f"acceptance_spec 缺少必需字段：{prefix}.net"))
                else:
                    anet = raw_anet.strip()

                if item.get("nominal_a") is not None:
                    errors.append(_l2_msg(f"{prefix} 为网络电压断言，不能指定 nominal_a"))

                raw_nom = item.get("nominal_v")
                if not _is_finite_number(raw_nom):
                    errors.append(
                        _l2_msg(f"acceptance_spec 缺少有效数值字段：{prefix}.nominal_v")
                    )

                raw_tol = item.get("tolerance_pct")
                if not _is_finite_number(raw_tol) or float(raw_tol) < 0:
                    errors.append(
                        _l2_msg(
                            f"acceptance_spec 缺少有效非负数值字段：{prefix}.tolerance_pct"
                        )
                    )

                if (
                    id_valid
                    and anet
                    and item.get("nominal_a") is None
                    and _is_finite_number(raw_nom)
                    and _is_finite_number(raw_tol)
                    and float(raw_tol) >= 0
                ):
                    assertions.append(
                        _VoltageAssertionSpec(
                            id=aid,
                            net=anet,
                            nominal_v=float(raw_nom),
                            tolerance_pct=float(raw_tol),
                        )
                    )
            else:
                raw_elem = item.get("element")
                aelem = ""
                if not isinstance(raw_elem, str) or not raw_elem.strip():
                    errors.append(
                        _l2_msg(f"acceptance_spec 缺少必需字段：{prefix}.element")
                    )
                else:
                    aelem = raw_elem.strip()

                if item.get("nominal_v") is not None:
                    errors.append(_l2_msg(f"{prefix} 为元件电流断言，不能指定 nominal_v"))

                raw_nom_a = item.get("nominal_a")
                if not _is_finite_number(raw_nom_a) or float(raw_nom_a) <= 0:
                    errors.append(
                        _l2_msg(f"acceptance_spec 缺少有效正数字段：{prefix}.nominal_a")
                    )

                raw_tol = item.get("tolerance_pct")
                if not _is_finite_number(raw_tol) or float(raw_tol) < 0:
                    errors.append(
                        _l2_msg(
                            f"acceptance_spec 缺少有效非负数值字段：{prefix}.tolerance_pct"
                        )
                    )

                if (
                    id_valid
                    and aelem
                    and item.get("nominal_v") is None
                    and _is_finite_number(raw_nom_a)
                    and float(raw_nom_a) > 0
                    and _is_finite_number(raw_tol)
                    and float(raw_tol) >= 0
                ):
                    assertions.append(
                        _CurrentAssertionSpec(
                            id=aid,
                            element=aelem,
                            nominal_a=float(raw_nom_a),
                            tolerance_pct=float(raw_tol),
                        )
                    )

    # 5. models 校验
    models: dict[str, dict[str, Any]] = {}
    raw_models = l2_cfg.get("models")
    if not isinstance(raw_models, dict):
        errors.append(_l2_msg("acceptance_spec 缺少必需字段：l2.models"))
    else:
        for desig, mcfg in raw_models.items():
            if not isinstance(desig, str) or not desig.strip():
                errors.append(_l2_msg("l2.models 包含无效的元件位号键"))
                continue
            if not isinstance(mcfg, dict):
                errors.append(_l2_msg(f"l2.models.{desig} 必须是映射对象"))
                continue
            models[desig.strip()] = mcfg

    if errors:
        return None, spec_sha256, errors

    return (
        _ParsedSpec(
            supply_net=supply_net,
            ground_net=ground_net,
            vin_points_v=vin_points_v,
            tran_step_s=tran_step_s,
            tran_stop_s=tran_stop_s,
            ngspice_timeout_s=ngspice_timeout_s,
            assertions=assertions,
            models=models,
        ),
        spec_sha256,
        [],
    )


def _sanitize_net_name(net: str, ground_net: str) -> str:
    if net == ground_net:
        return "0"
    sanitized = re.sub(r"[^A-Za-z0-9]", "_", net).lower()
    return f"n_{sanitized}"


def _parse_passive_value(raw_value: Any, kind: Literal["R", "C"]) -> float | None:
    """解析 R/C 的 Value（支持 p n u µ μ m k K M G 前缀，去掉 Ω/ohm/F 单位）。"""
    if not isinstance(raw_value, str):
        return None
    text = raw_value.strip()
    if not text:
        return None

    if kind == "R":
        text = re.sub(r"\s*(?:Ω|Ω|ohms?)$", "", text, flags=re.IGNORECASE).strip()
    else:
        text = re.sub(r"\s*[Ff]$", "", text).strip()

    match = _PASSIVE_VALUE_RE.fullmatch(text)
    if match is None:
        return None

    num = float(match.group(1))
    prefix = match.group(2)
    scale = _SI_PREFIXES[prefix] if prefix is not None else 1.0
    result = num * scale
    if not math.isfinite(result) or result <= 0:
        return None
    return result


def _normalize_pin_numbers(raw: Any) -> list[str] | None:
    if isinstance(raw, str):
        val = raw.strip()
        return [val] if val else None
    if isinstance(raw, int) and not isinstance(raw, bool):
        return [str(raw)]
    if isinstance(raw, list) and raw:
        pins: list[str] = []
        for item in raw:
            if isinstance(item, str) and item.strip():
                pins.append(item.strip())
            elif isinstance(item, int) and not isinstance(item, bool):
                pins.append(str(item))
            else:
                return None
        return pins
    return None


def _lookup_pin_net(pin_info_map: dict[str, Any], pin_no: str) -> str | None:
    entry = pin_info_map.get(pin_no)
    if entry is None:
        for info in pin_info_map.values():
            if isinstance(info, dict) and str(info.get("number", "")).strip() == pin_no:
                entry = info
                break
    if not isinstance(entry, dict):
        return None
    net = entry.get("net")
    if isinstance(net, str) and net.strip():
        return net.strip()
    return None


def _resolve_pin_group_net(
    designator: str,
    role: str,
    raw_pin_spec: Any,
    pin_info_map: dict[str, Any],
) -> tuple[list[str] | None, str | None, str | None]:
    """解析单个或一组引脚，要求每个引脚存在且全部连接到同一网络。"""
    pins = _normalize_pin_numbers(raw_pin_spec)
    if not pins:
        return None, None, _l2_msg(
            f"元件 {designator} 模型缺少有效的引脚配置：pins.{role}"
        )

    nets: list[str] = []
    for pin_no in pins:
        net = _lookup_pin_net(pin_info_map, pin_no)
        if net is None:
            return None, None, _l2_msg(
                f"元件 {designator} 的 {role} 引脚「{pin_no}」在网表中不存在或未连接网络"
            )
        nets.append(net)

    unique_nets = sorted(set(nets))
    if len(unique_nets) != 1:
        return None, None, _l2_msg(
            f"元件 {designator} 的 {role} 引脚 {pins} 未连接到同一网络：{'、'.join(unique_nets)}"
        )

    return pins, unique_nets[0], None


def _build_netlist(
    enet_data: dict[str, Any],
    spec: _ParsedSpec,
) -> tuple[
    str | None,
    list[dict[str, Any]],
    dict[str, str],
    list[_SimElement],
    list[str],
]:
    """将 .enet 转换为 SPICE 元件网表（不含 VIN 与 .control）。"""
    components = enet_data.get("components")
    if not isinstance(components, dict) or not components:
        return None, [], {}, [], [_l2_msg("网表（.enet）缺少有效的 components 字段")]

    errors: list[str] = []
    comp_entries: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
    seen_designators: set[str] = set()

    for comp_key, comp in components.items():
        if not isinstance(comp, dict):
            errors.append(_l2_msg(f"网表元件条目 {comp_key} 格式无效"))
            continue
        props = comp.get("props")
        pin_info_map = comp.get("pinInfoMap")
        if not isinstance(props, dict):
            errors.append(_l2_msg(f"网表元件条目 {comp_key} 缺少 props 对象"))
            continue
        raw_desig = props.get("Designator")
        if not isinstance(raw_desig, str) or not raw_desig.strip():
            errors.append(_l2_msg(f"网表元件条目 {comp_key} 缺少有效的 props.Designator"))
            continue
        designator = raw_desig.strip()
        if not _DESIGNATOR_RE.fullmatch(designator):
            errors.append(_l2_msg(f"元件位号「{designator}」包含不支持的字符"))
            continue
        if designator in seen_designators:
            errors.append(_l2_msg(f"网表中存在重复位号：{designator}"))
            continue
        if not isinstance(pin_info_map, dict):
            errors.append(_l2_msg(f"元件 {designator} 缺少有效的 pinInfoMap"))
            continue
        seen_designators.add(designator)
        comp_entries.append((designator, props, pin_info_map))

    if errors:
        return None, [], {}, [], errors

    # 按位号排序，确保完全确定性
    comp_entries.sort(key=lambda item: item[0])

    # 收集网表中出现过的所有网络（用于检查供电、地与断言网络是否存在）
    enet_nets: set[str] = set()
    for _, _, pin_info_map in comp_entries:
        for pin_key in sorted(pin_info_map.keys()):
            info = pin_info_map[pin_key]
            if not isinstance(info, dict):
                continue
            net = info.get("net")
            if isinstance(net, str) and net.strip():
                enet_nets.add(net.strip())

    # 仅对真正进入 SPICE 网表参与仿真的网络建立节点映射并检测碰撞；
    # 继电器触点等未建模引脚所在网络若无其他被建模元件，不进入 node_map，也不参与仿真。
    node_map: dict[str, str] = {}
    node_to_net: dict[str, str] = {}

    def _register_active_net(net_name: str) -> str:
        node_name = _sanitize_net_name(net_name, spec.ground_net)
        existing = node_to_net.get(node_name)
        if existing is not None and existing != net_name:
            errors.append(
                _l2_msg(
                    f"不同网络映射到同一 SPICE 节点 {node_name}：{existing} 与 {net_name}"
                )
            )
        else:
            node_to_net[node_name] = net_name
            node_map[net_name] = node_name
        return node_name

    # 检查供电、地网络在网表中是否存在，存在则纳入仿真节点
    if spec.supply_net not in enet_nets:
        errors.append(_l2_msg(f"供电网络 {spec.supply_net} 在网表中不存在"))
    else:
        _register_active_net(spec.supply_net)
    if spec.ground_net not in enet_nets:
        errors.append(_l2_msg(f"参考地网络 {spec.ground_net} 在网表中不存在"))
    else:
        _register_active_net(spec.ground_net)

    model_defs: list[str] = []
    elem_lines: list[str] = []
    model_records: list[dict[str, Any]] = []
    sim_elements: list[_SimElement] = []
    first_ldo_params: tuple[float, float] | None = None

    for designator, props, pin_info_map in comp_entries:
        if designator in spec.models:
            mcfg = spec.models[designator]
            kind = mcfg.get("kind")
            if not isinstance(kind, str) or not kind.strip():
                errors.append(_l2_msg(f"元件 {designator} 模型缺少必需字段：kind"))
                continue
            kind = kind.strip()

            if kind == "port":
                model_records.append(
                    {
                        "designator": designator,
                        "kind": "port",
                        "params": {},
                        "ideal": mcfg.get("ideal"),
                        "generic": mcfg.get("generic"),
                        "note": mcfg.get("note"),
                        "source": mcfg.get("source"),
                    }
                )
                continue

            if kind == "ideal_ldo":
                pins_cfg = mcfg.get("pins")
                if not isinstance(pins_cfg, dict):
                    errors.append(_l2_msg(f"元件 {designator} 模型缺少必需字段：pins"))
                    continue

                in_pins, in_net, in_err = _resolve_pin_group_net(
                    designator, "in", pins_cfg.get("in"), pin_info_map
                )
                out_pins, out_net, out_err = _resolve_pin_group_net(
                    designator, "out", pins_cfg.get("out"), pin_info_map
                )
                gnd_pins, gnd_net, gnd_err = _resolve_pin_group_net(
                    designator, "gnd", pins_cfg.get("gnd"), pin_info_map
                )
                for pin_err in (in_err, out_err, gnd_err):
                    if pin_err is not None:
                        errors.append(pin_err)

                raw_vset = mcfg.get("vset_v")
                raw_vdrop = mcfg.get("vdropout_v")
                if not _is_finite_number(raw_vset):
                    errors.append(
                        _l2_msg(f"元件 {designator} 模型缺少有效数值字段：vset_v")
                    )
                if not _is_finite_number(raw_vdrop) or float(raw_vdrop) < 0:
                    errors.append(
                        _l2_msg(f"元件 {designator} 模型缺少有效非负数值字段：vdropout_v")
                    )

                if (
                    in_net is None
                    or out_net is None
                    or gnd_net is None
                    or not _is_finite_number(raw_vset)
                    or not _is_finite_number(raw_vdrop)
                    or float(raw_vdrop) < 0
                ):
                    continue

                vset_v = float(raw_vset)
                vdropout_v = float(raw_vdrop)
                if first_ldo_params is None:
                    first_ldo_params = (vset_v, vdropout_v)

                spice_name = f"X{designator}"
                in_node = _register_active_net(in_net)
                out_node = _register_active_net(out_net)
                gnd_node = _register_active_net(gnd_net)
                elem_lines.append(
                    f"{spice_name} {in_node} {out_node} "
                    f"{gnd_node} IDEAL_LDO "
                    f"vset={vset_v:.12g} vdrop={vdropout_v:.12g}"
                )
                query_var = f"i(v.{spice_name.lower()}.vsense)"
                sim_elements.append(
                    _SimElement(
                        designator=designator,
                        kind="ideal_ldo",
                        spice_name=spice_name,
                        nets={"in": in_net, "out": out_net, "gnd": gnd_net},
                        query_var=query_var,
                    )
                )
                model_records.append(
                    {
                        "designator": designator,
                        "kind": "ideal_ldo",
                        "params": {
                            "pins": {
                                "in": in_pins,
                                "out": out_pins,
                                "gnd": gnd_pins,
                            },
                            "vset_v": vset_v,
                            "vdropout_v": vdropout_v,
                        },
                        "ideal": mcfg.get("ideal"),
                        "generic": mcfg.get("generic"),
                        "note": mcfg.get("note"),
                        "source": mcfg.get("source"),
                    }
                )
                continue

            if kind == "diode_vf":
                pins_cfg = mcfg.get("pins")
                if not isinstance(pins_cfg, dict):
                    errors.append(_l2_msg(f"元件 {designator} 模型缺少必需字段：pins"))
                    continue

                a_pins, a_net, a_err = _resolve_pin_group_net(
                    designator, "anode", pins_cfg.get("anode"), pin_info_map
                )
                k_pins, k_net, k_err = _resolve_pin_group_net(
                    designator, "cathode", pins_cfg.get("cathode"), pin_info_map
                )
                for pin_err in (a_err, k_err):
                    if pin_err is not None:
                        errors.append(pin_err)

                raw_vf = mcfg.get("vf_v")
                raw_iat = mcfg.get("at_current_a")
                raw_n = mcfg.get("n")
                if not _is_finite_number(raw_vf) or float(raw_vf) <= 0:
                    errors.append(
                        _l2_msg(f"元件 {designator} 模型缺少有效正数字段：vf_v")
                    )
                if not _is_finite_number(raw_iat) or float(raw_iat) <= 0:
                    errors.append(
                        _l2_msg(f"元件 {designator} 模型缺少有效正数字段：at_current_a")
                    )
                if not _is_finite_number(raw_n) or float(raw_n) <= 0:
                    errors.append(
                        _l2_msg(f"元件 {designator} 模型缺少有效正数字段：n")
                    )

                if (
                    a_net is None
                    or k_net is None
                    or not _is_finite_number(raw_vf)
                    or float(raw_vf) <= 0
                    or not _is_finite_number(raw_iat)
                    or float(raw_iat) <= 0
                    or not _is_finite_number(raw_n)
                    or float(raw_n) <= 0
                ):
                    continue

                vf_v = float(raw_vf)
                at_current_a = float(raw_iat)
                n_val = float(raw_n)
                vt = K_BOLTZMANN * TNOM_K / Q_ELECTRON
                exponent = vf_v / (n_val * vt)
                if exponent > 700.0:
                    errors.append(
                        _l2_msg(
                            f"元件 {designator} 的 diode_vf 参数导致指数溢出（vf_v={vf_v}, n={n_val}）"
                        )
                    )
                    continue
                denom = math.exp(exponent) - 1.0
                if denom <= 0.0:
                    errors.append(
                        _l2_msg(f"元件 {designator} 的 diode_vf 参数无法计算有效饱和电流 IS")
                    )
                    continue
                is_val = at_current_a / denom
                if not math.isfinite(is_val) or is_val <= 0.0:
                    errors.append(
                        _l2_msg(f"元件 {designator} 计算得到无效饱和电流 IS={is_val}")
                    )
                    continue

                model_name = f"DLED_{designator}"
                spice_name = (
                    designator if designator.upper().startswith("D") else f"D{designator}"
                )
                model_defs.append(
                    f".model {model_name} D(IS={is_val:.6e} N={n_val:.12g})"
                )
                a_node = _register_active_net(a_net)
                k_node = _register_active_net(k_net)
                elem_lines.append(
                    f"{spice_name} {a_node} {k_node} {model_name}"
                )
                query_var = f"@{spice_name.lower()}[id]"
                sim_elements.append(
                    _SimElement(
                        designator=designator,
                        kind="diode_vf",
                        spice_name=spice_name,
                        nets={"anode": a_net, "cathode": k_net},
                        query_var=query_var,
                    )
                )
                model_records.append(
                    {
                        "designator": designator,
                        "kind": "diode_vf",
                        "params": {
                            "pins": {"anode": a_pins, "cathode": k_pins},
                            "vf_v": vf_v,
                            "at_current_a": at_current_a,
                            "n": n_val,
                            "is_a": is_val,
                        },
                        "ideal": mcfg.get("ideal"),
                        "generic": mcfg.get("generic"),
                        "note": mcfg.get("note"),
                        "source": mcfg.get("source"),
                    }
                )
                continue

            if kind == "relay_coil":
                pins_cfg = mcfg.get("pins")
                if not isinstance(pins_cfg, dict):
                    errors.append(_l2_msg(f"元件 {designator} 模型缺少必需字段：pins"))
                    continue

                a_pins, a_net, a_err = _resolve_pin_group_net(
                    designator, "coil_a", pins_cfg.get("coil_a"), pin_info_map
                )
                b_pins, b_net, b_err = _resolve_pin_group_net(
                    designator, "coil_b", pins_cfg.get("coil_b"), pin_info_map
                )
                for pin_err in (a_err, b_err):
                    if pin_err is not None:
                        errors.append(pin_err)

                raw_coil_r = mcfg.get("coil_resistance_ohm")
                if not _is_finite_number(raw_coil_r) or float(raw_coil_r) <= 0:
                    errors.append(
                        _l2_msg(
                            f"元件 {designator} 模型缺少有效正数字段：coil_resistance_ohm"
                        )
                    )

                raw_source = mcfg.get("source")
                source_valid = (
                    (isinstance(raw_source, str) and bool(raw_source.strip()))
                    or (isinstance(raw_source, dict) and bool(raw_source))
                )
                if not source_valid:
                    errors.append(
                        _l2_msg(
                            f"元件 {designator} 模型缺少必需字段：source（必须为非空映射或非空字符串）"
                        )
                    )

                if (
                    a_net is None
                    or b_net is None
                    or not _is_finite_number(raw_coil_r)
                    or float(raw_coil_r) <= 0
                    or not source_valid
                ):
                    continue

                coil_r = float(raw_coil_r)
                spice_name = f"R{designator}_COIL"
                node_a = _register_active_net(a_net)
                node_b = _register_active_net(b_net)
                elem_lines.append(
                    f"{spice_name} {node_a} {node_b} {coil_r:.12g}"
                )
                sim_elements.append(
                    _SimElement(
                        designator=designator,
                        kind="relay_coil",
                        spice_name=spice_name,
                        nets={"coil_a": a_net, "coil_b": b_net},
                        value_si=coil_r,
                    )
                )
                model_records.append(
                    {
                        "designator": designator,
                        "kind": "relay_coil",
                        "params": {
                            "pins": {"coil_a": a_pins, "coil_b": b_pins},
                            "coil_resistance_ohm": coil_r,
                        },
                        "ideal": mcfg.get("ideal"),
                        "generic": mcfg.get("generic"),
                        "note": mcfg.get("note"),
                        "source": raw_source,
                    }
                )
                continue

            errors.append(_l2_msg(f"元件 {designator} 使用了不支持的模型类型：{kind}"))
            continue

        # 未在 models 中显式声明：仅允许 R/C 且 Value 可解析
        prefix = designator[0].upper()
        if prefix in ("R", "C"):
            passive_kind: Literal["R", "C"] = "R" if prefix == "R" else "C"
            if len(pin_info_map) != 2:
                errors.append(
                    _l2_msg(
                        f"元件 {designator} 应为两脚器件，实际引脚数为 {len(pin_info_map)}"
                    )
                )
                continue

            net1 = _lookup_pin_net(pin_info_map, "1")
            net2 = _lookup_pin_net(pin_info_map, "2")
            if net1 is None or net2 is None:
                # 若引脚编号不是 1/2，则按引脚键排序取两端
                sorted_keys = sorted(pin_info_map.keys())
                net1 = _lookup_pin_net(pin_info_map, sorted_keys[0])
                net2 = _lookup_pin_net(pin_info_map, sorted_keys[1])
            if net1 is None or net2 is None:
                errors.append(_l2_msg(f"元件 {designator} 存在未连接网络的引脚"))
                continue

            raw_val = props.get("Value")
            si_val = _parse_passive_value(raw_val, passive_kind)
            if si_val is None:
                errors.append(
                    _l2_msg(f"元件 {designator} 的 Value 无法解析：{raw_val!r}")
                )
                continue

            node1 = _register_active_net(net1)
            node2 = _register_active_net(net2)
            elem_lines.append(
                f"{designator} {node1} {node2} {si_val:.12g}"
            )
            sim_elements.append(
                _SimElement(
                    designator=designator,
                    kind=passive_kind,
                    spice_name=designator,
                    nets={"1": net1, "2": net2},
                    value_si=si_val,
                )
            )
            model_records.append(
                {
                    "designator": designator,
                    "kind": "builtin_r" if passive_kind == "R" else "builtin_c",
                    "params": {"value_raw": raw_val, "value": si_val},
                    "ideal": True,
                    "generic": True,
                    "note": (
                        "ngspice 内置理想电阻"
                        if passive_kind == "R"
                        else "ngspice 内置理想电容"
                    ),
                    "source": None,
                }
            )
            continue

        # 禁止静默跳过任何未知元件
        errors.append(_l2_msg(f"元件 {designator} 缺少模型映射"))

    # 校验电压断言网络与电流断言元件（电流断言仅支持 diode_vf 元件）
    sim_by_desig = {elem.designator: elem for elem in sim_elements}
    for assertion in spec.assertions:
        if isinstance(assertion, _VoltageAssertionSpec):
            if assertion.net not in enet_nets:
                errors.append(
                    _l2_msg(
                        f"断言 {assertion.id} 引用的网络 {assertion.net} 在网表中不存在"
                    )
                )
            elif assertion.net == spec.ground_net:
                errors.append(
                    _l2_msg(
                        f"断言 {assertion.id} 引用的网络 {assertion.net} 不能是参考地网络"
                    )
                )
            elif not errors and assertion.net not in node_map:
                errors.append(
                    _l2_msg(
                        f"断言 {assertion.id} 引用的网络 {assertion.net} 未连接任何参与仿真的元件"
                    )
                )
        elif isinstance(assertion, _CurrentAssertionSpec):
            if assertion.element not in seen_designators:
                errors.append(
                    _l2_msg(
                        f"断言 {assertion.id} 引用的元件 {assertion.element} 在网表中不存在"
                    )
                )
                continue
            elem = sim_by_desig.get(assertion.element)
            if elem is None:
                mcfg = spec.models.get(assertion.element)
                raw_kind = mcfg.get("kind") if isinstance(mcfg, dict) else None
                mkind = raw_kind.strip() if isinstance(raw_kind, str) else None
                if mkind != "diode_vf":
                    errors.append(
                        _l2_msg(
                            f"断言 {assertion.id} 引用的元件 {assertion.element} 不是 diode_vf 元件，当前电流断言仅支持 diode_vf 元件"
                        )
                    )
            elif elem.kind != "diode_vf":
                errors.append(
                    _l2_msg(
                        f"断言 {assertion.id} 引用的元件 {assertion.element}（类型 {elem.kind}）不是 diode_vf 元件，当前电流断言仅支持 diode_vf 元件"
                    )
                )

    if errors:
        return None, model_records, dict(sorted(node_map.items())), [], errors

    subckt_lines: list[str] = []
    if first_ldo_params is not None:
        init_vset, init_vdrop = first_ldo_params
        subckt_lines = [
            # 参考端口不能命名为 gnd：ngspice 把 gnd 视为全局地（节点 0），会使 U1 地脚的实际连接被忽略
            f".subckt IDEAL_LDO in out ref vset={init_vset:.12g} vdrop={init_vdrop:.12g}",
            "Bout outi ref V = min(vset, V(in,ref) - vdrop)",
            "Vsense outi out DC 0",
            "Bin in ref I = I(Vsense)",
            ".ends",
        ]

    netlist_sections = [*subckt_lines, *model_defs, *elem_lines]
    netlist_text = "\n".join(netlist_sections)
    return (
        netlist_text,
        model_records,
        dict(sorted(node_map.items())),
        sim_elements,
        [],
    )


def _find_fatal_log_lines(log_text: str) -> list[str]:
    """扫描 ngspice 日志中的不收敛/奇异矩阵/中止/报错等失败特征行。"""
    matched: list[str] = []
    for line in log_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        lower = stripped.lower()
        if any(pat in lower for pat in NGSPICE_FATAL_PATTERNS) or _ERROR_LINE_RE.match(
            stripped
        ):
            matched.append(stripped)
    return matched


def _parse_ngspice_values(log_text: str) -> dict[str, float]:
    """解析 ngspice 输出中的 `name = value` 行（涵盖 op print 与 meas tran 结果）。"""
    values: dict[str, float] = {}
    for line in log_text.splitlines():
        match = _VALUE_LINE_RE.match(line)
        if match is None:
            continue
        key = match.group(1).lower()
        try:
            num = float(match.group(2))
        except ValueError:
            continue
        if math.isfinite(num):
            values[key] = num
    return values


def _build_deck(
    vin_v: float,
    netlist_text: str,
    spec: _ParsedSpec,
    node_map: dict[str, str],
    sim_elements: list[_SimElement],
) -> tuple[str, list[str]]:
    """生成单工况点完整 ngspice deck，并返回该点必须解析出的全部量名。"""
    supply_node = node_map[spec.supply_net]
    non_gnd_nodes = sorted({node for node in node_map.values() if node != "0"})
    sim_by_desig = {elem.designator: elem for elem in sim_elements}

    # ngspice-44.2 需在 op 前显式 save 器件电流向量，才能在 tran 中通过 meas 读取
    save_vars: list[str] = []
    for assertion in spec.assertions:
        if isinstance(assertion, _CurrentAssertionSpec):
            elem = sim_by_desig[assertion.element]
            assert elem.query_var is not None
            if elem.query_var not in save_vars:
                save_vars.append(elem.query_var)

    expected_vars: list[str] = []
    control_lines: list[str] = []
    if save_vars:
        control_lines.append(f"save all {' '.join(save_vars)}")
    control_lines.append("op")

    for node in non_gnd_nodes:
        expr = f"v({node})"
        control_lines.append(f"print {expr}")
        expected_vars.append(expr)

    for elem in sim_elements:
        if elem.query_var is not None:
            control_lines.append(f"print {elem.query_var}")
            expected_vars.append(elem.query_var)

    # 电源支路电流（ngspice 约定流入正端为正，供电时为负），供 L3 取输入连接器电流
    control_lines.append("print i(vin)")
    expected_vars.append("i(vin)")

    step_str = f"{spec.tran_step_s:.12g}"
    stop_str = f"{spec.tran_stop_s:.12g}"
    control_lines.append(f"tran {step_str} {stop_str}")

    for assertion in spec.assertions:
        aid_lower = assertion.id.lower()
        min_name = f"{aid_lower}_min"
        max_name = f"{aid_lower}_max"
        if isinstance(assertion, _VoltageAssertionSpec):
            a_node = node_map[assertion.net]
            expr = f"v({a_node})"
        else:
            elem = sim_by_desig[assertion.element]
            assert elem.query_var is not None
            expr = elem.query_var
        control_lines.append(
            f"meas tran {min_name} min {expr} from=0 to={stop_str}"
        )
        control_lines.append(
            f"meas tran {max_name} max {expr} from=0 to={stop_str}"
        )
        expected_vars.append(min_name)
        expected_vars.append(max_name)

    deck_lines = [
        f"* BoardProof L2 simulation (Vin={vin_v}V)",
        netlist_text,
        f"VIN {supply_node} 0 DC {vin_v:.12g}",
        ".control",
        *control_lines,
        ".endc",
        ".end",
    ]
    return "\n".join(deck_lines) + "\n", expected_vars


def _decode_timeout_output(exc: subprocess.TimeoutExpired) -> str:
    raw = exc.output
    if raw is None:
        return ""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return str(raw)


def run(
    enet_text: str | None,
    spec_path: Path | None,
    enet_errors: list[str] | None = None,
) -> L2Result:
    """L2 ngspice 批处理仿真唯一公开入口。"""
    ngspice_version = _probe_ngspice_version()
    details: dict[str, Any] = {
        "spec_path": str(spec_path) if spec_path is not None else None,
        "spec_sha256": None,
        "ngspice_version": ngspice_version,
        "note": TRAN_NOTE,
        "netlist": None,
        "models": [],
        "node_map": {},
        "points": [],
    }

    # 1. 解析与校验 spec
    spec, spec_sha256, spec_errors = _parse_spec(spec_path)
    details["spec_sha256"] = spec_sha256
    if spec_errors or spec is None:
        return L2Result(status="ERROR", reasons=spec_errors, details=details)

    # 2. 校验 enet
    if enet_errors:
        reasons = [_l2_msg(f"网表导出失败：{err}") for err in enet_errors]
        return L2Result(status="ERROR", reasons=reasons, details=details)

    if not isinstance(enet_text, str) or not enet_text.strip():
        return L2Result(
            status="ERROR",
            reasons=[_l2_msg("缺少原理图网表（.enet）")],
            details=details,
        )

    try:
        enet_data = json.loads(enet_text)
    except json.JSONDecodeError as exc:
        return L2Result(
            status="ERROR",
            reasons=[_l2_msg(f"网表（.enet）不是有效的 JSON：{exc}")],
            details=details,
        )

    if not isinstance(enet_data, dict):
        return L2Result(
            status="ERROR",
            reasons=[_l2_msg("网表（.enet）顶层必须是 JSON 对象")],
            details=details,
        )

    # 3. 转换为 SPICE 网表
    netlist_text, model_records, node_map, sim_elements, conv_errors = _build_netlist(
        enet_data, spec
    )
    details["netlist"] = netlist_text
    details["models"] = model_records
    details["node_map"] = node_map
    if conv_errors or netlist_text is None:
        return L2Result(status="ERROR", reasons=conv_errors, details=details)

    # 4. 逐 Vin 工况点执行 ngspice 仿真并判定
    error_reasons: list[str] = []
    fail_reasons: list[str] = []
    points: list[dict[str, Any]] = []

    for vin_v in spec.vin_points_v:
        deck_text, expected_vars = _build_deck(
            vin_v, netlist_text, spec, node_map, sim_elements
        )
        try:
            returncode, log_text = _run_ngspice(deck_text, spec.ngspice_timeout_s)
        except FileNotFoundError:
            error_reasons.append(_l2_msg("ngspice 不可用"))
            points.append({"vin_v": vin_v, "error": "ngspice 不可用", "log_tail": ""})
            break
        except subprocess.TimeoutExpired as exc:
            msg = f"Vin={vin_v}V 时 ngspice 运行超时（>{spec.ngspice_timeout_s:g}s）"
            error_reasons.append(_l2_msg(msg))
            points.append(
                {
                    "vin_v": vin_v,
                    "error": msg,
                    "log_tail": _decode_timeout_output(exc)[-LOG_TAIL_CHARS:],
                }
            )
            continue
        except OSError as exc:
            msg = f"Vin={vin_v}V 时 ngspice 启动失败：{exc}"
            error_reasons.append(_l2_msg(msg))
            points.append({"vin_v": vin_v, "error": msg, "log_tail": ""})
            continue

        fatal_lines = _find_fatal_log_lines(log_text)
        if fatal_lines:
            sample = "；".join(fatal_lines[:3])
            msg = f"Vin={vin_v}V 仿真日志命中失败特征：{sample}"
            error_reasons.append(_l2_msg(msg))
            points.append(
                {
                    "vin_v": vin_v,
                    "error": msg,
                    "log_tail": log_text[-LOG_TAIL_CHARS:],
                }
            )
            continue

        if returncode != 0:
            msg = f"Vin={vin_v}V 时 ngspice 非零退出（退出码 {returncode}）"
            error_reasons.append(_l2_msg(msg))
            points.append(
                {
                    "vin_v": vin_v,
                    "error": msg,
                    "log_tail": log_text[-LOG_TAIL_CHARS:],
                }
            )
            continue

        parsed = _parse_ngspice_values(log_text)
        missing = [var for var in expected_vars if var not in parsed]
        if missing:
            msg = (
                f"Vin={vin_v}V 仿真输出缺少或无法解析期望结果：{', '.join(missing)}"
            )
            error_reasons.append(_l2_msg(msg))
            points.append(
                {
                    "vin_v": vin_v,
                    "error": msg,
                    "log_tail": log_text[-LOG_TAIL_CHARS:],
                }
            )
            continue

        # 5. 汇总节点电压与元件工作点（供 L3 降额层使用）
        op_nodes: dict[str, float] = {}
        for net_name, node_name in sorted(node_map.items()):
            if node_name == "0":
                op_nodes[net_name] = 0.0
            else:
                op_nodes[net_name] = parsed[f"v({node_name})"]

        op_elements: dict[str, dict[str, Any]] = {}
        for elem in sim_elements:
            if elem.kind == "R":
                v_drop = op_nodes[elem.nets["1"]] - op_nodes[elem.nets["2"]]
                assert elem.value_si is not None
                current = v_drop / elem.value_si
                op_elements[elem.designator] = {
                    "v": v_drop,
                    "i": current,
                    "p": v_drop * current,
                }
            elif elem.kind == "C":
                v_drop = op_nodes[elem.nets["1"]] - op_nodes[elem.nets["2"]]
                op_elements[elem.designator] = {
                    "v": v_drop,
                    "i": 0.0,
                    "p": 0.0,
                    "note": "直流稳态，电容电流与功耗为 0",
                }
            elif elem.kind == "diode_vf":
                assert elem.query_var is not None
                v_drop = op_nodes[elem.nets["anode"]] - op_nodes[elem.nets["cathode"]]
                current = parsed[elem.query_var]
                op_elements[elem.designator] = {
                    "v": v_drop,
                    "i": current,
                    "p": v_drop * current,
                }
            elif elem.kind == "relay_coil":
                v_drop = op_nodes[elem.nets["coil_a"]] - op_nodes[elem.nets["coil_b"]]
                assert elem.value_si is not None
                current = v_drop / elem.value_si
                op_elements[elem.designator] = {
                    "v": v_drop,
                    "i": current,
                    "p": v_drop * current,
                    "kind": "relay_coil",
                }
            elif elem.kind == "ideal_ldo":
                assert elem.query_var is not None
                v_gnd = op_nodes[elem.nets["gnd"]]
                v_in = op_nodes[elem.nets["in"]] - v_gnd
                v_out = op_nodes[elem.nets["out"]] - v_gnd
                i_out = parsed[elem.query_var]
                op_elements[elem.designator] = {
                    "v_in": v_in,
                    "v_out": v_out,
                    "i_out": i_out,
                    "i_in": i_out,
                    "p": (v_in - v_out) * i_out,
                }

        # 6. 逐条断言判定（闭区间）
        tran_summary: dict[str, dict[str, float]] = {}
        assertion_records: list[dict[str, Any]] = []
        for assertion in spec.assertions:
            aid_lower = assertion.id.lower()
            if isinstance(assertion, _VoltageAssertionSpec):
                tran_min_v = parsed[f"{aid_lower}_min"]
                tran_max_v = parsed[f"{aid_lower}_max"]
                op_v = op_nodes[assertion.net]

                bound_a = assertion.nominal_v * (1.0 - assertion.tolerance_pct / 100.0)
                bound_b = assertion.nominal_v * (1.0 + assertion.tolerance_pct / 100.0)
                low_v, high_v = (
                    (bound_a, bound_b) if bound_a <= bound_b else (bound_b, bound_a)
                )

                checks = (
                    ("op_v", op_v),
                    ("tran_min_v", tran_min_v),
                    ("tran_max_v", tran_max_v),
                )
                passed = True
                for metric_name, val in checks:
                    if not (low_v <= val <= high_v):
                        passed = False
                        fail_reasons.append(
                            _l2_msg(
                                f"Vin={vin_v}V 断言 {assertion.id}（网络 {assertion.net}）的 "
                                f"{metric_name}={val:.6g}V 超出允许区间 [{low_v:.6g}V, {high_v:.6g}V]"
                            )
                        )

                tran_summary[assertion.id] = {
                    "min_v": tran_min_v,
                    "max_v": tran_max_v,
                }
                assertion_records.append(
                    {
                        "id": assertion.id,
                        "net": assertion.net,
                        "nominal_v": assertion.nominal_v,
                        "tolerance_pct": assertion.tolerance_pct,
                        "low_v": low_v,
                        "high_v": high_v,
                        "op_v": op_v,
                        "tran_min_v": tran_min_v,
                        "tran_max_v": tran_max_v,
                        "pass": passed,
                    }
                )
            else:
                tran_min_a = parsed[f"{aid_lower}_min"]
                tran_max_a = parsed[f"{aid_lower}_max"]
                op_a = op_elements[assertion.element]["i"]

                bound_a = assertion.nominal_a * (1.0 - assertion.tolerance_pct / 100.0)
                bound_b = assertion.nominal_a * (1.0 + assertion.tolerance_pct / 100.0)
                low_a, high_a = (
                    (bound_a, bound_b) if bound_a <= bound_b else (bound_b, bound_a)
                )

                checks = (
                    ("op_a", op_a),
                    ("tran_min_a", tran_min_a),
                    ("tran_max_a", tran_max_a),
                )
                passed = True
                for metric_name, val in checks:
                    if not (low_a <= val <= high_a):
                        passed = False
                        fail_reasons.append(
                            _l2_msg(
                                f"Vin={vin_v}V 断言 {assertion.id}（元件 {assertion.element} 电流）的 "
                                f"{metric_name}={val:.6g}A 超出允许区间 [{low_a:.6g}A, {high_a:.6g}A]"
                            )
                        )

                tran_summary[assertion.id] = {
                    "min_a": tran_min_a,
                    "max_a": tran_max_a,
                }
                assertion_records.append(
                    {
                        "id": assertion.id,
                        "element": assertion.element,
                        "quantity": "current",
                        "nominal_a": assertion.nominal_a,
                        "tolerance_pct": assertion.tolerance_pct,
                        "low_a": low_a,
                        "high_a": high_a,
                        "op_a": op_a,
                        "tran_min_a": tran_min_a,
                        "tran_max_a": tran_max_a,
                        "pass": passed,
                    }
                )

        points.append(
            {
                "vin_v": vin_v,
                "op": {
                    "nodes": op_nodes,
                    "elements": op_elements,
                    "supply": {"net": spec.supply_net, "v": vin_v, "i": -parsed["i(vin)"]},
                },
                "tran": tran_summary,
                "assertions": assertion_records,
            }
        )

    details["points"] = points

    if error_reasons:
        return L2Result(status="ERROR", reasons=error_reasons, details=details)
    if fail_reasons:
        return L2Result(status="FAIL", reasons=fail_reasons, details=details)
    return L2Result(status="PASS", reasons=[], details=details)
