"""L8 追溯证书、证据包原子落盘与防篡改清单校验单元测试。"""

import html
import json
from pathlib import Path
from typing import Any

import pytest

from boardproof import cli as cli_mod
from boardproof import l8
from boardproof.cli import main
from boardproof.verify import EVIDENCE_NOTE


def _make_sample_pack(
    *,
    verdict: str = "CONDITIONAL",
    blocking_reasons: list[str] | None = None,
    kill_rate: float = 1.0,
    min_kill_rate: float = 1.0,
    l2_second_point_pass: bool = True,
) -> dict[str, Any]:
    """构造用于 L8 单元测试的最小完备证据包字典（不含绝对路径常量）。"""
    return {
        "schema_version": 9,
        "generated_at": "2026-12-06T19:46:08+08:00",
        "project": {
            "path": "cases/demo/demo.eprj3",
            "kind": "eprj3",
            "sha256_before": "a" * 64,
            "sha256_after": "a" * 64,
            "unchanged": True,
        },
        "tools": {
            "lceda_pro_version": "4.1.124",
        },
        "layers": {
            "L1": {
                "status": "PASS",
                "reasons": [],
                "conditionals": [],
                "summary": {"bom_rows": 5, "schematic_violations": 0, "pcb_failed": 0},
                "cleanup": {"server_preexisting": False, "session_close": "ok", "stop": "ok"},
            },
            "L2": {
                "status": "PASS" if l2_second_point_pass else "FAIL",
                "required": True,
                "name": "ngspice 仿真",
                "reasons": [],
                "netlist": "* demo netlist\nR1 n1 0 1k\n.end\n",
                "points": [
                    {
                        "vin_v": 4.75,
                        "assertions": [
                            {
                                "id": "V_3V3",
                                "net": "3V3",
                                "nominal_v": 3.3,
                                "tolerance_pct": 5.0,
                                "pass": True,
                            },
                            {
                                "id": "I_D1",
                                "element": "D1",
                                "quantity": "current",
                                "nominal_a": 0.0013,
                                "tolerance_pct": 20.0,
                                "pass": True,
                            },
                        ],
                    },
                    {
                        "vin_v": 5.25,
                        "assertions": [
                            {
                                "id": "V_3V3",
                                "net": "3V3",
                                "nominal_v": 3.3,
                                "tolerance_pct": 5.0,
                                "pass": True,
                            },
                            {
                                "id": "I_D1",
                                "element": "D1",
                                "quantity": "current",
                                "nominal_a": 0.0013,
                                "tolerance_pct": 20.0,
                                "pass": l2_second_point_pass,
                            },
                        ],
                    },
                ],
            },
            "L3": {
                "status": "WARN",
                "required": True,
                "name": "降额",
                "reasons": [],
                "conditionals": ["[L3] D1 结温未检：器件手册未给出 Tjmax/热阻"],
                "rows": [
                    {
                        "designator": "C1",
                        "category": "capacitor",
                        "item": "voltage",
                        "stress": 5.25,
                        "unit": "V",
                        "rated": 25.0,
                        "derated_limit": 15.0,
                        "status": "PASS",
                        "profile_source": {
                            "document": "NASA/TP-2003-212242",
                            "table": "Section C1 Table 4",
                            "pdf_page": 44,
                        },
                    },
                    {
                        "designator": "C1",
                        "category": "capacitor",
                        "item": "ambient",
                        "stress": 40.0,
                        "unit": "°C",
                        "rated": 85.0,
                        "derated_limit": 85.0,
                        "status": "PASS",
                    },
                ],
                "unchecked": [
                    {
                        "designator": "D1",
                        "item": "junction_temperature",
                        "reason": "[L3] D1 结温未检：器件手册未给出 Tjmax/热阻",
                    }
                ],
            },
            "L4": {
                "status": "PASS",
                "required": True,
                "name": "爬电/电气间隙",
                "reasons": [],
                "pairs": [],
                "note": "仅一个电压组，无需隔离对",
            },
            "L5": {
                "status": "PASS",
                "required": True,
                "name": "I²R 估算",
                "reasons": [],
                "conditionals": [],
                "thresholds": {
                    "max_drop_pct": 1.0,
                    "max_current_density_a_per_mm2": 20.0,
                },
                "rows": [
                    {
                        "net": "5V",
                        "layer": 1,
                        "current_a": 0.01156,
                        "basis": "LED 支路 1.56mA + U1 静态电流 10mA = 11.56mA",
                        "status": "PASS",
                    },
                    {
                        "net": "GND",
                        "layer": 1,
                        "current_a": 0.01156,
                        "basis": "回流电流同 5V",
                        "status": "PASS",
                    },
                ],
            },
            "L6": {
                "status": "PASS" if kill_rate >= min_kill_rate else "FAIL",
                "required": True,
                "name": "变异自证",
                "reasons": [],
                "conditionals": [],
                "min_kill_rate": min_kill_rate,
                "kill_rate": kill_rate,
                "counts": {
                    "total": 5,
                    "valid": 4,
                    "killed": 4 if kill_rate >= 1.0 else 3,
                    "not_applicable": 1,
                    "invalid": 0,
                },
                "mutants": [
                    {"id": "M1_NET_OPEN", "summary": "断开 D1 阳极", "status": "KILLED"},
                    {"id": "M2_CAP_UNDERRATED", "summary": "C1 额定电压改为 4V", "status": "KILLED"},
                    {"id": "M3_R1_SHORT", "summary": "R1 阻值改为 1Ω", "status": "KILLED"},
                    {
                        "id": "M4_BOM_NO_LCSC",
                        "summary": "BOM 删除立创编号",
                        "status": "KILLED" if kill_rate >= 1.0 else "SURVIVED",
                    },
                    {"id": "M5_L4_PAIR", "summary": "隔离对间距缩小", "status": "NOT_APPLICABLE"},
                ],
            },
            "L7": {
                "status": "NOT_RUN",
                "required": False,
                "name": "多模型台账",
            },
        },
        "verdict": verdict,
        "blocking_reasons": list(blocking_reasons or []),
        "human_eco": [],
        "conditionals": ["[L3] D1 结温未检：器件手册未给出 Tjmax/热阻"],
        "not_run": [],
        "note": EVIDENCE_NOTE,
    }


def _sample_artifacts() -> dict[str, bytes]:
    return {
        "acceptance_spec.yaml": b"l2:\n  assertions: []\n",
        "profile_desktop.yaml": b"name: desktop\n",
        "netlist.enet": '{"version":"2.0.0","components":{}}'.encode("utf-8"),
        "l2_netlist.cir": b"* demo netlist\nR1 n1 0 1k\n.end\n",
    }


def _run_cli(argv: list[str]) -> int:
    """调用 cli.main 并捕获 SystemExit，返回对应退出码。"""
    try:
        main(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 1
    return 0


def test_write_bundle_creates_all_files_and_verify_pack_ok(tmp_path: Path):
    out_dir = tmp_path / "evidence_out"
    pack = _make_sample_pack()
    artifacts = _sample_artifacts()

    pack_path = l8.write_bundle(out_dir, "demo_20261206-194608", pack, artifacts)
    bundle_dir = pack_path.parent

    assert pack_path == (out_dir / "demo_20261206-194608" / "trust_evidence_pack.json").resolve()
    expected_present = {
        "trust_evidence_pack.json",
        "TRUST_CERTIFICATE.md",
        "TRUST_CERTIFICATE.html",
        "artifact_manifest.json",
        "artifacts/acceptance_spec.yaml",
        "artifacts/profile_desktop.yaml",
        "artifacts/netlist.enet",
        "artifacts/l2_netlist.cir",
    }
    actual_rel = {
        p.relative_to(bundle_dir).as_posix()
        for p in bundle_dir.rglob("*")
        if p.is_file()
    }
    assert actual_rel == expected_present

    manifest = json.loads((bundle_dir / "artifact_manifest.json").read_text(encoding="utf-8"))
    assert manifest["manifest_version"] == 1
    assert manifest["algorithm"] == "sha256"
    manifest_paths = [item["path"] for item in manifest["files"]]
    assert manifest_paths == sorted(expected_present - {"artifact_manifest.json"})
    assert "artifact_manifest.json" not in manifest_paths

    written_pack = json.loads(pack_path.read_text(encoding="utf-8"))
    assert written_pack["schema_version"] == 9
    assert written_pack["tool"]["name"] == "boardproof"
    assert "version" in written_pack["tool"]
    assert written_pack["disclaimers"] == list(l8.DISCLAIMERS)
    assert written_pack["layers"]["L8"] == {
        "status": "PASS",
        "required": True,
        "name": "追溯证书",
        "files": manifest_paths,
        "note": l8.L8_NOTE,
    }
    assert l8.verify_pack(bundle_dir) == []


def test_verify_pack_detects_tamper_missing_unlisted_and_manifest_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    pack = _make_sample_pack()
    artifacts = _sample_artifacts()

    # 1. 完好证据包 -> verify_pack 为空，CLI 输出 OK 且退出码 0
    ok_pack = l8.write_bundle(tmp_path / "case_ok", "b1", pack, artifacts)
    ok_dir = ok_pack.parent
    assert l8.verify_pack(ok_dir) == []
    assert _run_cli(["verify-pack", str(ok_dir)]) == 0
    assert capsys.readouterr().out.strip() == "OK"

    # 2. 修改 artifacts/ 下文件 1 个字节 -> HASH_MISMATCH，CLI 退出码 1
    tamper_dir = l8.write_bundle(tmp_path / "case_tamper", "b2", pack, artifacts).parent
    spec_file = tamper_dir / "artifacts" / "acceptance_spec.yaml"
    raw_bytes = bytearray(spec_file.read_bytes())
    raw_bytes[0] ^= 0x01
    spec_file.write_bytes(bytes(raw_bytes))
    assert l8.verify_pack(tamper_dir) == ["HASH_MISMATCH artifacts/acceptance_spec.yaml"]
    with pytest.raises(SystemExit) as exc:
        main(["verify-pack", str(tamper_dir)])
    assert exc.value.code == 1
    assert capsys.readouterr().out.strip() == "HASH_MISMATCH artifacts/acceptance_spec.yaml"

    # 3. 删除清单内文件 -> MISSING，CLI 退出码 1
    missing_dir = l8.write_bundle(tmp_path / "case_missing", "b3", pack, artifacts).parent
    (missing_dir / "artifacts" / "netlist.enet").unlink()
    assert l8.verify_pack(missing_dir) == ["MISSING artifacts/netlist.enet"]
    with pytest.raises(SystemExit) as exc:
        main(["verify-pack", str(missing_dir)])
    assert exc.value.code == 1
    assert capsys.readouterr().out.strip() == "MISSING artifacts/netlist.enet"

    # 4. 额外放入未登记文件 -> UNLISTED，CLI 退出码 1
    unlisted_dir = l8.write_bundle(tmp_path / "case_unlisted", "b4", pack, artifacts).parent
    (unlisted_dir / "artifacts" / "extra.txt").write_text("tamper", encoding="utf-8")
    assert l8.verify_pack(unlisted_dir) == ["UNLISTED artifacts/extra.txt"]
    with pytest.raises(SystemExit) as exc:
        main(["verify-pack", str(unlisted_dir)])
    assert exc.value.code == 1
    assert capsys.readouterr().out.strip() == "UNLISTED artifacts/extra.txt"

    # 5. 删除 artifact_manifest.json -> MANIFEST_ERROR，CLI 退出码 1
    no_manifest_dir = l8.write_bundle(tmp_path / "case_noman", "b5", pack, artifacts).parent
    (no_manifest_dir / "artifact_manifest.json").unlink()
    issues = l8.verify_pack(no_manifest_dir)
    assert len(issues) == 1 and issues[0].startswith("MANIFEST_ERROR ")
    with pytest.raises(SystemExit) as exc:
        main(["verify-pack", str(no_manifest_dir)])
    assert exc.value.code == 1
    assert capsys.readouterr().out.strip().startswith("MANIFEST_ERROR ")

    # 6. 清单内容损坏 -> MANIFEST_ERROR，CLI 退出码 1
    bad_manifest_dir = l8.write_bundle(tmp_path / "case_badman", "b6", pack, artifacts).parent
    (bad_manifest_dir / "artifact_manifest.json").write_text("{broken json", encoding="utf-8")
    bad_issues = l8.verify_pack(bad_manifest_dir)
    assert len(bad_issues) == 1 and bad_issues[0].startswith("MANIFEST_ERROR ")
    with pytest.raises(SystemExit) as exc:
        main(["verify-pack", str(bad_manifest_dir)])
    assert exc.value.code == 1
    assert capsys.readouterr().out.strip().startswith("MANIFEST_ERROR ")


def test_verify_pack_requires_core_documents(tmp_path: Path):
    manifest = {
        "manifest_version": l8.MANIFEST_VERSION,
        "algorithm": l8.MANIFEST_ALGORITHM,
        "files": [],
    }
    (tmp_path / l8.MANIFEST_FILENAME).write_text(json.dumps(manifest), encoding="utf-8")
    issues = l8.verify_pack(tmp_path)
    assert len(issues) == 1
    assert issues[0].startswith("MANIFEST_ERROR ")
    assert l8.PACK_FILENAME in issues[0]


def test_bundle_fails_before_publish_if_written_files_fail_verification(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(l8, "verify_pack", lambda _: [f"MISSING {l8.PACK_FILENAME}"])

    with pytest.raises(l8.EvidenceBuildError, match=l8.PACK_FILENAME):
        l8.write_bundle(tmp_path, "unpublished", _make_sample_pack(), _sample_artifacts())

    assert list(tmp_path.iterdir()) == []


def test_certificates_md_and_html_consistency_and_self_contained(tmp_path: Path):
    special_reason = '[L1] 阻断 <R1 & "U1"> 异常'
    pack = _make_sample_pack(
        verdict="BLOCKED",
        blocking_reasons=[special_reason, "[L2] 断言 I_D1 失败"],
        kill_rate=0.75,
        min_kill_rate=1.0,
    )
    pack_path = l8.write_bundle(tmp_path / "out", "demo_cert", pack, _sample_artifacts())
    bundle_dir = pack_path.parent

    md_text = (bundle_dir / "TRUST_CERTIFICATE.md").read_text(encoding="utf-8")
    html_text = (bundle_dir / "TRUST_CERTIFICATE.html").read_text(encoding="utf-8")
    html_lower = html_text.lower()

    for doc in (md_text, html_text):
        assert "BoardProof 追溯证书" in doc
        assert "BLOCKED" in doc
        assert "0.75" in doc
        assert "1.0" in doc
        assert "共 2 项" in doc
        for disclaimer in l8.DISCLAIMERS:
            assert disclaimer in doc

    # HTML 页眉与页脚均放置免责声明
    for disclaimer in l8.DISCLAIMERS:
        assert html_text.count(disclaimer) >= 2

    # HTML 无脚本、无外链资源，特殊字符经过 html.escape 转义
    assert "<script" not in html_lower
    assert "<link" not in html_lower
    assert "src=" not in html_lower
    assert "http://" not in html_lower
    assert "https://" not in html_lower
    assert special_reason not in html_text
    assert html.escape(special_reason, quote=True) in html_text


def test_write_bundle_atomicity_and_cli_evidence_build_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    out_dir = tmp_path / "atomic_out"
    out_dir.mkdir()
    pack = _make_sample_pack()
    artifacts = _sample_artifacts()

    def _boom(_pack: dict[str, Any]) -> str:
        raise RuntimeError("HTML 渲染模拟崩溃")

    monkeypatch.setattr(l8, "render_html", _boom)

    with pytest.raises(l8.EvidenceBuildError, match="HTML 渲染模拟崩溃"):
        l8.write_bundle(out_dir, "demo_fail", pack, artifacts)

    # 输出目录下不得残留任何临时目录或正式目录
    assert list(out_dir.iterdir()) == []

    # CLI verify 捕获 EvidenceBuildError：输出 EVIDENCE_BUILD_ERROR 与原因，退出码 2，绝不输出 VERIFIED
    def _fail_verify(*_args: Any, **_kwargs: Any) -> Any:
        raise l8.EvidenceBuildError("目标目录不可写")

    monkeypatch.setattr(cli_mod, "run_verify", _fail_verify)
    with pytest.raises(SystemExit) as exc:
        main(["verify", str(tmp_path / "demo.eprj2"), "--out", str(out_dir)])

    assert exc.value.code == 2
    lines = capsys.readouterr().out.splitlines()
    assert lines == ["EVIDENCE_BUILD_ERROR", "- 目标目录不可写"]
    assert "VERIFIED" not in "\n".join(lines)


def test_build_traceability_full_and_missing_or_not_run_layers():
    pack = _make_sample_pack()
    pack["layers"]["L8"] = {"status": "PASS", "required": True, "name": "追溯证书"}

    rows = l8.build_traceability(pack)
    req_ids = [r["req_id"] for r in rows]

    expected_req_ids = [
        "L1.erc_drc_bom",
        "L2.V_3V3",
        "L2.I_D1",
        "L3.C1.voltage",
        "L3.C1.ambient",
        "L3.D1.junction_temperature",
        "L4.pairs",
        "L5.5V.L1",
        "L5.GND.L1",
        "L6.M1_NET_OPEN",
        "L6.M2_CAP_UNDERRATED",
        "L6.M3_R1_SHORT",
        "L6.M4_BOM_NO_LCSC",
        "L6.M5_L4_PAIR",
        "L6.kill_rate",
        "L7",
        "L8.manifest",
    ]
    assert req_ids == expected_req_ids
    assert len(rows) == 17

    required_keys = {
        "req_id",
        "layer",
        "verification_method",
        "requirement",
        "source",
        "status",
        "evidence_ref",
        "residual_risk",
    }
    for row in rows:
        assert set(row.keys()) == required_keys

    by_id = {r["req_id"]: r for r in rows}
    assert by_id["L1.erc_drc_bom"]["status"] == "PASS"
    assert by_id["L2.V_3V3"]["requirement"] == "3V3 电压 3.3V ±5%"
    assert by_id["L2.I_D1"]["requirement"] == "D1 电流 0.0013A ±20%"
    assert by_id["L2.I_D1"]["status"] == "PASS"
    assert by_id["L3.D1.junction_temperature"]["status"] == "UNCHECKED"
    assert by_id["L4.pairs"]["requirement"] == "spec 未定义隔离对"
    assert by_id["L5.5V.L1"]["source"] == "LED 支路 1.56mA + U1 静态电流 10mA = 11.56mA"
    assert by_id["L6.M5_L4_PAIR"]["status"] == "NOT_APPLICABLE"
    assert by_id["L6.kill_rate"]["requirement"] == "击杀率 ≥ 1.0"
    assert by_id["L7"]["status"] == "NOT_RUN"
    assert by_id["L7"]["residual_risk"] == "默认非必需"
    assert by_id["L8.manifest"]["status"] == "PASS"

    # L2 多工况有任一工况失败 -> 该断言为 FAIL
    pack_l2_fail = _make_sample_pack(l2_second_point_pass=False)
    by_id_fail = {r["req_id"]: r for r in l8.build_traceability(pack_l2_fail)}
    assert by_id_fail["L2.V_3V3"]["status"] == "PASS"
    assert by_id_fail["L2.I_D1"]["status"] == "FAIL"

    # L3 缺失、L5 为 NOT_RUN 时不抛异常，且各自输出 1 行层状态记录
    pack_partial = _make_sample_pack()
    pack_partial["layers"].pop("L3")
    pack_partial["layers"]["L5"] = {
        "status": "NOT_RUN",
        "required": True,
        "name": "I²R 估算",
    }
    partial_rows = l8.build_traceability(pack_partial)
    l3_rows = [r for r in partial_rows if r["layer"] == "L3"]
    l5_rows = [r for r in partial_rows if r["layer"] == "L5"]
    assert len(l3_rows) == 1
    assert l3_rows[0]["req_id"] == "L3"
    assert l3_rows[0]["status"] == "NOT_RUN"
    assert len(l5_rows) == 1
    assert l5_rows[0]["req_id"] == "L5"
    assert l5_rows[0]["status"] == "NOT_RUN"
