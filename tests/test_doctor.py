import os
import stat

import pytest

from boardproof import doctor
from boardproof.cli import main
from boardproof.verdict_arbiter import Verdict


def install(tmp_path, name: str, script: str) -> None:
    path = tmp_path / name
    path.write_text(f"#!/bin/sh\n{script}\n")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


@pytest.fixture
def empty_path(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    return tmp_path


posix_only = pytest.mark.skipif(os.name != "posix", reason="用 shell 脚本充当外部工具")


def test_missing_tools_are_env_not_ready(empty_path):
    decision = doctor.run_doctor()
    assert decision.verdict is Verdict.ENV_NOT_READY
    assert len(decision.reasons) == 2


@posix_only
def test_all_tools_ready(empty_path):
    install(empty_path, "lceda-pro", 'echo \'{"ok": true}\'')
    install(empty_path, "ngspice", "echo ngspice-42")
    assert doctor.run_doctor() is None


@posix_only
def test_lceda_without_ok_true_is_not_ready(empty_path):
    install(empty_path, "lceda-pro", 'echo \'{"ok": false}\'')
    install(empty_path, "ngspice", "echo ngspice-42")
    decision = doctor.run_doctor()
    assert decision.verdict is Verdict.ENV_NOT_READY
    assert "ok: true" in decision.reasons[0]


@posix_only
def test_nonzero_exit_is_not_ready(empty_path):
    install(empty_path, "lceda-pro", 'echo \'{"ok": true}\'')
    install(empty_path, "ngspice", "exit 3")
    decision = doctor.run_doctor()
    assert decision.reasons == ["ngspice 退出码 3"]


def test_cli_doctor_reports_env_not_ready(empty_path, capsys):
    with pytest.raises(SystemExit) as exc:
        main(["doctor"])
    assert exc.value.code != 0
    assert "ENV_NOT_READY" in capsys.readouterr().out


@posix_only
def test_cli_doctor_ready(empty_path, capsys):
    install(empty_path, "lceda-pro", "echo ok: true")
    install(empty_path, "ngspice", "echo ngspice-42")
    main(["doctor"])
    assert "环境就绪" in capsys.readouterr().out


def test_cli_verify_is_placeholder():
    with pytest.raises(SystemExit) as exc:
        main(["verify"])
    assert "尚未实现" in str(exc.value)
