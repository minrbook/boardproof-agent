# 使用假 lceda-pro 测试替身验证 verify 主流程、仲裁、清理、隔离保护与 CLI。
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

from boardproof.cli import main
from boardproof.verdict_arbiter import Verdict
from boardproof.verify import (
    UNIMPLEMENTED_LAYERS,
    project_hash,
    resolve_project,
    run_verify,
)

DEFAULT_BOM_HEADER = ("No.", "Designator", "Quantity", "Footprint", "Supplier Part")
DEFAULT_BOM_ROWS = (("1", "R1", "1", "R0603", "C25804"),)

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
    """构造符合 l1.judge 要求的原始采集数据。"""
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
    mutate_on_open: bool = False,
) -> Path:
    """在 tmp_path 安装假 lceda-pro 脚本并替换 PATH。"""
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
    if mutate_on_open:
        (tmp_path / "mutate_on_open").write_text("1", encoding="utf-8")
    monkeypatch.setenv("PATH", str(tmp_path))
    return tmp_path / "calls.log"


def make_eprj2(tmp_path: Path, name: str = "demo.eprj2", data: bytes = b"eprj2") -> Path:
    proj_dir = tmp_path / "proj"
    proj_dir.mkdir(exist_ok=True)
    proj = proj_dir / name
    proj.write_bytes(data)
    return proj


def make_eprj3_dir(tmp_path: Path, name: str = "demo.eprj3") -> tuple[Path, Path]:
    proj_dir = tmp_path / "proj_eprj3"
    proj_dir.mkdir(exist_ok=True)
    proj = proj_dir / name
    proj.write_bytes(b"eprj3")
    return proj_dir, proj


def assert_call_sequence(calls_log: Path) -> list[str]:
    lines = calls_log.read_text(encoding="utf-8").splitlines()
    subcmds = [line.split()[0] for line in lines]
    assert subcmds == ["doctor", "open", "invoke", "session", "stop"]
    assert lines[3].startswith("session close ")
    assert "--destroy" in lines[3]
    return lines


@pytest.mark.parametrize("project_kind", ["eprj2", "eprj3_dir"])
def test_verify_l1_pass_is_conditional_with_unimplemented_layers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, project_kind: str
):
    calls_log = install_stub_lceda(tmp_path, monkeypatch, raw=make_raw())
    target = make_eprj2(tmp_path) if project_kind == "eprj2" else make_eprj3_dir(tmp_path)[0]

    decision, pack_path = run_verify(target, tmp_path / "out")
    pack = json.loads(pack_path.read_text(encoding="utf-8"))

    expected_not_run = [f"[NOT_RUN] {code} {name}" for code, name in UNIMPLEMENTED_LAYERS]
    assert [code for code, _ in UNIMPLEMENTED_LAYERS] == ["L2", "L3", "L4", "L5", "L6", "L8"]
    assert len(expected_not_run) == 6
    assert decision.verdict is Verdict.CONDITIONAL
    assert decision.reasons == expected_not_run
    assert sum(1 for r in decision.reasons if r.startswith("[NOT_RUN]")) == 6
    assert all("L7" not in reason for reason in decision.reasons)
    assert "[NOT_RUN] L2 ngspice 仿真" in decision.reasons

    assert pack["verdict"] == "CONDITIONAL"
    assert pack["blocking_reasons"] == expected_not_run
    assert pack["layers"]["L1"]["status"] == "PASS"
    assert pack["layers"]["L1"]["conditionals"] == []
    assert pack["layers"]["L1"]["cleanup"] == {"session_close": "ok", "stop": "ok"}
    for code, _ in UNIMPLEMENTED_LAYERS:
        assert pack["layers"][code]["status"] == "NOT_RUN"
        assert pack["layers"][code]["required"] is True
    assert pack["layers"]["L7"] == {
        "status": "NOT_RUN",
        "required": False,
        "name": "多模型台账",
    }
    assert pack["project"]["unchanged"] is True

    assert_call_sequence(calls_log)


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
    expected_not_run = [f"[NOT_RUN] {code} {name}" for code, name in UNIMPLEMENTED_LAYERS]

    assert decision.verdict is Verdict.CONDITIONAL
    assert decision.reasons == [expected_warn, *expected_not_run]
    assert sum(1 for r in decision.reasons if r.startswith("[NOT_RUN]")) == 6
    assert all("L7" not in reason for reason in decision.reasons)

    assert pack["verdict"] == "CONDITIONAL"
    assert pack["blocking_reasons"] == decision.reasons
    assert pack["layers"]["L1"]["status"] == "WARN"
    assert pack["layers"]["L1"]["reasons"] == []
    assert pack["layers"]["L1"]["conditionals"] == [expected_warn]
    assert pack["layers"]["L1"]["summary"]["schematic_violations"] == 0
    assert pack["layers"]["L1"]["summary"]["schematic_warnings"] == 1
    assert pack["layers"]["L7"]["required"] is False
    assert pack["project"]["unchanged"] is True

    assert_call_sequence(calls_log)


@pytest.mark.parametrize(
    ("raw", "invoke_envelope", "expected_l1_status", "expected_substr"),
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
            id="pcb_failed",
        ),
        pytest.param(
            None,
            {"ok": False, "error": {"code": "X", "message": "boom"}},
            "ERROR",
            "boom",
            id="invoke_ok_false",
        ),
        pytest.param(
            make_raw(errors=["采集脚本内部异常"]),
            None,
            "ERROR",
            "采集脚本内部异常",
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
):
    calls_log = install_stub_lceda(
        tmp_path, monkeypatch, raw=raw, invoke_envelope=invoke_envelope
    )
    proj = make_eprj2(tmp_path)

    decision, pack_path = run_verify(proj, tmp_path / "out")
    pack = json.loads(pack_path.read_text(encoding="utf-8"))

    assert decision.verdict is Verdict.BLOCKED
    assert pack["verdict"] == "BLOCKED"
    assert pack["layers"]["L1"]["status"] == expected_l1_status
    assert pack["layers"]["L1"]["conditionals"] == []
    assert any("[L1]" in reason for reason in decision.reasons)
    assert any(expected_substr in reason for reason in decision.reasons)
    assert all("[NOT_RUN]" not in reason for reason in decision.reasons)
    assert pack["blocking_reasons"] == decision.reasons
    assert pack["project"]["unchanged"] is True

    assert_call_sequence(calls_log)


def test_verify_without_lceda_in_path_is_env_not_ready(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("PATH", str(tmp_path))
    proj = make_eprj2(tmp_path)

    decision, pack_path = run_verify(proj, tmp_path / "out")
    pack = json.loads(pack_path.read_text(encoding="utf-8"))

    assert decision.verdict is Verdict.ENV_NOT_READY
    assert pack["verdict"] == "ENV_NOT_READY"
    assert pack["layers"]["L1"]["status"] == "NOT_RUN"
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
    assert (tmp_path / "opened_path.txt").read_text(encoding="utf-8") != str(proj.resolve())
    assert int((tmp_path / "mutated_size.txt").read_text(encoding="utf-8")) > len(orig_bytes)
    assert proj.read_bytes() == orig_bytes
    assert project_hash(proj) == orig_hash
    assert pack["project"]["sha256_before"] == orig_hash
    assert pack["project"]["sha256_after"] == orig_hash
    assert pack["project"]["unchanged"] is True

    assert_call_sequence(calls_log)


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
    assert "CONDITIONAL" in out
    assert "证据包：" in out
    assert len(list(out_dir.glob("*/trust_evidence_pack.json"))) == 1
