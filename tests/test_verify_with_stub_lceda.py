# 使用假 lceda-pro 测试替身验证 verify 主流程、L1/L2/L3 组合、仲裁、清理、隔离保护与 CLI。
# 这是测试替身（test double），按预设脚本返回固定 JSON，用于验证 BoardProof 自身的判定与清理逻辑；不是真实 lceda-pro 的运行结果，也不代表任何工程已通过验证。

import base64
from collections.abc import Sequence
import json
import os
from pathlib import Path
import stat
import sys
from typing import Any

import pytest
import yaml

from boardproof import verify as verify_mod
from boardproof.cli import main
from boardproof.verdict_arbiter import Decision, Verdict
from boardproof.verify import (
    EVIDENCE_NOTE,
    L1_LAYER_LABEL,
    L2_LAYER_LABEL,
    L3_LAYER_LABEL,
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
    """构造符合 l1.judge、l2.run 与 l3.run 要求的原始采集数据。"""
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


def assert_pack_v5_semantics(pack: dict[str, Any]) -> None:
    """校验证据包 schema_version=5、顶层字段顺序、note 及无 [NOT_RUN]/[HUMAN_ECO] 前缀。"""
    assert pack["schema_version"] == 5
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
    for line in lines[1:-1]:
        if line in valid_titles:
            assert line not in sections
            current_title = line
            sections[current_title] = []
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
    assert [code for code, _ in UNIMPLEMENTED_LAYERS] == ["L4", "L5", "L6", "L8"]
    assert len(expected_not_run) == 4
    assert decision.verdict is Verdict.CONDITIONAL
    assert decision.reasons == []
    assert decision.human_eco == []
    assert decision.conditionals == [EXPECTED_L3_D1_COND]
    assert any("[L3] D1 结温未检" in item for item in decision.conditionals)
    assert decision.not_run == expected_not_run
    assert all("L7" not in item for item in decision.not_run)
    assert all("L3" not in item for item in decision.not_run)
    assert all("L2" not in item for item in decision.not_run)

    assert_pack_v5_semantics(pack)
    assert pack["verdict"] == "CONDITIONAL"
    assert pack["blocking_reasons"] == []
    assert pack["human_eco"] == []
    assert pack["conditionals"] == [EXPECTED_L3_D1_COND]
    assert pack["not_run"] == expected_not_run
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
    for code, _ in UNIMPLEMENTED_LAYERS:
        assert pack["layers"][code]["status"] == "NOT_RUN"
        assert pack["layers"][code]["required"] is True
    assert pack["layers"]["L7"] == {
        "status": "NOT_RUN",
        "required": False,
        "name": "多模型台账",
    }
    assert pack["project"]["unchanged"] is True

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
    expected_not_run = [f"{code} {name}" for code, name in UNIMPLEMENTED_LAYERS]
    expected_conditionals = [expected_warn, EXPECTED_L3_D1_COND]

    assert decision.verdict is Verdict.CONDITIONAL
    assert decision.reasons == []
    assert decision.human_eco == []
    assert decision.conditionals == expected_conditionals
    assert decision.not_run == expected_not_run
    assert all("L7" not in item for item in decision.not_run)

    assert_pack_v5_semantics(pack)
    assert pack["verdict"] == "CONDITIONAL"
    assert pack["blocking_reasons"] == []
    assert pack["human_eco"] == []
    assert pack["conditionals"] == expected_conditionals
    assert pack["layers"]["L1"]["conditionals"] == [expected_warn]
    assert pack["layers"]["L3"]["conditionals"] == [EXPECTED_L3_D1_COND]
    assert pack["not_run"] == expected_not_run
    assert pack["layers"]["L1"]["status"] == "WARN"
    assert pack["layers"]["L1"]["reasons"] == []
    assert pack["layers"]["L1"]["summary"]["schematic_violations"] == 0
    assert pack["layers"]["L1"]["summary"]["schematic_warnings"] == 1
    assert pack["layers"]["L2"]["status"] == "PASS"
    assert pack["layers"]["L3"]["status"] == "WARN"
    assert pack["layers"]["L7"]["required"] is False
    assert pack["project"]["unchanged"] is True

    assert_call_sequence(calls_log, expect_stop=True)


@pytest.mark.parametrize(
    ("raw", "invoke_envelope", "expected_l1_status", "expected_substr", "expected_conditionals"),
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
            "Clearance",
            [EXPECTED_L3_D1_COND],
            id="pcb_failed",
        ),
        pytest.param(
            None,
            {"ok": False, "error": {"code": "X", "message": "boom"}},
            "ERROR",
            "boom",
            [],
            id="invoke_ok_false",
        ),
        pytest.param(
            make_raw(errors=["采集脚本内部异常"]),
            None,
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
    expected_substr: str,
    expected_conditionals: list[str],
):
    calls_log = install_stub_lceda(
        tmp_path, monkeypatch, raw=raw, invoke_envelope=invoke_envelope
    )
    proj = make_eprj2(tmp_path)

    decision, pack_path = run_verify(proj, tmp_path / "out")
    pack = json.loads(pack_path.read_text(encoding="utf-8"))
    expected_not_run = [f"{code} {name}" for code, name in UNIMPLEMENTED_LAYERS]

    assert decision.verdict is Verdict.BLOCKED
    assert decision.reasons
    assert decision.human_eco == []
    assert decision.conditionals == expected_conditionals
    assert decision.not_run == expected_not_run
    assert len(decision.not_run) == 4
    assert any("[L1]" in reason for reason in decision.reasons)
    assert any(expected_substr in reason for reason in decision.reasons)

    assert_pack_v5_semantics(pack)
    assert pack["verdict"] == "BLOCKED"
    assert pack["layers"]["L1"]["status"] == expected_l1_status
    assert pack["layers"]["L1"]["conditionals"] == []
    assert pack["blocking_reasons"] == decision.reasons
    assert pack["human_eco"] == []
    assert pack["conditionals"] == expected_conditionals
    assert pack["not_run"] == expected_not_run
    assert len(pack["not_run"]) == 4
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
    assert_pack_v5_semantics(pack)
    assert pack["layers"]["L1"]["status"] == "PASS"
    assert pack["layers"]["L2"]["status"] == "ERROR"
    assert pack["layers"]["L3"]["status"] == "ERROR"
    assert any("[L2]" in r for r in pack["blocking_reasons"])
    assert any("[L3]" in r for r in pack["blocking_reasons"])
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
    assert_pack_v5_semantics(pack)
    assert pack["layers"]["L1"]["status"] == "PASS"
    assert pack["layers"]["L2"]["status"] == "PASS"
    assert pack["layers"]["L3"]["status"] == "ERROR"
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
    assert_pack_v5_semantics(pack)
    assert pack["layers"]["L1"]["status"] == "PASS"
    assert pack["layers"]["L2"]["status"] == "ERROR"
    assert pack["layers"]["L3"]["status"] == "ERROR"
    assert any("[L2]" in r and "导出网表失败" in r for r in pack["blocking_reasons"])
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
    assert_pack_v5_semantics(pack)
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
    assert_pack_v5_semantics(pack)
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
    assert len(decision.not_run) == 7

    assert_pack_v5_semantics(pack)
    assert pack["verdict"] == "ENV_NOT_READY"
    assert pack["blocking_reasons"] == decision.reasons
    assert pack["human_eco"] == []
    assert pack["conditionals"] == []
    assert pack["not_run"] == expected_not_run
    assert pack["not_run"][0] == "L1 官方 ERC/DRC"
    assert pack["not_run"][1] == "L2 ngspice 仿真"
    assert pack["not_run"][2] == "L3 降额"
    assert len(pack["not_run"]) == 7
    assert pack["layers"]["L1"]["status"] == "NOT_RUN"
    assert pack["layers"]["L2"]["status"] == "NOT_RUN"
    assert pack["layers"]["L3"]["status"] == "NOT_RUN"
    assert pack["layers"]["L3"]["required"] is True
    assert pack["layers"]["L3"]["name"] == "降额"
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
    assert_pack_v5_semantics(pack)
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
    assert_pack_v5_semantics(pack)
    assert verdict == "CONDITIONAL"
    assert pack["layers"]["L2"]["status"] == "PASS"
    assert pack["layers"]["L3"]["status"] == "WARN"
    assert list(sections.keys()) == ["灰区项：", "未执行（必需）："]
    assert "阻断原因：" not in sections
    assert "人工 ECO：" not in sections
    assert sections["灰区项："] == pack["conditionals"]
    assert sections["未执行（必需）："] == pack["not_run"]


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
    assert_pack_v5_semantics(pack)
    assert verdict == "CONDITIONAL"
    assert pack["layers"]["L2"]["status"] == "PASS"
    assert pack["layers"]["L2"]["spec_path"] == str(external_spec.resolve())
    assert pack["layers"]["L3"]["status"] == "WARN"
    assert pack["layers"]["L3"]["spec_path"] == str(external_spec.resolve())


@pytest.mark.parametrize(
    ("raw", "expected_verdict", "expected_titles"),
    [
        pytest.param(
            make_raw(),
            "CONDITIONAL",
            ["灰区项：", "未执行（必需）："],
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
            ["灰区项：", "未执行（必需）："],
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
            ["阻断原因：", "灰区项：", "未执行（必需）："],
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
    assert_pack_v5_semantics(pack)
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
            ["阻断原因：", "人工 ECO：", "灰区项：", "未执行（必需）："],
            id="blocked_all_four_sections",
        ),
        pytest.param(
            (
                Verdict.HOLD_FOR_HUMAN_ECO,
                [],
                ["移动板框 J1"],
                [],
            ),
            "HOLD_FOR_HUMAN_ECO",
            ["人工 ECO：", "未执行（必需）："],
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
            ["人工 ECO：", "灰区项：", "未执行（必需）："],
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
    assert_pack_v5_semantics(pack)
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
