# 使用假 lceda-pro 测试替身验证 verify 主流程、L1–L6 与 L8 组合、仲裁、清理、隔离保护与 CLI。
# 这是测试替身（test double），按预设脚本返回固定 JSON，用于验证 BoardProof 自身的判定与清理逻辑；不是真实 lceda-pro 的运行结果，也不代表任何工程已通过验证。

import base64
from collections.abc import Sequence
import copy
import json
import os
from pathlib import Path
import re
import stat
import sys
from typing import Any

import pytest
import yaml

from boardproof import l4, l5, l8
from boardproof import verify as verify_mod
from boardproof.cli import main
from boardproof.layers import is_layer_id
from boardproof.verdict_arbiter import Decision, Verdict
from boardproof.verify import (
    EVIDENCE_NOTE,
    L1_LAYER_LABEL,
    L2_LAYER_LABEL,
    L3_LAYER_LABEL,
    L4_LAYER_LABEL,
    L5_LAYER_LABEL,
    L6_LAYER_LABEL,
    UNIMPLEMENTED_LAYERS,
    project_hash,
    resolve_project,
    run_verify,
)

DEFAULT_BOM_HEADER = ("No.", "Designator", "Quantity", "Footprint", "Supplier Part")
DEFAULT_BOM_ROWS = (("1", "R1", "1", "R0603", "C25804"),)

CLI_SECTIONS: tuple[tuple[str, str], ...] = (
    ("阻断原因：", "blocking_reasons"),
    ("人工 ECO：", "human_eco"),
    ("灰区项：", "conditionals"),
    ("未执行（必需）：", "not_run"),
)

EXPECTED_L3_D1_COND = (
    "[L3] D1 结温未检：器件手册未给出 Tjmax/热阻（缺 tj_max_c、theta_ja_c_per_w），"
    "不编造数值，也不视为通过"
)

# 案例 1 实测精简 .enet 网表（用于 verify 集成测试，驱动真实 ngspice 运行 L2 与 L3）
CASE1_ENET_TEXT = json.dumps(
    {
        "version": "2.0.0",
        "components": {
            "gge1": {
                "props": {
                    "Designator": "J1",
                    "Name": "={Manufacturer Part}",
                    "Manufacturer Part": "PZ254V-11-02P",
                    "Supplier Part": "C492401",
                },
                "pinInfoMap": {
                    "1": {"name": "1", "number": "1", "net": "5V"},
                    "2": {"name": "2", "number": "2", "net": "GND"},
                },
            },
            "gge2": {
                "props": {
                    "Designator": "C1",
                    "Name": "={Value}",
                    "Voltage Rating": "25V",
                    "Value": "10uF",
                    "Manufacturer Part": "CL21A106KAYNNNE",
                    "Supplier Part": "C15850",
                },
                "pinInfoMap": {
                    "1": {"name": "1", "number": "1", "net": "5V"},
                    "2": {"name": "2", "number": "2", "net": "GND"},
                },
            },
            "gge3": {
                "props": {
                    "Designator": "U1",
                    "Name": "={Manufacturer Part}",
                    "Voltage Dropout": "1.3V@(1A)",
                    "Output Voltage": "3.3V",
                    "Manufacturer Part": "AMS1117-3.3",
                    "Supplier Part": "C2891839",
                },
                "pinInfoMap": {
                    "1": {"name": "ADJ(GND)", "number": "1", "net": "GND"},
                    "2": {"name": "VOUT", "number": "2", "net": "3V3"},
                    "3": {"name": "VIN", "number": "3", "net": "5V"},
                    "4": {"name": "VOUT", "number": "4", "net": "3V3"},
                },
            },
            "gge4": {
                "props": {
                    "Designator": "C2",
                    "Name": "={Value}",
                    "Voltage Rating": "25V",
                    "Value": "10uF",
                    "Manufacturer Part": "CL21A106KAYNNNE",
                    "Supplier Part": "C15850",
                },
                "pinInfoMap": {
                    "1": {"name": "1", "number": "1", "net": "3V3"},
                    "2": {"name": "2", "number": "2", "net": "GND"},
                },
            },
            "gge5": {
                "props": {
                    "Designator": "D1",
                    "Name": "={Manufacturer Part}",
                    "Forward Current": "20mA",
                    "Power(Watts)": "40mW",
                    "Voltage - Forward(Vf)": "1.8V~2.4V",
                    "Manufacturer Part": "KT-0603R",
                    "Supplier Part": "C2286",
                },
                "pinInfoMap": {
                    "1": {"name": "A", "number": "1", "net": "LED_A"},
                    "2": {"name": "K", "number": "2", "net": "GND"},
                },
            },
            "gge6": {
                "props": {
                    "Designator": "R1",
                    "Name": "={Value}",
                    "Power(Watts)": "100mW",
                    "Value": "1kΩ",
                    "Manufacturer Part": "0603WAF1001T5E",
                    "Supplier Part": "C21190",
                },
                "pinInfoMap": {
                    "1": {"name": "1", "number": "1", "net": "LED_A"},
                    "2": {"name": "2", "number": "2", "net": "3V3"},
                },
            },
        },
    },
    ensure_ascii=False,
)

# 案例 1 实测采集的真实 PCB 几何（用于 verify 集成测试，驱动真实 L4 几何量测与 L5 走线估算）
CASE1_PCB_GEOMETRY_JSON = r'''
{"name": "PCB1", "uuid": "d4ce11ef0bae8c3b", "pads": [{"primitiveType": "Pad", "layer": 1, "padNumber": "2", "x": 439.4, "y": 450, "rotation": 0, "pad": ["RECT", 55.5, 53.1, 0], "net": "GND", "hole": null, "metallization": true, "specialPad": [], "primitiveId": "39eef6051f28a2b7e15"}, {"primitiveType": "Pad", "layer": 1, "padNumber": "1", "x": 360.6, "y": 450, "rotation": 0, "pad": ["RECT", 55.5, 53.1, 0], "net": "5V", "hole": null, "metallization": true, "specialPad": [], "primitiveId": "39eef6051f28a2b7e16"}, {"primitiveType": "Pad", "layer": 1, "padNumber": "2", "x": 1039.4, "y": 450, "rotation": 0, "pad": ["RECT", 55.5, 53.1, 0], "net": "GND", "hole": null, "metallization": true, "specialPad": [], "primitiveId": "0017abef81a91b2ee15"}, {"primitiveType": "Pad", "layer": 1, "padNumber": "1", "x": 960.6, "y": 450, "rotation": 0, "pad": ["RECT", 55.5, 53.1, 0], "net": "3V3", "hole": null, "metallization": true, "specialPad": [], "primitiveId": "0017abef81a91b2ee16"}, {"primitiveType": "Pad", "layer": 1, "padNumber": "2", "x": 670.5, "y": 220, "rotation": 0, "pad": ["RECT", 31.5, 31.5, 0], "net": "GND", "hole": null, "metallization": true, "specialPad": [], "primitiveId": "da6591d1e8e7cbdee15"}, {"primitiveType": "Pad", "layer": 1, "padNumber": "1", "x": 729.5, "y": 220, "rotation": 0, "pad": ["RECT", 31.5, 31.5, 0], "net": "LED_A", "hole": null, "metallization": true, "specialPad": [], "primitiveId": "da6591d1e8e7cbdee16"}, {"primitiveType": "Pad", "layer": 12, "padNumber": "1", "x": 100, "y": 450, "rotation": 0, "pad": ["RECT", 78.7, 78.7, 0], "net": "5V", "hole": ["ROUND", 47.244], "metallization": true, "specialPad": [], "primitiveId": "28c00d28b858531be10"}, {"primitiveType": "Pad", "layer": 12, "padNumber": "2", "x": 200, "y": 450, "rotation": 0, "pad": ["ELLIPSE", 78.7, 78.7], "net": "GND", "hole": ["ROUND", 47.244], "metallization": true, "specialPad": [], "primitiveId": "28c00d28b858531be11"}, {"primitiveType": "Pad", "layer": 1, "padNumber": "2", "x": 1029.7, "y": 220, "rotation": 0, "pad": ["RECT", 31.8, 34, 0], "net": "3V3", "hole": null, "metallization": true, "specialPad": [], "primitiveId": "789c0bb741b06b36e7"}, {"primitiveType": "Pad", "layer": 1, "padNumber": "1", "x": 970.3, "y": 220, "rotation": 0, "pad": ["RECT", 31.8, 34, 0], "net": "LED_A", "hole": null, "metallization": true, "specialPad": [], "primitiveId": "789c0bb741b06b36e8"}, {"primitiveType": "Pad", "layer": 1, "padNumber": "1", "x": 816.9, "y": 359.5, "rotation": 0, "pad": ["RECT", 98.4, 43.3, 0], "net": "GND", "hole": null, "metallization": true, "specialPad": [], "primitiveId": "fb7a569f0037ac54e8"}, {"primitiveType": "Pad", "layer": 1, "padNumber": "2", "x": 816.9, "y": 450, "rotation": 0, "pad": ["RECT", 98.4, 43.3, 0], "net": "3V3", "hole": null, "metallization": true, "specialPad": [], "primitiveId": "fb7a569f0037ac54e9"}, {"primitiveType": "Pad", "layer": 1, "padNumber": "3", "x": 816.9, "y": 540.6, "rotation": 0, "pad": ["RECT", 98.4, 43.3, 0], "net": "5V", "hole": null, "metallization": true, "specialPad": [], "primitiveId": "fb7a569f0037ac54e10"}, {"primitiveType": "Pad", "layer": 1, "padNumber": "4", "x": 583.1, "y": 450, "rotation": 0, "pad": ["RECT", 92.1, 141.7, 0], "net": "3V3", "hole": null, "metallization": true, "specialPad": [], "primitiveId": "fb7a569f0037ac54e11"}], "lines": [{"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 816.9279, "startY": 359.4491, "endX": 760.0781, "endY": 359.4491, "lineWidth": 10, "primitiveId": "22dbc317ead9db43"}, {"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 760.0781, "startY": 359.4491, "endX": 670.4683, "endY": 269.8393, "lineWidth": 10, "primitiveId": "13edf4c8c46956be"}, {"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 670.4683, "startY": 269.8393, "endX": 670.4683, "endY": 219.99940000000004, "lineWidth": 10, "primitiveId": "15a02ff5c8ce28da"}, {"primitiveType": "Line", "net": "LED_A", "layer": 1, "startX": 970.3375, "startY": 219.99940000000004, "endX": 729.5281, "endY": 219.99940000000004, "lineWidth": 10, "primitiveId": "3d212b3831918e1e"}, {"primitiveType": "Line", "net": "3V3", "layer": 1, "startX": 816.9279, "startY": 449.9989, "endX": 960.6276, "endY": 449.9989, "lineWidth": 10, "primitiveId": "b5e74e9934b5f115"}, {"primitiveType": "Line", "net": "3V3", "layer": 1, "startX": 816.9279, "startY": 449.9989, "endX": 583.0685, "endY": 449.9989, "lineWidth": 10, "primitiveId": "0e6e67cb964f6824"}, {"primitiveType": "Line", "net": "3V3", "layer": 1, "startX": 960.6276, "startY": 449.9989, "endX": 960.6276, "endY": 289.0293, "lineWidth": 10, "primitiveId": "c2f1538aa937005e"}, {"primitiveType": "Line", "net": "3V3", "layer": 1, "startX": 960.6276, "startY": 289.0293, "endX": 1029.6574, "endY": 219.99940000000004, "lineWidth": 10, "primitiveId": "1185632830d05909"}, {"primitiveType": "Line", "net": "5V", "layer": 1, "startX": 816.9279, "startY": 540.5486, "endX": 756.5581, "endY": 540.5486, "lineWidth": 10, "primitiveId": "763bb9ee95ea8d02"}, {"primitiveType": "Line", "net": "5V", "layer": 1, "startX": 756.5581, "startY": 540.5486, "endX": 749.4881, "endY": 547.6186, "lineWidth": 10, "primitiveId": "20cc0a9777dae7a0"}, {"primitiveType": "Line", "net": "5V", "layer": 1, "startX": 749.4881, "startY": 547.6186, "endX": 458.2488, "endY": 547.6186, "lineWidth": 10, "primitiveId": "f9195ea6503cd7a3"}, {"primitiveType": "Line", "net": "5V", "layer": 1, "startX": 458.2488, "startY": 547.6186, "endX": 360.6291, "endY": 449.9989, "lineWidth": 10, "primitiveId": "23bef2761c76e620"}, {"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 199.9995, "startY": 449.9989, "endX": 239.0194, "endY": 410.9789999999999, "lineWidth": 10, "primitiveId": "fede3a5ee93d285c"}, {"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 239.0194, "startY": 410.9789999999999, "endX": 400.349, "endY": 410.9789999999999, "lineWidth": 10, "primitiveId": "81c3677485b7e53f"}, {"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 400.349, "startY": 410.9789999999999, "endX": 439.3689, "endY": 449.9989, "lineWidth": 10, "primitiveId": "b3a2912da25aa4fc"}, {"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 439.3689, "startY": 449.9989, "endX": 669.3683, "endY": 219.99940000000004, "lineWidth": 10, "primitiveId": "81b06f4f657350bd"}, {"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 669.3683, "startY": 219.99940000000004, "endX": 670.4683, "endY": 219.99940000000004, "lineWidth": 10, "primitiveId": "8732ad2c430de3d9"}, {"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 670.4683, "startY": 219.99940000000004, "endX": 700.0182, "endY": 190.4495, "lineWidth": 10, "primitiveId": "343c7ccff109872b"}, {"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 700.0182, "startY": 190.4495, "endX": 1055.1673, "endY": 190.4495, "lineWidth": 10, "primitiveId": "76c96a26a60c578f"}, {"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 1055.1673, "startY": 190.4495, "endX": 1058.0773, "endY": 193.3595, "lineWidth": 10, "primitiveId": "9b823394e468d91e"}, {"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 1058.0773, "startY": 193.3595, "endX": 1058.0773, "endY": 431.2889, "lineWidth": 10, "primitiveId": "b7b8c82d57e9f1db"}, {"primitiveType": "Line", "net": "GND", "layer": 1, "startX": 1058.0773, "startY": 431.2889, "endX": 1039.3674, "endY": 449.9989, "lineWidth": 10, "primitiveId": "dce4820b35abd4ef"}, {"primitiveType": "Line", "net": "5V", "layer": 1, "startX": 99.99970000000002, "startY": 449.9989, "endX": 152.6996, "endY": 502.6987, "lineWidth": 10, "primitiveId": "acda00b0867cf357"}, {"primitiveType": "Line", "net": "5V", "layer": 1, "startX": 152.6996, "startY": 502.6987, "endX": 307.9292, "endY": 502.6987, "lineWidth": 10, "primitiveId": "0c5a2f559886dae0"}, {"primitiveType": "Line", "net": "5V", "layer": 1, "startX": 307.9292, "startY": 502.6987, "endX": 360.6291, "endY": 449.9989, "lineWidth": 10, "primitiveId": "57f3cae101ea7279"}], "vias": [], "arcs": [], "polylines": [{"primitiveType": "Polyline", "net": null, "layer": 11, "polygon": {"polygon": [0, 0, "L", 0, 900, 1400, 900, 1400, 0, 0, 0]}, "lineWidth": 10, "primitiveId": "4182563ba02552c6"}], "fills": [], "pours": [], "poureds": [], "regions": []}
'''.strip()

CASE1_SPEC_YAML = (
    Path(__file__).resolve().parents[1]
    / "cases"
    / "case1_pwr_led"
    / "acceptance_spec.yaml"
).read_text(encoding="utf-8")

STUB_LCEDA_BODY = r'''
# 这是测试替身（test double），按预设脚本返回固定 JSON，用于验证 BoardProof 自身的判定与清理逻辑；不是真实 lceda-pro 的运行结果，也不代表任何工程已通过验证。
import json
from pathlib import Path
import sys

base = Path(__file__).resolve().parent
argv = sys.argv[1:]
sub = argv[0] if argv else ""

with (base / "calls.log").open("a", encoding="utf-8") as log_fp:
    log_fp.write(" ".join(argv) + "\n")

sys.stderr.write("Exiting GPU process due to errors during initialization\n")
sys.stderr.flush()


def emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


if sub == "doctor":
    doc_file = base / "doctor_envelope.json"
    if doc_file.exists():
        sys.stdout.write(doc_file.read_text(encoding="utf-8").strip() + "\n")
        sys.stdout.flush()
    else:
        emit({"ok": True, "value": {"connected": False}})
elif sub == "open":
    if "--path" in argv:
        idx = argv.index("--path")
        if idx + 1 < len(argv):
            target = Path(argv[idx + 1])
            (base / "opened_path.txt").write_text(
                str(target.resolve()), encoding="utf-8"
            )
            if (base / "mutate_on_open").exists() and target.is_file():
                with target.open("ab") as fp:
                    fp.write(b"\nMUTATED_BY_STUB")
                (base / "mutated_size.txt").write_text(
                    str(target.stat().st_size), encoding="utf-8"
                )
    emit({"ok": True, "value": {"sessionId": "S1"}})
elif sub == "invoke":
    env_file = base / "invoke_envelope.json"
    if env_file.exists():
        sys.stdout.write(env_file.read_text(encoding="utf-8").strip() + "\n")
        sys.stdout.flush()
    else:
        raw = json.loads((base / "raw.json").read_text(encoding="utf-8"))
        emit({"ok": True, "value": raw})
elif sub in ("session", "stop"):
    emit({"ok": True, "value": {}})
else:
    emit({"ok": False, "error": {"code": "UNKNOWN_CMD", "message": sub}})
'''.lstrip("\n")


def make_bom_b64(
    rows: Sequence[Sequence[str]] = DEFAULT_BOM_ROWS,
    header: Sequence[str] = DEFAULT_BOM_HEADER,
) -> str:
    """构造 UTF-16LE（带 FF FE 头）、TAB 分隔的 BOM base64 字符串。"""
    lines = ["\t".join(header), *("\t".join(row) for row in rows)]
    payload = b"\xff\xfe" + "\r\n".join(lines).encode("utf-16-le")
    return base64.b64encode(payload).decode("ascii")


def make_raw(**overrides: Any) -> dict[str, Any]:
    """构造符合 l1.judge、l2.run、l3.run、l4.run、l5.run 与 l6.run 要求的原始采集数据。"""
    raw: dict[str, Any] = {
        "version": "4.1.124",
        "schematics": [{"name": "Sch1", "page": "P1", "violations": []}],
        "pcbs": [
            {
                "name": "PCB1",
                "state": "passed",
                "totalCount": 0,
                "failedItems": 0,
                "violations": [],
            }
        ],
        "pcb_geometry": [json.loads(CASE1_PCB_GEOMETRY_JSON)],
        "geometry_errors": [],
        "bom_b64": make_bom_b64(),
        "enet": CASE1_ENET_TEXT,
        "enet_errors": [],
        "errors": [],
    }
    raw.update(overrides)
    return raw


def install_stub_lceda(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    raw: dict[str, Any] | None = None,
    invoke_envelope: dict[str, Any] | None = None,
    doctor_connected: bool = False,
    doctor_envelope: dict[str, Any] | None = None,
    mutate_on_open: bool = False,
) -> Path:
    """在 tmp_path 安装假 lceda-pro 脚本，并将 tmp_path 前置到 PATH（保留系统 ngspice）。"""
    if os.name != "posix":
        pytest.skip("用 shebang 脚本充当测试替身")
    stub = tmp_path / "lceda-pro"
    stub.write_text(f"#!{sys.executable}\n{STUB_LCEDA_BODY}", encoding="utf-8")
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    if raw is not None:
        (tmp_path / "raw.json").write_text(
            json.dumps(raw, ensure_ascii=False), encoding="utf-8"
        )
    if invoke_envelope is not None:
        (tmp_path / "invoke_envelope.json").write_text(
            json.dumps(invoke_envelope, ensure_ascii=False), encoding="utf-8"
        )
    doc_payload = (
        doctor_envelope
        if doctor_envelope is not None
        else {"ok": True, "value": {"connected": doctor_connected}}
    )
    (tmp_path / "doctor_envelope.json").write_text(
        json.dumps(doc_payload, ensure_ascii=False), encoding="utf-8"
    )
    if mutate_on_open:
        (tmp_path / "mutate_on_open").write_text("1", encoding="utf-8")
    orig_path = os.environ.get("PATH", "")
    new_path = f"{tmp_path}{os.pathsep}{orig_path}" if orig_path else str(tmp_path)
    monkeypatch.setenv("PATH", new_path)
    return tmp_path / "calls.log"


def make_eprj2(
    tmp_path: Path,
    name: str = "demo.eprj2",
    data: bytes = b"eprj2",
    *,
    with_spec: bool = True,
) -> Path:
    proj_dir = tmp_path / "proj"
    proj_dir.mkdir(exist_ok=True)
    proj = proj_dir / name
    proj.write_bytes(data)
    if with_spec:
        (proj_dir / "acceptance_spec.yaml").write_text(CASE1_SPEC_YAML, encoding="utf-8")
    return proj


def make_eprj3_dir(
    tmp_path: Path, name: str = "demo.eprj3", *, with_spec: bool = True
) -> tuple[Path, Path]:
    proj_dir = tmp_path / "proj_eprj3"
    proj_dir.mkdir(exist_ok=True)
    proj = proj_dir / name
    proj.write_bytes(b"eprj3")
    if with_spec:
        (proj_dir / "acceptance_spec.yaml").write_text(CASE1_SPEC_YAML, encoding="utf-8")
    return proj_dir, proj


def assert_call_sequence(calls_log: Path, *, expect_stop: bool = True) -> list[str]:
    lines = calls_log.read_text(encoding="utf-8").splitlines()
    subcmds = [line.split()[0] for line in lines]
    expected = (
        ["doctor", "doctor", "open", "invoke", "session", "stop"]
        if expect_stop
        else ["doctor", "doctor", "open", "invoke", "session"]
    )
    assert subcmds == expected
    assert lines[4].startswith("session close ")
    assert "--destroy" in lines[4]
    if not expect_stop:
        assert "stop" not in subcmds
    return lines


def assert_pack_v9_semantics(pack: dict[str, Any], pack_path: Path | None = None) -> None:
    """校验证据包 schema_version=9、顶层字段顺序、L8 追溯字段、证书与防篡改清单。"""
    assert pack["schema_version"] == 9
    assert pack["note"] == EVIDENCE_NOTE
    keys = list(pack.keys())
    verdict_idx = keys.index("verdict")
    assert keys[verdict_idx : verdict_idx + 6] == [
        "verdict",
        "blocking_reasons",
        "human_eco",
        "conditionals",
        "not_run",
        "note",
    ]
    for field_name in ("blocking_reasons", "human_eco", "conditionals", "not_run"):
        assert isinstance(pack[field_name], list)
        assert all("[NOT_RUN]" not in item for item in pack[field_name])
        assert all("[HUMAN_ECO]" not in item for item in pack[field_name])

    assert isinstance(pack["tool"], dict)
    assert pack["tool"]["name"] == "boardproof"
    assert "version" in pack["tool"]
    assert pack["disclaimers"] == list(l8.DISCLAIMERS)
    assert isinstance(pack["traceability_matrix"], list)
    assert len(pack["traceability_matrix"]) >= 8

    l8_layer = pack["layers"]["L8"]
    assert l8_layer["status"] == "PASS"
    assert l8_layer["required"] is True
    assert l8_layer["name"] == "追溯证书"
    assert l8_layer["note"] == l8.L8_NOTE
    assert isinstance(l8_layer["files"], list)
    assert "trust_evidence_pack.json" in l8_layer["files"]
    assert "TRUST_CERTIFICATE.md" in l8_layer["files"]
    assert "TRUST_CERTIFICATE.html" in l8_layer["files"]
    assert "artifact_manifest.json" not in l8_layer["files"]

    if pack_path is not None:
        bundle_dir = pack_path.parent
        assert (bundle_dir / "TRUST_CERTIFICATE.md").is_file()
        assert (bundle_dir / "TRUST_CERTIFICATE.html").is_file()
        assert (bundle_dir / "artifact_manifest.json").is_file()
        assert l8.verify_pack(bundle_dir) == []


def parse_cli_verify_output(output: str) -> tuple[str, dict[str, list[str]], Path]:
    """解析 `boardproof verify` 标准输出，返回 (verdict, 分段条目映射, 证据包路径)。"""
    lines = output.splitlines()
    assert len(lines) >= 2
    verdict = lines[0]
    assert lines[-1].startswith("证据包：")
    pack_path = Path(lines[-1].removeprefix("证据包："))

    valid_titles = {title for title, _ in CLI_SECTIONS}
    sections: dict[str, list[str]] = {}
    current_title: str | None = None
    skipping_warn_items = False
    for line in lines[1:-1]:
        if line == "L7：非必需，未运行":
            # 展示行，不属于四段列表，也不写入 not_run
            skipping_warn_items = False
            continue
        if line == "超限预警项（实际值 / 门限 / 倍数）：":
            skipping_warn_items = True
            current_title = None
            continue
        if line in valid_titles:
            skipping_warn_items = False
            assert line not in sections
            current_title = line
            sections[current_title] = []
        elif skipping_warn_items:
            assert line.startswith("- ")
            continue
        else:
            assert current_title is not None
            assert line.startswith("- ")
            sections[current_title].append(line.removeprefix("- "))

    return verdict, sections, pack_path


@pytest.mark.parametrize("project_kind", ["eprj2", "eprj3_dir"])
def test_verify_l1_pass_is_conditional_with_unimplemented_layers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, project_kind: str
):
    calls_log = install_stub_lceda(tmp_path, monkeypatch, raw=make_raw())
    target = make_eprj2(tmp_path) if project_kind == "eprj2" else make_eprj3_dir(tmp_path)[0]

    decision, pack_path = run_verify(target, tmp_path / "out")
    pack = json.loads(pack_path.read_text(encoding="utf-8"))

    expected_not_run = [f"{code} {name}" for code, name in UNIMPLEMENTED_LAYERS]
    assert UNIMPLEMENTED_LAYERS == ()
    assert expected_not_run == []
    assert decision.verdict is Verdict.CONDITIONAL
    assert decision.reasons == []
    assert decision.human_eco == []
    assert decision.conditionals == [EXPECTED_L3_D1_COND]
    assert any("[L3] D1 结温未检" in item for item in decision.conditionals)
    assert decision.not_run == []
    assert all("L8" not in item for item in decision.not_run)
    assert all("L7" not in item for item in decision.not_run)
    assert all("L6" not in item for item in decision.not_run)
    assert all("L5" not in item for item in decision.not_run)
    assert all("L4" not in item for item in decision.not_run)
    assert all("L3" not in item for item in decision.not_run)
    assert all("L2" not in item for item in decision.not_run)

    assert_pack_v9_semantics(pack, pack_path)
    assert pack["verdict"] == "CONDITIONAL"
    assert pack["blocking_reasons"] == []
    assert pack["human_eco"] == []
    assert pack["conditionals"] == [EXPECTED_L3_D1_COND]
    assert pack["not_run"] == []
    assert pack["layers"]["L1"]["status"] == "PASS"
    assert pack["layers"]["L1"]["conditionals"] == []
    assert pack["layers"]["L1"]["cleanup"] == {
        "server_preexisting": False,
        "session_close": "ok",
        "stop": "ok",
    }
    l2_layer = pack["layers"]["L2"]
    assert l2_layer["status"] == "PASS"
    assert l2_layer["required"] is True
    assert l2_layer["name"] == "ngspice 仿真"
    assert l2_layer["reasons"] == []
    assert isinstance(l2_layer["netlist"], str) and "IDEAL_LDO" in l2_layer["netlist"]
    assert isinstance(l2_layer["models"], list) and len(l2_layer["models"]) == 6
    assert isinstance(l2_layer["points"], list) and len(l2_layer["points"]) == 3
    l3_layer = pack["layers"]["L3"]
    assert l3_layer["status"] == "WARN"
    assert l3_layer["required"] is True
    assert l3_layer["name"] == "降额"
    assert l3_layer["reasons"] == []
    assert l3_layer["conditionals"] == [EXPECTED_L3_D1_COND]
    assert isinstance(l3_layer["rows"], list) and len(l3_layer["rows"]) > 0
    l4_layer = pack["layers"]["L4"]
    assert l4_layer["status"] == "PASS"
    assert l4_layer["required"] is True
    assert l4_layer["name"] == "爬电/电气间隙"
    assert l4_layer["reasons"] == []
    assert l4_layer["note"] == "仅一个电压组，无需隔离对"
    assert isinstance(l4_layer["net_pairs"], list) and len(l4_layer["net_pairs"]) > 0
    l5_layer = pack["layers"]["L5"]
    assert l5_layer["status"] == "PASS"
    assert l5_layer["required"] is True
    assert l5_layer["name"] == "I²R 估算"
    assert l5_layer["reasons"] == []
    assert l5_layer["conditionals"] == []
    assert isinstance(l5_layer["rows"], list) and len(l5_layer["rows"]) == 4
    l6_layer = pack["layers"]["L6"]
    assert l6_layer["status"] == "PASS"
    assert l6_layer["required"] is True
    assert l6_layer["name"] == "变异自证"
    assert l6_layer["reasons"] == []
    assert l6_layer["conditionals"] == []
    assert l6_layer["min_kill_rate"] == 1.0
    assert l6_layer["kill_rate"] == 1.0
    assert l6_layer["counts"] == {
        "total": 5,
        "valid": 4,
        "killed": 4,
        "not_applicable": 1,
        "invalid": 0,
    }
    assert pack["layers"]["L7"] == {
        "status": "NOT_RUN",
        "required": False,
        "name": "多模型台账",
    }
    assert pack["layers"]["L8"]["status"] == "PASS"
    assert pack["layers"]["L8"]["required"] is True
    assert pack["project"]["unchanged"] is True

    bundle_dir = pack_path.parent
    assert (bundle_dir / "artifacts" / "acceptance_spec.yaml").is_file()
    assert (bundle_dir / "artifacts" / "profile_desktop.yaml").is_file()
    assert (bundle_dir / "artifacts" / "netlist.enet").is_file()
    assert (bundle_dir / "artifacts" / "l2_netlist.cir").is_file()

    assert_call_sequence(calls_log, expect_stop=True)


def test_verify_l1_warn_only_is_conditional(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    raw = make_raw(
        schematics=[
            {
                "name": "Sch1",
                "page": "P1",
                "violations": [{"rule": "FloatingPin", "type": "warn"}],
            }
        ]
    )
    calls_log = install_stub_lceda(tmp_path, monkeypatch, raw=raw)
    proj = make_eprj2(tmp_path)

    decision, pack_path = run_verify(proj, tmp_path / "out")
    pack = json.loads(pack_path.read_text(encoding="utf-8"))

    expected_warn = "[L1] 原理图「Sch1/P1」存在 1 条 ERC/DRC 警告（FloatingPin(warn)）"
    expected_conditionals = [expected_warn, EXPECTED_L3_D1_COND]

    assert decision.verdict is Verdict.CONDITIONAL
    assert decision.reasons == []
    assert decision.human_eco == []
    assert decision.conditionals == expected_conditionals
    assert decision.not_run == []
    assert all("L7" not in item for item in decision.not_run)

    assert_pack_v9_semantics(pack, pack_path)
    assert pack["verdict"] == "CONDITIONAL"
    assert pack["blocking_reasons"] == []
    assert pack["human_eco"] == []
    assert pack["conditionals"] == expected_conditionals
    assert pack["layers"]["L1"]["conditionals"] == [expected_warn]
    assert pack["layers"]["L3"]["conditionals"] == [EXPECTED_L3_D1_COND]
    assert pack["not_run"] == []
    assert pack["layers"]["L1"]["status"] == "WARN"
    assert pack["layers"]["L1"]["reasons"] == []
    assert pack["layers"]["L1"]["summary"]["schematic_violations"] == 0
    assert pack["layers"]["L1"]["summary"]["schematic_warnings"] == 1
    assert pack["layers"]["L2"]["status"] == "PASS"
    assert pack["layers"]["L3"]["status"] == "WARN"
    assert pack["layers"]["L4"]["status"] == "PASS"
    assert pack["layers"]["L5"]["status"] == "PASS"
    assert pack["layers"]["L6"]["status"] == "PASS"
    assert pack["layers"]["L6"]["kill_rate"] == 1.0
    assert pack["layers"]["L7"]["required"] is False
    assert pack["layers"]["L8"]["status"] == "PASS"
    assert pack["project"]["unchanged"] is True

    assert_call_sequence(calls_log, expect_stop=True)


@pytest.mark.parametrize(
    (
        "raw",
        "invoke_envelope",
        "expected_l1_status",
        "expected_l6_status",
        "expected_substr",
        "expected_conditionals",
    ),
    [
        pytest.param(
            make_raw(
                schematics=[
                    {
                        "name": "Sch1",
                        "page": "P1",
                        "violations": [{"rule": "FloatingPin", "type": "error"}],
                    }
                ]
            ),
            None,
            "FAIL",
            "PASS",
            "FloatingPin",
            [EXPECTED_L3_D1_COND],
            id="schematic_violation",
        ),
        pytest.param(
            make_raw(
                pcbs=[
                    {
                        "name": "PCB1",
                        "state": "failed",
                        "totalCount": 1,
                        "failedItems": 1,
                        "violations": [{"ruleName": "Clearance"}],
                    }
                ]
            ),
            None,
            "FAIL",
            "PASS",
            "Clearance",
            [EXPECTED_L3_D1_COND],
            id="pcb_failed",
        ),
        pytest.param(
            None,
            {"ok": False, "error": {"code": "X", "message": "boom"}},
            "ERROR",
            "ERROR",
            "boom",
            [],
            id="invoke_ok_false",
        ),
        pytest.param(
            make_raw(errors=["采集脚本内部异常"]),
            None,
            "ERROR",
            "ERROR",
            "采集脚本内部异常",
            [EXPECTED_L3_D1_COND],
            id="raw_errors_non_empty",
        ),
    ],
)
def test_verify_blocked_scenarios_and_always_cleanup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    raw: dict[str, Any] | None,
    invoke_envelope: dict[str, Any] | None,
    expected_l1_status: str,
    expected_l6_status: str,
    expected_substr: str,
    expected_conditionals: list[str],
):
    calls_log = install_stub_lceda(
        tmp_path, monkeypatch, raw=raw, invoke_envelope=invoke_envelope
    )
    proj = make_eprj2(tmp_path)

    decision, pack_path = run_verify(proj, tmp_path / "out")
    pack = json.loads(pack_path.read_text(encoding="utf-8"))

    assert decision.verdict is Verdict.BLOCKED
    assert decision.reasons
    assert decision.human_eco == []
    assert decision.conditionals == expected_conditionals
    assert decision.not_run == []
    assert any("[L1]" in reason for reason in decision.reasons)
    assert any(expected_substr in reason for reason in decision.reasons)

    assert_pack_v9_semantics(pack, pack_path)
    assert pack["verdict"] == "BLOCKED"
    assert pack["layers"]["L1"]["status"] == expected_l1_status
    assert pack["layers"]["L1"]["conditionals"] == []
    assert pack["layers"]["L6"]["status"] == expected_l6_status
    assert pack["blocking_reasons"] == decision.reasons
    assert pack["human_eco"] == []
    assert pack["conditionals"] == expected_conditionals
    assert pack["not_run"] == []
    assert pack["project"]["unchanged"] is True

    assert_call_sequence(calls_log, expect_stop=True)


def test_verify_missing_spec_is_blocked_with_l2_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    calls_log = install_stub_lceda(tmp_path, monkeypatch, raw=make_raw())
    proj = make_eprj2(tmp_path, with_spec=False)

    decision, pack_path = run_verify(proj, tmp_path / "out")
    pack = json.loads(pack_path.read_text(encoding="utf-8"))

    assert decision.verdict is Verdict.BLOCKED
    assert any("[L2]" in r for r in decision.reasons)
    assert_pack_v9_semantics(pack, pack_path)
    assert pack["layers"]["L1"]["status"] == "PASS"
    assert pack["layers"]["L2"]["status"] == "ERROR"
    assert pack["layers"]["L3"]["status"] == "ERROR"
    assert pack["layers"]["L4"]["status"] == "ERROR"
    assert pack["layers"]["L5"]["status"] == "ERROR"
    assert pack["layers"]["L6"]["status"] == "ERROR"
    assert any("[L2]" in r for r in pack["blocking_reasons"])
    assert any("[L3]" in r for r in pack["blocking_reasons"])
    assert any("[L4]" in r for r in pack["blocking_reasons"])
    assert any("[L5]" in r for r in pack["blocking_reasons"])
    assert any("[L6]" in r for r in pack["blocking_reasons"])
    assert_call_sequence(calls_log, expect_stop=True)


def test_verify_spec_missing_l3_is_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    calls_log = install_stub_lceda(tmp_path, monkeypatch, raw=make_raw())
    proj = make_eprj2(tmp_path, with_spec=False)
    spec_doc = yaml.safe_load(CASE1_SPEC_YAML)
    spec_doc.pop("l3", None)
    (proj.parent / "acceptance_spec.yaml").write_text(
        yaml.safe_dump(spec_doc, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )

    decision, pack_path = run_verify(proj, tmp_path / "out")
    pack = json.loads(pack_path.read_text(encoding="utf-8"))

    assert decision.verdict is Verdict.BLOCKED
    assert_pack_v9_semantics(pack, pack_path)
    assert pack["layers"]["L1"]["status"] == "PASS"
    assert pack["layers"]["L2"]["status"] == "PASS"
    assert pack["layers"]["L3"]["status"] == "ERROR"
    assert pack["layers"]["L4"]["status"] == "PASS"
    assert pack["layers"]["L5"]["status"] == "PASS"
    assert pack["layers"]["L6"]["status"] == "ERROR"
    assert any("[L3]" in r for r in pack["blocking_reasons"])
    assert_call_sequence(calls_log, expect_stop=True)


def test_verify_enet_errors_is_blocked_without_breaking_l1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    raw = make_raw(enet=None, enet_errors=["导出网表失败：原理图未打开"])
    calls_log = install_stub_lceda(tmp_path, monkeypatch, raw=raw)
    proj = make_eprj2(tmp_path)

    decision, pack_path = run_verify(proj, tmp_path / "out")
    pack = json.loads(pack_path.read_text(encoding="utf-8"))

    assert decision.verdict is Verdict.BLOCKED
    assert_pack_v9_semantics(pack, pack_path)
    assert pack["layers"]["L1"]["status"] == "PASS"
    assert pack["layers"]["L2"]["status"] == "ERROR"
    assert pack["layers"]["L3"]["status"] == "ERROR"
    assert pack["layers"]["L4"]["status"] == "PASS"
    assert pack["layers"]["L5"]["status"] == "PASS"
    assert pack["layers"]["L6"]["status"] == "ERROR"
    assert any("[L2]" in r and "导出网表失败" in r for r in pack["blocking_reasons"])
    assert_call_sequence(calls_log, expect_stop=True)


def test_verify_empty_pcb_geometry_is_blocked_with_l4_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    raw = make_raw(pcb_geometry=[], geometry_errors=[])
    calls_log = install_stub_lceda(tmp_path, monkeypatch, raw=raw)
    proj = make_eprj2(tmp_path)

    decision, pack_path = run_verify(proj, tmp_path / "out")
    pack = json.loads(pack_path.read_text(encoding="utf-8"))

    assert decision.verdict is Verdict.BLOCKED
    assert any("[L4]" in r for r in decision.reasons)
    assert_pack_v9_semantics(pack, pack_path)
    assert pack["verdict"] == "BLOCKED"
    assert pack["layers"]["L1"]["status"] == "PASS"
    assert pack["layers"]["L2"]["status"] == "PASS"
    assert pack["layers"]["L3"]["status"] == "WARN"
    assert pack["layers"]["L4"]["status"] == "ERROR"
    assert pack["layers"]["L5"]["status"] == "ERROR"
    assert pack["layers"]["L6"]["status"] == "ERROR"
    assert any("[L4]" in r for r in pack["blocking_reasons"])
    assert any("[L5]" in r for r in pack["blocking_reasons"])
    assert_call_sequence(calls_log, expect_stop=True)


def test_verify_l6_fail_is_unverified_checker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    calls_log = install_stub_lceda(tmp_path, monkeypatch, raw=make_raw())
    proj = make_eprj2(tmp_path, with_spec=False)
    spec_doc = yaml.safe_load(CASE1_SPEC_YAML)
    for mutant in spec_doc["l6"]["mutants"]:
        if mutant["id"] == "M4_BOM_NO_LCSC":
            mutant["expected_layer"] = "L4"
    (proj.parent / "acceptance_spec.yaml").write_text(
        yaml.safe_dump(spec_doc, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )

    decision, pack_path = run_verify(proj, tmp_path / "out")
    pack = json.loads(pack_path.read_text(encoding="utf-8"))

    assert decision.verdict is Verdict.UNVERIFIED_CHECKER
    assert any("[UNVERIFIED_CHECKER]" in r for r in decision.reasons)
    assert_pack_v9_semantics(pack, pack_path)
    assert pack["verdict"] == "UNVERIFIED_CHECKER"
    assert pack["layers"]["L5"]["status"] == "PASS"
    assert pack["layers"]["L6"]["status"] == "FAIL"
    assert pack["layers"]["L6"]["kill_rate"] == 0.75
    assert pack["layers"]["L6"]["min_kill_rate"] == 1.0
    assert_call_sequence(calls_log, expect_stop=True)


def test_verify_skips_stop_when_lceda_server_preexisting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    calls_log = install_stub_lceda(
        tmp_path, monkeypatch, raw=make_raw(), doctor_connected=True
    )
    proj = make_eprj2(tmp_path)

    decision, pack_path = run_verify(proj, tmp_path / "out")
    pack = json.loads(pack_path.read_text(encoding="utf-8"))

    assert decision.verdict is Verdict.CONDITIONAL
    assert_pack_v9_semantics(pack, pack_path)
    cleanup = pack["layers"]["L1"]["cleanup"]
    assert cleanup["server_preexisting"] is True
    assert cleanup["session_close"] == "ok"
    assert cleanup["stop"].startswith("跳过")
    assert_call_sequence(calls_log, expect_stop=False)


def test_verify_stops_lceda_when_server_started_by_verify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    calls_log = install_stub_lceda(
        tmp_path, monkeypatch, raw=make_raw(), doctor_connected=False
    )
    proj = make_eprj2(tmp_path)

    decision, pack_path = run_verify(proj, tmp_path / "out")
    pack = json.loads(pack_path.read_text(encoding="utf-8"))

    assert decision.verdict is Verdict.CONDITIONAL
    assert_pack_v9_semantics(pack, pack_path)
    cleanup = pack["layers"]["L1"]["cleanup"]
    assert cleanup["server_preexisting"] is False
    assert cleanup["session_close"] == "ok"
    assert cleanup["stop"] == "ok"
    assert_call_sequence(calls_log, expect_stop=True)


def test_verify_without_lceda_in_path_is_env_not_ready(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("PATH", str(tmp_path))
    proj = make_eprj2(tmp_path)

    decision, pack_path = run_verify(proj, tmp_path / "out")
    pack = json.loads(pack_path.read_text(encoding="utf-8"))
    expected_not_run = [
        L1_LAYER_LABEL,
        L2_LAYER_LABEL,
        L3_LAYER_LABEL,
        L4_LAYER_LABEL,
        L5_LAYER_LABEL,
        L6_LAYER_LABEL,
        *(f"{code} {name}" for code, name in UNIMPLEMENTED_LAYERS),
    ]

    assert decision.verdict is Verdict.ENV_NOT_READY
    assert decision.reasons
    assert decision.human_eco == []
    assert decision.conditionals == []
    assert decision.not_run == expected_not_run
    assert decision.not_run[0] == "L1 官方 ERC/DRC"
    assert decision.not_run[1] == "L2 ngspice 仿真"
    assert decision.not_run[2] == "L3 降额"
    assert decision.not_run[3] == "L4 爬电/电气间隙"
    assert decision.not_run[4] == "L5 I²R 估算"
    assert decision.not_run[5] == "L6 变异击杀率"
    assert len(decision.not_run) == 6

    assert_pack_v9_semantics(pack, pack_path)
    assert pack["verdict"] == "ENV_NOT_READY"
    assert pack["blocking_reasons"] == decision.reasons
    assert pack["human_eco"] == []
    assert pack["conditionals"] == []
    assert pack["not_run"] == expected_not_run
    assert pack["not_run"][0] == "L1 官方 ERC/DRC"
    assert pack["not_run"][1] == "L2 ngspice 仿真"
    assert pack["not_run"][2] == "L3 降额"
    assert pack["not_run"][3] == "L4 爬电/电气间隙"
    assert pack["not_run"][4] == "L5 I²R 估算"
    assert pack["not_run"][5] == "L6 变异击杀率"
    assert len(pack["not_run"]) == 6
    assert pack["layers"]["L1"]["status"] == "NOT_RUN"
    assert pack["layers"]["L2"]["status"] == "NOT_RUN"
    assert pack["layers"]["L3"]["status"] == "NOT_RUN"
    assert pack["layers"]["L3"]["required"] is True
    assert pack["layers"]["L3"]["name"] == "降额"
    assert pack["layers"]["L4"] == {
        "status": "NOT_RUN",
        "required": True,
        "name": "爬电/电气间隙",
        "reasons": [],
    }
    assert pack["layers"]["L5"] == {
        "status": "NOT_RUN",
        "required": True,
        "name": "I²R 估算",
        "reasons": [],
        "conditionals": [],
    }
    assert pack["layers"]["L6"] == {
        "status": "NOT_RUN",
        "required": True,
        "name": "变异自证",
        "reasons": [],
        "conditionals": [],
        "min_kill_rate": None,
        "kill_rate": None,
    }
    assert pack["layers"]["L8"]["status"] == "PASS"
    assert pack["project"]["unchanged"] is True
    assert not (tmp_path / "calls.log").exists()


@pytest.mark.parametrize("case", ["missing", "txt_ext", "empty_dir", "two_eprj3"])
def test_resolve_project_rejects_invalid_inputs(tmp_path: Path, case: str):
    if case == "missing":
        target = tmp_path / "not_exist.eprj2"
    elif case == "txt_ext":
        target = tmp_path / "readme.txt"
        target.write_bytes(b"hello")
    elif case == "empty_dir":
        target = tmp_path / "empty_dir"
        target.mkdir()
    else:
        target = tmp_path / "dup_eprj3"
        target.mkdir()
        (target / "a.eprj3").write_bytes(b"a")
        (target / "b.eprj3").write_bytes(b"b")

    with pytest.raises(SystemExit):
        resolve_project(target)


def test_resolve_project_accepts_valid_inputs(tmp_path: Path):
    eprj3_dir, eprj3_file = make_eprj3_dir(tmp_path)
    eprj2_file = make_eprj2(tmp_path)

    assert resolve_project(eprj3_dir) == ("eprj3", eprj3_file.resolve(), eprj3_dir.resolve())
    assert resolve_project(eprj3_file) == ("eprj3", eprj3_file.resolve(), eprj3_dir.resolve())
    assert resolve_project(eprj2_file) == ("eprj2", eprj2_file.resolve(), eprj2_file.parent.resolve())


def test_verify_protects_original_project_from_mutation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    calls_log = install_stub_lceda(
        tmp_path, monkeypatch, raw=make_raw(), mutate_on_open=True
    )
    orig_bytes = b"ORIGINAL_EPRJ2_DATA"
    proj = make_eprj2(tmp_path, data=orig_bytes)
    orig_hash = project_hash(proj)

    decision, pack_path = run_verify(proj, tmp_path / "out")
    pack = json.loads(pack_path.read_text(encoding="utf-8"))

    assert decision.verdict is Verdict.CONDITIONAL
    assert_pack_v9_semantics(pack, pack_path)
    assert (tmp_path / "opened_path.txt").read_text(encoding="utf-8") != str(proj.resolve())
    assert int((tmp_path / "mutated_size.txt").read_text(encoding="utf-8")) > len(orig_bytes)
    assert proj.read_bytes() == orig_bytes
    assert project_hash(proj) == orig_hash
    assert pack["project"]["sha256_before"] == orig_hash
    assert pack["project"]["sha256_after"] == orig_hash
    assert pack["project"]["unchanged"] is True

    assert_call_sequence(calls_log, expect_stop=True)


def test_cli_verify_conditional_exits_with_code_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    install_stub_lceda(tmp_path, monkeypatch, raw=make_raw())
    proj = make_eprj2(tmp_path)
    out_dir = tmp_path / "cli_out"

    with pytest.raises(SystemExit) as exc:
        main(["verify", str(proj), "--out", str(out_dir)])

    assert exc.value.code == 1
    out = capsys.readouterr().out
    verdict, sections, pack_path = parse_cli_verify_output(out)
    pack_files = list(out_dir.glob("*/trust_evidence_pack.json"))
    assert len(pack_files) == 1
    assert pack_path == pack_files[0].resolve()

    pack = json.loads(pack_path.read_text(encoding="utf-8"))
    assert_pack_v9_semantics(pack, pack_path)
    assert verdict == "CONDITIONAL"
    assert pack["layers"]["L2"]["status"] == "PASS"
    assert pack["layers"]["L3"]["status"] == "WARN"
    assert pack["layers"]["L4"]["status"] == "PASS"
    assert pack["layers"]["L5"]["status"] == "PASS"
    assert pack["layers"]["L6"]["status"] == "PASS"
    assert pack["layers"]["L6"]["kill_rate"] == 1.0
    assert list(sections.keys()) == ["灰区项："]
    assert "阻断原因：" not in sections
    assert "人工 ECO：" not in sections
    assert "未执行（必需）：" not in sections
    assert sections["灰区项："] == pack["conditionals"]


def test_cli_verify_explicit_spec_option(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    install_stub_lceda(tmp_path, monkeypatch, raw=make_raw())
    proj = make_eprj2(tmp_path, with_spec=False)
    external_spec = tmp_path / "custom_spec.yaml"
    external_spec.write_text(CASE1_SPEC_YAML, encoding="utf-8")
    out_dir = tmp_path / "cli_out_spec"

    with pytest.raises(SystemExit) as exc:
        main(
            [
                "verify",
                str(proj),
                "--out",
                str(out_dir),
                "--spec",
                str(external_spec),
            ]
        )

    assert exc.value.code == 1
    verdict, _, pack_path = parse_cli_verify_output(capsys.readouterr().out)
    pack = json.loads(pack_path.read_text(encoding="utf-8"))
    assert_pack_v9_semantics(pack, pack_path)
    assert verdict == "CONDITIONAL"
    assert pack["layers"]["L2"]["status"] == "PASS"
    assert pack["layers"]["L2"]["spec_path"] == str(external_spec.resolve())
    assert pack["layers"]["L3"]["status"] == "WARN"
    assert pack["layers"]["L3"]["spec_path"] == str(external_spec.resolve())
    assert pack["layers"]["L4"]["status"] == "PASS"
    assert pack["layers"]["L4"]["spec_path"] == str(external_spec.resolve())
    assert pack["layers"]["L5"]["status"] == "PASS"
    assert pack["layers"]["L5"]["spec_path"] == str(external_spec.resolve())
    assert pack["layers"]["L6"]["status"] == "PASS"
    assert pack["layers"]["L6"]["spec_path"] == str(external_spec.resolve())


@pytest.mark.parametrize(
    ("raw", "expected_verdict", "expected_titles"),
    [
        pytest.param(
            make_raw(),
            "CONDITIONAL",
            ["灰区项："],
            id="conditional_l1_pass",
        ),
        pytest.param(
            make_raw(
                schematics=[
                    {
                        "name": "Sch1",
                        "page": "P1",
                        "violations": [{"rule": "FloatingPin", "type": "warn"}],
                    }
                ]
            ),
            "CONDITIONAL",
            ["灰区项："],
            id="conditional_l1_warn",
        ),
        pytest.param(
            make_raw(
                schematics=[
                    {
                        "name": "Sch1",
                        "page": "P1",
                        "violations": [{"rule": "FloatingPin", "type": "error"}],
                    }
                ]
            ),
            "BLOCKED",
            ["阻断原因：", "灰区项："],
            id="blocked_l1_fail",
        ),
    ],
)
def test_cli_verify_output_matches_evidence_pack_sections(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    raw: dict[str, Any],
    expected_verdict: str,
    expected_titles: list[str],
):
    install_stub_lceda(tmp_path, monkeypatch, raw=raw)
    proj = make_eprj2(tmp_path)
    out_dir = tmp_path / "cli_out"

    with pytest.raises(SystemExit) as exc:
        main(["verify", str(proj), "--out", str(out_dir)])

    assert exc.value.code == 1
    verdict, sections, pack_path = parse_cli_verify_output(capsys.readouterr().out)
    pack_files = list(out_dir.glob("*/trust_evidence_pack.json"))
    assert len(pack_files) == 1
    assert pack_path == pack_files[0].resolve()

    pack = json.loads(pack_path.read_text(encoding="utf-8"))
    assert_pack_v9_semantics(pack, pack_path)
    assert verdict == pack["verdict"] == expected_verdict
    assert list(sections.keys()) == expected_titles
    for title, pack_key in CLI_SECTIONS:
        if pack[pack_key]:
            assert title in sections
            assert sections[title] == pack[pack_key]
        else:
            assert title not in sections


@pytest.mark.parametrize(
    ("decision_spec", "expected_verdict", "expected_titles"),
    [
        pytest.param(
            (
                Verdict.BLOCKED,
                ["[L1] ERC 报错 1"],
                ["移动板框 J1", "重布 N1"],
                ["[L1] 原理图警告 1"],
            ),
            "BLOCKED",
            ["阻断原因：", "人工 ECO：", "灰区项："],
            id="blocked_all_three_sections",
        ),
        pytest.param(
            (
                Verdict.HOLD_FOR_HUMAN_ECO,
                [],
                ["移动板框 J1"],
                [],
            ),
            "HOLD_FOR_HUMAN_ECO",
            ["人工 ECO："],
            id="hold_for_human_eco_only",
        ),
        pytest.param(
            (
                Verdict.HOLD_FOR_HUMAN_ECO,
                [],
                ["移动板框 J1", "更换接口封装"],
                ["[L1] 原理图警告 1"],
            ),
            "HOLD_FOR_HUMAN_ECO",
            ["人工 ECO：", "灰区项："],
            id="hold_for_human_eco_with_conditionals",
        ),
    ],
)
def test_cli_verify_human_eco_output_and_evidence_pack_order(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    decision_spec: tuple[Verdict, list[str], list[str], list[str]],
    expected_verdict: str,
    expected_titles: list[str],
):
    install_stub_lceda(tmp_path, monkeypatch, raw=make_raw())
    proj = make_eprj2(tmp_path)
    out_dir = tmp_path / "cli_out"

    verdict_enum, reasons, human_eco, conditionals = decision_spec
    monkeypatch.setattr(
        verify_mod,
        "arbitrate",
        lambda evidence: Decision(
            verdict_enum,
            list(reasons),
            human_eco=list(human_eco),
            conditionals=list(conditionals),
            not_run=list(evidence.not_run),
        ),
    )

    with pytest.raises(SystemExit) as exc:
        main(["verify", str(proj), "--out", str(out_dir)])

    assert exc.value.code == 1
    verdict, sections, pack_path = parse_cli_verify_output(capsys.readouterr().out)
    pack_files = list(out_dir.glob("*/trust_evidence_pack.json"))
    assert len(pack_files) == 1
    assert pack_path == pack_files[0].resolve()

    pack = json.loads(pack_path.read_text(encoding="utf-8"))
    assert_pack_v9_semantics(pack, pack_path)
    assert verdict == pack["verdict"] == expected_verdict
    assert pack["blocking_reasons"] == reasons
    assert pack["human_eco"] == human_eco
    assert pack["conditionals"] == conditionals
    assert list(sections.keys()) == expected_titles
    for title, pack_key in CLI_SECTIONS:
        if pack[pack_key]:
            assert title in sections
            assert sections[title] == pack[pack_key]
        else:
            assert title not in sections


def test_verify_fix_plan_disabled_by_default_and_noop_on_clean_board(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    install_stub_lceda(tmp_path, monkeypatch, raw=make_raw())
    proj = make_eprj2(tmp_path)
    before = proj.read_bytes()

    decision, pack_path = run_verify(proj, tmp_path / "out")
    pack = json.loads(pack_path.read_text(encoding="utf-8"))
    assert pack["fix_plan"] == {"enabled": False, "note": "未启用 --fix-plan"}
    assert decision.human_eco == []

    decision2, pack_path2 = run_verify(proj, tmp_path / "out2", fix_plan=True)
    pack2 = json.loads(pack_path2.read_text(encoding="utf-8"))
    assert decision2.verdict is decision.verdict is Verdict.CONDITIONAL
    assert decision2.human_eco == []
    assert pack2["fix_plan"]["enabled"] is True
    assert pack2["fix_plan"]["whitelist"] == ["bom_fill_supplier_part"]
    assert pack2["fix_plan"]["planned"] == []
    assert pack2["fix_plan"]["human_eco"] == []
    assert "不自动修改工程，由人执行修复" in pack2["fix_plan"]["note"]
    assert pack2["project"]["unchanged"] is True
    assert proj.read_bytes() == before
    cert = (pack_path2.parent / "TRUST_CERTIFICATE.md").read_text(encoding="utf-8")
    assert "## 修复计划（--fix-plan）" in cert


def test_verify_fix_plan_blocked_keeps_reasons_and_writes_human_eco(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    raw = make_raw(
        pcbs=[
            {
                "name": "PCB1",
                "state": "failed",
                "totalCount": 1,
                "failedItems": 1,
                "violations": [{"ruleName": "Clearance"}],
            }
        ]
    )
    install_stub_lceda(tmp_path, monkeypatch, raw=raw)
    proj = make_eprj2(tmp_path)
    before = proj.read_bytes()

    plain, _ = run_verify(proj, tmp_path / "plain")
    decision, pack_path = run_verify(proj, tmp_path / "out", fix_plan=True)
    pack = json.loads(pack_path.read_text(encoding="utf-8"))

    assert decision.verdict is Verdict.BLOCKED
    assert decision.reasons == plain.reasons  # 修复计划不改变阻断原因
    assert all("[FIX_PLAN]" not in r for r in decision.reasons)
    assert decision.human_eco and all(e.startswith("[FIX_PLAN][L1] ") for e in decision.human_eco)
    assert pack["human_eco"] == decision.human_eco
    assert [i["kind"] for i in pack["fix_plan"]["human_eco"]] == ["pcb_drc_fix"]
    assert pack["project"]["unchanged"] is True
    assert proj.read_bytes() == before

    exit_code = None
    try:
        main(["verify", str(proj), "--out", str(tmp_path / "cli"), "--fix-plan"])
    except SystemExit as exc:
        exit_code = exc.code
    out = capsys.readouterr().out
    assert exit_code == 1
    assert "人工 ECO：" in out
    assert "修复计划（白名单内，由人执行）：" in out
    assert "说明：只出修复计划，不自动修改工程，由人执行修复" in out


_EVIDENCE_LAYER_PATH_RE = re.compile(
    r"^(?:"
    r"traceability_matrix\[\d+\]\.layer"
    r"|layers\.L6\.mutants\[\d+\]\.caught_by\[\d+\]\.layer"
    r"|fix_plan\.(?:planned|human_eco)\[\d+\]\.layer"
    r")$"
)


def _collect_layer_fields(obj: Any, path: str = "") -> list[tuple[str, Any]]:
    """递归遍历证据包字典/列表，返回所有键名为 layer 的 (路径, 值) 列表。"""
    found: list[tuple[str, Any]] = []
    if isinstance(obj, dict):
        for key, val in obj.items():
            sub_path = f"{path}.{key}" if path else str(key)
            if key == "layer":
                found.append((sub_path, val))
            found.extend(_collect_layer_fields(val, sub_path))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            found.extend(_collect_layer_fields(item, f"{path}[{idx}]"))
    return found


def _assert_all_pcb_layer_fields_are_int(
    pack: dict[str, Any], *, expect_l4_fix_target: bool
) -> list[str]:
    """遍历真实证据包：断言除证据层标识（L1..L8）外，所有名为 layer 的字段均为正整数 int。"""
    all_layer_fields = _collect_layer_fields(pack)
    pcb_layer_paths: list[str] = []
    for field_path, val in all_layer_fields:
        if _EVIDENCE_LAYER_PATH_RE.match(field_path):
            assert val in {"L1", "L2", "L3", "L4", "L5", "L6", "L7", "L8"}, (
                f"证据层字段 {field_path} 值非法：{val!r}"
            )
            continue
        assert is_layer_id(val), f"PCB 层号字段 {field_path} 不是正整数 int：{val!r}"
        pcb_layer_paths.append(field_path)

    assert any(p.startswith("layers.L4.net_pairs[") for p in pcb_layer_paths)
    assert any(".clearance_worst.layer" in p for p in pcb_layer_paths)
    assert any(".creepage_worst.layer" in p for p in pcb_layer_paths)
    assert any(p.startswith("layers.L5.rows[") for p in pcb_layer_paths)
    assert any(
        p.startswith("layers.L6.mutants[") and ".evidence.pcbs[" in p
        for p in pcb_layer_paths
    )
    assert any(
        re.match(r"^fix_plan\.human_eco\[\d+\]\.target\.layer$", p)
        for p in pcb_layer_paths
    )
    if expect_l4_fix_target:
        assert any(
            re.match(r"^fix_plan\.human_eco\[\d+\]\.target\.clearance\.layer$", p)
            for p in pcb_layer_paths
        )
        assert any(
            re.match(r"^fix_plan\.human_eco\[\d+\]\.target\.creepage\.layer$", p)
            for p in pcb_layer_paths
        )
    return pcb_layer_paths


def _make_lv_hv_stub_raw_and_spec(
    *,
    min_clearance_mm: float = 2.0,
    min_creepage_mm: float = 2.5,
) -> tuple[dict[str, Any], str]:
    """构造 lv/hv 两组隔离板（hv 走线 0.254mm、3A、lv–hv 间距 4.0mm）的完整采集数据与 spec。"""
    mm_to_mil = 1.0 / 0.0254

    def _pad(cx_mm: float, cy_mm: float, net: str, layer: int = 1) -> dict[str, Any]:
        return {
            "primitiveType": "Pad",
            "layer": layer,
            "x": cx_mm * mm_to_mil,
            "y": cy_mm * mm_to_mil,
            "rotation": 0.0,
            "pad": ["RECT", 1.0 * mm_to_mil, 1.0 * mm_to_mil, 0],
            "net": net,
            "hole": None,
            "metallization": True,
            "specialPad": [],
        }

    def _line(
        x1_mm: float,
        y1_mm: float,
        x2_mm: float,
        y2_mm: float,
        width_mm: float,
        net: str,
        layer: int = 1,
    ) -> dict[str, Any]:
        return {
            "primitiveType": "Line",
            "net": net,
            "layer": layer,
            "startX": x1_mm * mm_to_mil,
            "startY": y1_mm * mm_to_mil,
            "endX": x2_mm * mm_to_mil,
            "endY": y2_mm * mm_to_mil,
            "lineWidth": width_mm * mm_to_mil,
        }

    outline = {
        "primitiveType": "Polyline",
        "net": None,
        "layer": 11,
        "polygon": {
            "polygon": [
                0.0,
                0.0,
                "L",
                0.0,
                40.0 * mm_to_mil,
                80.0 * mm_to_mil,
                40.0 * mm_to_mil,
                80.0 * mm_to_mil,
                0.0,
                0.0,
                0.0,
            ]
        },
        "lineWidth": 10,
    }

    pcb_geom = {
        "name": "PCB1",
        "uuid": "lv-hv-pcb-uuid",
        "pads": [
            # lv 焊盘右边缘 x = 10.5mm；hv 焊盘左边缘 x = 14.5mm -> 边到边最小间隙 4.0mm
            _pad(10.0, 15.0, "5V", layer=1),
            _pad(6.0, 20.0, "MID", layer=1),
            _pad(10.0, 25.0, "GND", layer=1),
            _pad(15.0, 15.0, "HV_A", layer=1),
            _pad(15.0, 25.0, "HV_B", layer=1),
        ],
        "lines": [
            _line(5.0, 15.0, 10.0, 15.0, 0.254, "5V", layer=1),
            _line(2.0, 20.0, 6.0, 20.0, 0.254, "MID", layer=1),
            _line(5.0, 25.0, 10.0, 25.0, 0.254, "GND", layer=1),
            # hv 走线宽 0.254mm（10mil）、长 50mm，3A 下触发 L5 WARN
            _line(15.0, 15.0, 65.0, 15.0, 0.254, "HV_A", layer=1),
            _line(15.0, 25.0, 65.0, 25.0, 0.254, "HV_B", layer=1),
        ],
        "vias": [],
        "arcs": [],
        "polylines": [outline],
        "fills": [],
        "pours": [],
        "poureds": [],
        "regions": [],
    }

    enet = json.dumps(
        {
            "version": "2.0.0",
            "components": {
                "gge1": {
                    "props": {"Designator": "J1", "Supplier Part": "C492401"},
                    "pinInfoMap": {
                        "1": {"name": "1", "number": "1", "net": "5V"},
                        "2": {"name": "2", "number": "2", "net": "GND"},
                    },
                },
                "gge2": {
                    "props": {
                        "Designator": "R1",
                        "Value": "1kΩ",
                        "Power(Watts)": "100mW",
                        "Supplier Part": "C21190",
                    },
                    "pinInfoMap": {
                        "1": {"name": "1", "number": "1", "net": "5V"},
                        "2": {"name": "2", "number": "2", "net": "MID"},
                    },
                },
                "gge3": {
                    "props": {
                        "Designator": "R2",
                        "Value": "1kΩ",
                        "Power(Watts)": "100mW",
                        "Supplier Part": "C21190",
                    },
                    "pinInfoMap": {
                        "1": {"name": "1", "number": "1", "net": "MID"},
                        "2": {"name": "2", "number": "2", "net": "GND"},
                    },
                },
                "gge4": {
                    "props": {"Designator": "J2", "Supplier Part": "C474881"},
                    "pinInfoMap": {
                        "1": {"name": "1", "number": "1", "net": "HV_A"},
                        "2": {"name": "2", "number": "2", "net": "HV_B"},
                    },
                },
            },
        },
        ensure_ascii=False,
    )

    bom_b64 = make_bom_b64(
        rows=(
            ("1", "J1", "1", "HDR-2P", "C492401"),
            ("2", "R1", "1", "R0603", "C21190"),
            ("3", "R2", "1", "R0603", "C21190"),
            ("4", "J2", "1", "TERM-2P", "C474881"),
        )
    )

    raw = make_raw(pcb_geometry=[pcb_geom], enet=enet, bom_b64=bom_b64)

    spec_doc = {
        "schema_version": 1,
        "l2": {
            "supply": {"net": "5V", "ground_net": "GND", "vin_points_v": [5.0]},
            "tran": {"step_s": 1.0e-5, "stop_s": 1.0e-3},
            "ngspice_timeout_s": 60,
            "assertions": [
                {
                    "id": "V_MID",
                    "net": "MID",
                    "nominal_v": 2.5,
                    "tolerance_pct": 5,
                }
            ],
            "models": {
                "J1": {"kind": "port"},
                "J2": {"kind": "port"},
            },
        },
        "l3": {
            "parts": {
                "J1": {
                    "category": "connector",
                    "ratings": {
                        "current_a": {"value": 3, "source": "测试用示例值"},
                        "dwv_v": {"value": 500, "source": "测试用示例值"},
                        "voltage_working_v": {"value": 250, "source": "测试用示例值"},
                        "temp_max_c": {"value": 105, "source": "测试用示例值"},
                    },
                },
                "R1": {
                    "category": "resistor",
                    "ratings": {
                        "power_w": {"value": 0.1, "source": "测试用示例值"},
                        "voltage_max_v": {"value": 75, "source": "测试用示例值"},
                        "temp_max_c": {"value": 155, "source": "测试用示例值"},
                    },
                },
                "R2": {
                    "category": "resistor",
                    "ratings": {
                        "power_w": {"value": 0.1, "source": "测试用示例值"},
                        "voltage_max_v": {"value": 75, "source": "测试用示例值"},
                        "temp_max_c": {"value": 155, "source": "测试用示例值"},
                    },
                },
                "J2": {
                    "category": "connector",
                    "ratings": {
                        "current_a": {"value": 16, "source": "测试用示例值"},
                        "dwv_v": {"value": 1600, "source": "测试用示例值"},
                        "voltage_working_v": {"value": 250, "source": "测试用示例值"},
                        "temp_max_c": {"value": 120, "source": "测试用示例值"},
                    },
                    "operating": {
                        "voltage_v": {"value": 24, "source": "测试用示例值"},
                        "current_a": {"value": 3, "source": "测试用示例值"},
                    },
                },
            }
        },
        "l4": {
            "groups": {"lv": ["5V", "GND", "MID"], "hv": ["HV_A", "HV_B"]},
            "pairs": [
                {
                    "group_a": "lv",
                    "group_b": "hv",
                    "min_clearance_mm": min_clearance_mm,
                    "min_creepage_mm": min_creepage_mm,
                    "source": "测试用示例值，非任何标准数值",
                }
            ],
        },
        "l5": {
            "copper_thickness_mm": {1: 0.035, 2: 0.035},
            "nets": [
                {"net": "5V", "current_a": 0.0025, "nominal_v": 5.0, "basis": "测试用示例值"},
                {"net": "MID", "current_a": 0.0025, "nominal_v": 2.5, "basis": "测试用示例值"},
                {"net": "GND", "current_a": 0.0025, "nominal_v": 5.0, "basis": "测试用示例值"},
                {"net": "HV_A", "current_a": 3.0, "nominal_v": 24.0, "basis": "测试用示例值：3A"},
                {"net": "HV_B", "current_a": 3.0, "nominal_v": 24.0, "basis": "测试用示例值：3A"},
            ],
        },
        "l6": {
            "min_kill_rate": 1.0,
            "mutants": [
                {
                    "id": "M1_NET_OPEN",
                    "category": "net_open",
                    "summary": "断开 R1 引脚 1",
                    "target": {"designator": "R1", "pin": "1"},
                    "expected_layer": "L2",
                },
                {
                    "id": "M3_CLEARANCE_SHRINK",
                    "category": "clearance_shrink",
                    "summary": "lv–hv 间距缩小到 1.0mm",
                    "target": {"group_a": "lv", "group_b": "hv", "to_mm": 1.0},
                    "expected_layer": "L4",
                },
                {
                    "id": "M4_BOM_NO_LCSC",
                    "category": "bom_clear_lcsc",
                    "summary": "清空 R1 立创编号",
                    "target": {"designator": "R1"},
                    "expected_layer": "L1",
                },
            ],
        },
    }
    return raw, yaml.safe_dump(spec_doc, allow_unicode=True, sort_keys=False)


def test_verify_e2e_l5_warn_hold_for_human_eco_and_pack_layer_types_all_int(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """端到端 run_verify(fix_plan=True)：L5 WARN 无阻断 → HOLD_FOR_HUMAN_ECO；加严 L4 FAIL → BLOCKED；遍历证据包断言所有 PCB layer 字段均为 int。"""
    raw, base_spec_yaml = _make_lv_hv_stub_raw_and_spec(
        min_clearance_mm=2.0, min_creepage_mm=2.5
    )
    _, strict_spec_yaml = _make_lv_hv_stub_raw_and_spec(
        min_clearance_mm=6.0, min_creepage_mm=8.0
    )
    install_stub_lceda(tmp_path, monkeypatch, raw=raw)

    proj = make_eprj2(tmp_path, with_spec=False)
    base_spec_path = proj.parent / "acceptance_spec.yaml"
    base_spec_path.write_text(base_spec_yaml, encoding="utf-8")
    strict_spec_path = tmp_path / "acceptance_spec_strict.yaml"
    strict_spec_path.write_text(strict_spec_yaml, encoding="utf-8")

    # 1. 基础门限：L4 PASS、L5 WARN、无阻断 -> HOLD_FOR_HUMAN_ECO
    decision, pack_path = run_verify(proj, tmp_path / "out_base", fix_plan=True)
    pack = json.loads(pack_path.read_text(encoding="utf-8"))
    assert_pack_v9_semantics(pack, pack_path)

    assert decision.verdict is Verdict.HOLD_FOR_HUMAN_ECO
    assert decision.reasons == []
    assert pack["layers"]["L1"]["status"] == "PASS"
    assert pack["layers"]["L2"]["status"] == "PASS"
    assert pack["layers"]["L3"]["status"] == "PASS"
    assert pack["layers"]["L4"]["status"] == "PASS"
    assert pack["layers"]["L5"]["status"] == "WARN"
    assert pack["layers"]["L6"]["status"] == "PASS"
    assert pack["layers"]["L6"]["kill_rate"] == 1.0
    assert pack["fix_plan"]["errors"] == []
    assert pack["fix_plan"]["planned"] == []
    assert [i["kind"] for i in pack["fix_plan"]["human_eco"]] == [
        "trace_widen",
        "trace_widen",
    ]
    assert len(decision.human_eco) == 2
    for eco_item in pack["fix_plan"]["human_eco"]:
        assert type(eco_item["target"]["layer"]) is int
        assert eco_item["target"]["layer"] == 1
        assert "层 1" in eco_item["action"]
        assert "?" not in eco_item["action"]

    cert_md = (pack_path.parent / "TRUST_CERTIFICATE.md").read_text(encoding="utf-8")
    cert_html = (pack_path.parent / "TRUST_CERTIFICATE.html").read_text(encoding="utf-8")
    assert "HOLD_FOR_HUMAN_ECO" in cert_md and "HOLD_FOR_HUMAN_ECO" in cert_html
    assert "层 ?" not in cert_md and "层 ?" not in cert_html

    _assert_all_pcb_layer_fields_are_int(pack, expect_l4_fix_target=False)

    # 2. 加严门限：L4 FAIL + L5 WARN -> BLOCKED，同时产出 pcb_isolation_geometry（层 1）与 trace_widen（层 1）
    strict_decision, strict_pack_path = run_verify(
        proj, tmp_path / "out_strict", spec_path=strict_spec_path, fix_plan=True
    )
    strict_pack = json.loads(strict_pack_path.read_text(encoding="utf-8"))
    assert_pack_v9_semantics(strict_pack, strict_pack_path)

    assert strict_decision.verdict is Verdict.BLOCKED
    assert strict_pack["layers"]["L4"]["status"] == "FAIL"
    assert strict_pack["layers"]["L5"]["status"] == "WARN"
    assert strict_pack["fix_plan"]["errors"] == []
    assert [i["kind"] for i in strict_pack["fix_plan"]["human_eco"]] == [
        "pcb_isolation_geometry",
        "trace_widen",
        "trace_widen",
    ]
    iso_item = strict_pack["fix_plan"]["human_eco"][0]
    assert "层 1" in iso_item["action"]
    assert "?" not in iso_item["action"]
    assert type(iso_item["target"]["clearance"]["layer"]) is int
    assert iso_item["target"]["clearance"]["layer"] == 1
    assert type(iso_item["target"]["creepage"]["layer"]) is int
    assert iso_item["target"]["creepage"]["layer"] == 1

    strict_md = (strict_pack_path.parent / "TRUST_CERTIFICATE.md").read_text(encoding="utf-8")
    strict_html = (strict_pack_path.parent / "TRUST_CERTIFICATE.html").read_text(encoding="utf-8")
    assert "层 ?" not in strict_md and "层 ?" not in strict_html

    _assert_all_pcb_layer_fields_are_int(strict_pack, expect_l4_fix_target=True)


@pytest.mark.parametrize(
    ("fault_kind", "bad_layer"),
    [
        pytest.param("l5_bad_layer", "1", id="l5_layer_str"),
        pytest.param("l5_bad_layer", True, id="l5_layer_bool"),
        pytest.param("l5_bad_layer", 0, id="l5_layer_zero"),
        pytest.param("l5_bad_layer", None, id="l5_layer_none"),
        pytest.param("l4_missing_layer", None, id="l4_worst_missing_layer"),
    ],
)
def test_verify_fix_plan_unknown_layer_blocks_and_surfaces_everywhere(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fault_kind: str,
    bad_layer: Any,
):
    """未知/缺失层号触发 fix_plan 失败闭合：run_verify(fix_plan=True) 判 BLOCKED，错误写入 reasons/fix_plan.errors/证书/CLI。"""
    is_l4_fault = fault_kind == "l4_missing_layer"
    raw, spec_yaml = _make_lv_hv_stub_raw_and_spec(
        min_clearance_mm=6.0 if is_l4_fault else 2.0,
        min_creepage_mm=8.0 if is_l4_fault else 2.5,
    )
    install_stub_lceda(tmp_path, monkeypatch, raw=raw)
    proj = make_eprj2(tmp_path, with_spec=False)
    (proj.parent / "acceptance_spec.yaml").write_text(spec_yaml, encoding="utf-8")

    orig_l5_run = l5.run
    orig_l4_run = l4.run

    if fault_kind == "l5_bad_layer":

        def _corrupted_l5_run(*args: Any, **kwargs: Any) -> l5.L5Result:
            res = orig_l5_run(*args, **kwargs)
            details = copy.deepcopy(res.details)
            for row in details["rows"]:
                if row["status"] == "WARN":
                    row["layer"] = bad_layer
                    break
            return l5.L5Result(
                status=res.status,
                reasons=list(res.reasons),
                conditionals=list(res.conditionals),
                details=details,
            )

        monkeypatch.setattr(verify_mod.l5, "run", _corrupted_l5_run)
    else:

        def _corrupted_l4_run(*args: Any, **kwargs: Any) -> l4.L4Result:
            res = orig_l4_run(*args, **kwargs)
            details = copy.deepcopy(res.details)
            for pair in details["pairs"]:
                if pair["status"] == "FAIL" and isinstance(pair.get("clearance_worst"), dict):
                    pair["clearance_worst"].pop("layer", None)
                    break
            return l4.L4Result(
                status=res.status,
                reasons=list(res.reasons),
                details=details,
            )

        monkeypatch.setattr(verify_mod.l4, "run", _corrupted_l4_run)

    # 未开启 --fix-plan 时不受 fix_plan 影响
    plain_decision, plain_pack_path = run_verify(proj, tmp_path / "out_plain", fix_plan=False)
    plain_pack = json.loads(plain_pack_path.read_text(encoding="utf-8"))
    assert plain_pack["fix_plan"] == {"enabled": False, "note": "未启用 --fix-plan"}
    assert all("[FIX_PLAN]" not in r for r in plain_decision.reasons)
    if not is_l4_fault:
        assert plain_decision.verdict is Verdict.CONDITIONAL

    # 开启 --fix-plan：必须判 BLOCKED，错误以 [LAYER_ERROR] [FIX_PLAN] 进入 decision.reasons
    decision, pack_path = run_verify(proj, tmp_path / "out_fp", fix_plan=True)
    pack = json.loads(pack_path.read_text(encoding="utf-8"))
    assert_pack_v9_semantics(pack, pack_path)

    assert pack["layers"]["L1"]["status"] == "PASS"
    assert pack["layers"]["L2"]["status"] == "PASS"
    assert pack["layers"]["L3"]["status"] == "PASS"
    assert pack["layers"]["L6"]["status"] == "PASS"
    assert decision.verdict is Verdict.BLOCKED
    assert any(r.startswith("[LAYER_ERROR] [FIX_PLAN]") for r in decision.reasons)
    assert pack["blocking_reasons"] == decision.reasons
    assert pack["fix_plan"]["errors"]
    assert all(err.startswith("[FIX_PLAN]") for err in pack["fix_plan"]["errors"])
    for err in pack["fix_plan"]["errors"]:
        assert f"[LAYER_ERROR] {err}" in decision.reasons

    cert_md = (pack_path.parent / "TRUST_CERTIFICATE.md").read_text(encoding="utf-8")
    cert_html = (pack_path.parent / "TRUST_CERTIFICATE.html").read_text(encoding="utf-8")
    assert "修复计划错误" in cert_md and "修复计划错误" in cert_html
    assert "层 ?" not in cert_md and "层 ?" not in cert_html
    for err in pack["fix_plan"]["errors"]:
        assert err in cert_md

    # CLI 同样展示 BLOCKED、阻断原因与修复计划错误，且不含「层 ?」
    with pytest.raises(SystemExit) as exc:
        main(["verify", str(proj), "--out", str(tmp_path / "out_cli"), "--fix-plan"])
    assert exc.value.code == 1
    cli_out = capsys.readouterr().out
    assert cli_out.splitlines()[0] == "BLOCKED"
    assert "[LAYER_ERROR] [FIX_PLAN]" in cli_out
    assert "修复计划错误：" in cli_out
    assert "层 ?" not in cli_out


def test_lceda_collect_rejects_non_int_geometry_layer_without_conversion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """lceda.collect 在 Python 侧对非正整数 int 的图元 layer 失败闭合，不做类型转换。"""
    raw = make_raw()
    raw["pcb_geometry"][0]["lines"][0]["layer"] = "1"
    install_stub_lceda(tmp_path, monkeypatch, raw=raw)
    proj = make_eprj2(tmp_path)

    decision, pack_path = run_verify(proj, tmp_path / "out")
    pack = json.loads(pack_path.read_text(encoding="utf-8"))

    assert decision.verdict is Verdict.BLOCKED
    assert pack["layers"]["L4"]["status"] == "ERROR"
    assert pack["layers"]["L5"]["status"] == "ERROR"
    assert any("layer 必须为正整数 int" in r for r in pack["layers"]["L4"]["reasons"])
    assert any("layer 必须为正整数 int" in r for r in pack["layers"]["L5"]["reasons"])
