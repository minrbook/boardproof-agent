"""--profile 参数测试：内置 strict、自定义 YAML、非法 profile 与 L4 严格门限。"""

from pathlib import Path

import pytest
import yaml
from test_l4 import _make_two_pad_pcb, _write_spec as _write_l4_spec
from test_verify_with_stub_lceda import install_stub_lceda, make_eprj2, make_raw

from boardproof import l3, l4
from boardproof.cli import main
from boardproof.verify import run_verify


def _pack(pack_path: Path) -> dict:
    import json

    return json.loads(pack_path.read_text(encoding="utf-8"))


def test_default_profile_is_desktop_and_l7_stays_optional(tmp_path, monkeypatch):
    install_stub_lceda(tmp_path, monkeypatch, raw=make_raw())

    decision, pack_path = run_verify(make_eprj2(tmp_path), tmp_path / "out")
    pack = _pack(pack_path)

    assert pack["profile"]["name"] == "desktop"
    assert pack["profile"]["strict"] is False
    assert pack["layers"]["L7"] == {
        "status": "NOT_RUN",
        "required": False,
        "name": "多模型台账",
    }
    assert all("L7" not in item for item in decision.not_run)
    assert (pack_path.parent / "artifacts" / "profile_desktop.yaml").is_file()


def test_strict_profile_requires_l7_when_no_models(tmp_path, monkeypatch):
    install_stub_lceda(tmp_path, monkeypatch, raw=make_raw())

    decision, pack_path = run_verify(
        make_eprj2(tmp_path), tmp_path / "out", profile="strict"
    )
    pack = _pack(pack_path)

    assert pack["profile"]["name"] == "strict"
    assert pack["profile"]["strict"] is True
    assert pack["layers"]["L7"]["required"] is True
    assert pack["layers"]["L7"]["status"] == "NOT_RUN"
    assert any(item.startswith("L7 ") for item in decision.not_run)
    assert (pack_path.parent / "artifacts" / "profile_strict.yaml").is_file()


def test_strict_profile_with_models_marks_l7_required(tmp_path, monkeypatch):
    install_stub_lceda(tmp_path, monkeypatch, raw=make_raw())

    _, pack_path = run_verify(
        make_eprj2(tmp_path), tmp_path / "out", profile="strict", models=["none:m"]
    )
    layer = _pack(pack_path)["layers"]["L7"]

    assert layer["required"] is True
    assert layer["status"] == "ERROR"


@pytest.mark.parametrize("bad", ["nope", "", "profiles/missing.yaml"])
def test_invalid_profile_fails_closed(tmp_path, monkeypatch, bad):
    install_stub_lceda(tmp_path, monkeypatch, raw=make_raw())

    decision, pack_path = run_verify(
        make_eprj2(tmp_path), tmp_path / "out", profile=bad
    )
    pack = _pack(pack_path)

    assert decision.verdict.value == "BLOCKED"
    assert any("profile" in reason for reason in decision.reasons)
    assert pack["profile"]["error"]
    assert not list((pack_path.parent / "artifacts").glob("profile_*.yaml"))


def test_custom_profile_file_is_recorded_and_used(tmp_path, monkeypatch):
    install_stub_lceda(tmp_path, monkeypatch, raw=make_raw())
    custom = tmp_path / "team_profile.yaml"
    custom.write_bytes(Path(l3.profile_path("desktop")).read_bytes())

    _, pack_path = run_verify(
        make_eprj2(tmp_path), tmp_path / "out", profile=str(custom)
    )
    pack = _pack(pack_path)

    assert pack["profile"]["name"] == str(custom.resolve())
    assert pack["profile"]["source"] == "file"
    assert pack["profile"]["strict"] is False
    assert (pack_path.parent / "artifacts" / "profile_team_profile.yaml").is_file()


def test_l4_strict_thresholds_override_base(tmp_path):
    geom = _make_two_pad_pcb()  # 实测边到边 4.00 mm
    spec = _write_l4_spec(
        tmp_path,
        {
            "l4": {
                "groups": {"HV": ["HV_NET"], "LV": ["LV_NET"]},
                "pairs": [
                    {
                        "group_a": "HV",
                        "group_b": "LV",
                        "min_clearance_mm": 3.0,
                        "min_creepage_mm": 3.0,
                        "source": "测试用示例值，非任何标准数值",
                        "strict": {
                            "min_clearance_mm": 5.0,
                            "min_creepage_mm": 5.0,
                            "source": "测试用示例值，非任何标准数值",
                        },
                    }
                ],
            }
        },
    )

    base = l4.run(geom, spec, [])
    strict = l4.run(geom, spec, [], strict=True)

    assert base.status == "PASS"
    assert strict.status == "FAIL"
    assert strict.details["pairs"][0]["min_clearance_mm"] == 5.0
    assert strict.details["pairs"][0]["source"] == "测试用示例值，非任何标准数值"


def test_l4_strict_without_strict_block_falls_back_to_base(tmp_path):
    geom = _make_two_pad_pcb()
    spec = _write_l4_spec(
        tmp_path,
        {
            "l4": {
                "groups": {"HV": ["HV_NET"], "LV": ["LV_NET"]},
                "pairs": [
                    {
                        "group_a": "HV",
                        "group_b": "LV",
                        "min_clearance_mm": 3.0,
                        "min_creepage_mm": 3.0,
                        "source": "测试用示例值，非任何标准数值",
                    }
                ],
            }
        },
    )

    strict = l4.run(geom, spec, [], strict=True)

    assert strict.status == "PASS"
    assert "沿用基础门限" in strict.details["pairs"][0]["note"]


def test_resolve_profile_errors_are_explicit():
    assert l3.resolve_profile("desktop").is_builtin
    assert l3.resolve_profile("strict").name == "strict"
    assert "未知的内置 profile" in l3.resolve_profile("nope").error
    assert "不能为空" in l3.resolve_profile("").error
    assert "不存在" in l3.resolve_profile("/tmp/definitely-missing-profile.yaml").error


def test_profile_yaml_roundtrip_sanity():
    doc = yaml.safe_load(Path(l3.profile_path("strict")).read_text(encoding="utf-8"))
    assert doc["boundary"] == "derated"


def test_skip_llm_default_profile_is_optional(tmp_path, monkeypatch):
    install_stub_lceda(tmp_path, monkeypatch, raw=make_raw())

    decision, pack_path = run_verify(
        make_eprj2(tmp_path), tmp_path / "out", skip_llm=True
    )
    layer = _pack(pack_path)["layers"]["L7"]

    assert layer["status"] == "NOT_RUN"
    assert layer["required"] is False
    assert layer["skipped"] is True
    assert all("L7" not in item for item in decision.not_run)


def test_skip_llm_strict_profile_lists_l7_as_not_run(tmp_path, monkeypatch):
    install_stub_lceda(tmp_path, monkeypatch, raw=make_raw())

    decision, pack_path = run_verify(
        make_eprj2(tmp_path), tmp_path / "out", profile="strict", skip_llm=True
    )
    layer = _pack(pack_path)["layers"]["L7"]

    assert layer["required"] is True
    assert layer["skipped"] is True
    assert any(item.startswith("L7 ") for item in decision.not_run)


def test_models_and_skip_llm_are_mutually_exclusive(tmp_path):
    with pytest.raises(SystemExit) as exc:
        main(["verify", str(tmp_path / "x.eprj2"), "--models", "a:b", "--skip-llm"])
    assert exc.value.code == 2
