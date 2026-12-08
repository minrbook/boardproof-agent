"""命令行入口与文档入口一致性测试。"""

import json
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from boardproof import cli
from boardproof.verdict_arbiter import Verdict

_CODE_BLOCK_CMD_RE = re.compile(
    r"^\s*(?:\$\s*)?"
    r"(?P<cmd>(?:boardproof\s+(?:--?[a-zA-Z0-9-]+|[a-z][a-z0-9-]*)"
    r"|python3?\s+-m\s+boardproof(?:\.cli)?)(?:\s.*)?)$"
)
_LINE_START_CMD_RE = re.compile(
    r"^\s*(?:\$\s*)?"
    r"(?P<cmd>(?:boardproof\s+(?:doctor|verify-pack|verify|--help|-h)"
    r"|python3?\s+-m\s+boardproof(?:\.cli)?)(?:\s.*)?)$"
)


_INLINE_CMD_RE = re.compile(
    r"`((?:boardproof|python3?\s+-m\s+boardproof(?:\.cli)?)\s[^`]+)`"
)


def _extract_cli_invocations(markdown_text: str) -> list[str]:
    """从 Markdown 的代码块、行首或行内反引号提取命令行入口调用。"""
    invocations: list[str] = []
    in_code_block = False
    for raw_line in markdown_text.splitlines():
        stripped = raw_line.strip()
        if stripped.startswith("```"):
            in_code_block = not in_code_block
            continue
        if in_code_block and stripped.startswith("#"):
            continue
        pattern = _CODE_BLOCK_CMD_RE if in_code_block else _LINE_START_CMD_RE
        match = pattern.match(raw_line)
        if match:
            invocations.append(match.group("cmd").strip())
        # 正文列表/句子里的 `boardproof verify ...` 也是文档入口
        if not in_code_block:
            for cmd in _INLINE_CMD_RE.findall(raw_line):
                invocations.append(cmd.strip())
    return invocations


def test_cli_help(capsys: pytest.CaptureFixture[str]) -> None:
    """--help 应返回退出码 0，并输出用法与全部子命令。"""
    with pytest.raises(SystemExit) as exc_info:
        cli.main(["--help"])
    assert exc_info.value.code == 0
    captured = capsys.readouterr()
    assert "usage: boardproof" in captured.out
    assert "doctor" in captured.out
    assert "verify" in captured.out
    assert "verify-pack" in captured.out


def test_cli_empty_args_exits_nonzero(capsys: pytest.CaptureFixture[str]) -> None:
    """无子命令调用必须返回非 0，并输出用法或错误提示。"""
    with pytest.raises(SystemExit) as exc_info:
        cli.main([])
    assert exc_info.value.code != 0
    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert output.strip(), "空参数调用不应静默无输出"
    assert "usage: boardproof" in output


def test_cli_unknown_subcommand_exits_nonzero(capsys: pytest.CaptureFixture[str]) -> None:
    """未知子命令必须返回非 0，并输出错误说明。"""
    with pytest.raises(SystemExit) as exc_info:
        cli.main(["not-a-command"])
    assert exc_info.value.code != 0
    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert output.strip(), "未知子命令不应静默无输出"
    assert "not-a-command" in output


def test_module_cli_empty_args_subprocess() -> None:
    """python -m boardproof.cli 空参数运行不得静默返回 0。"""
    proc = subprocess.run(
        [sys.executable, "-m", "boardproof.cli"],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert proc.returncode != 0
    output = proc.stdout + proc.stderr
    assert output.strip(), "python -m boardproof.cli 无参数运行不应静默无输出"
    assert "usage: boardproof" in output


def test_module_cli_help_subprocess() -> None:
    """python -m boardproof.cli --help 应返回 0 并展示 boardproof 用法。"""
    proc = subprocess.run(
        [sys.executable, "-m", "boardproof.cli", "--help"],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert proc.returncode == 0
    assert "usage: boardproof" in proc.stdout
    assert "doctor" in proc.stdout
    assert "verify" in proc.stdout
    assert "verify-pack" in proc.stdout


def test_readme_entrypoints_consistent() -> None:
    """仓库根 README 与各案例 README 应统一使用 boardproof 控制台脚本入口。"""
    repo_root = Path(__file__).resolve().parents[1]
    readme_rel_paths = (
        Path("README.md"),
        Path("cases/case1_pwr_led/README.md"),
        Path("cases/case2_pwr_led_defect/README.md"),
    )
    allowed_subcommands = {"doctor", "verify", "review", "verify-pack", "--help", "-h"}
    root_subcommands: set[str] = set()

    for rel_path in readme_rel_paths:
        readme_path = repo_root / rel_path
        assert readme_path.is_file(), f"缺少文档文件：{rel_path}"
        content = readme_path.read_text(encoding="utf-8")
        invocations = _extract_cli_invocations(content)
        assert invocations, f"{rel_path} 中未提取到 boardproof 运行入口命令"

        for cmd in invocations:
            assert not re.match(
                r"^python3?\s+-m\s+boardproof(?:\.cli)?(?:\s|$)", cmd
            ), f"{rel_path} 不得推荐使用 python -m boardproof 入口：{cmd}"
            assert cmd.startswith("boardproof "), f"{rel_path} 入口命令必须以 boardproof 开头：{cmd}"
            subcommand = cmd.split()[1]
            assert subcommand in allowed_subcommands, f"{rel_path} 存在未定义子命令：{cmd}"
            if rel_path == Path("README.md"):
                root_subcommands.add(subcommand)

    for required_cmd in ("doctor", "verify", "verify-pack"):
        assert required_cmd in root_subcommands, f"根 README.md 缺少子命令入口：boardproof {required_cmd}"


def test_verify_prints_l7_optional_not_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """verify 在 L7 为非必需且 NOT_RUN 时，应在列表之后、证据包行之前打印提示。"""
    pack_path = tmp_path / "trust_evidence_pack.json"
    pack_path.write_text(
        json.dumps(
            {"layers": {"L7": {"status": "NOT_RUN", "required": False}}},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    fake_decision = SimpleNamespace(
        verdict=Verdict.VERIFIED,
        reasons=[],
        human_eco=[],
        conditionals=["示例灰区项"],
        not_run=[],
    )
    monkeypatch.setattr(cli, "run_verify", lambda project, out, spec_path=None, **_kw: (fake_decision, pack_path))

    cli.main(["verify", "demo.eprj2", "--out", str(tmp_path)])
    out = capsys.readouterr().out
    lines = out.splitlines()

    assert "未执行（必需）：" not in out
    assert "L7：非必需，未运行" in lines
    assert lines.index("- 示例灰区项") < lines.index("L7：非必需，未运行") < lines.index(f"证据包：{pack_path}")


@pytest.mark.parametrize(
    "pack_content",
    [
        json.dumps({"layers": {"L7": {"status": "NOT_RUN", "required": True}}}, ensure_ascii=False),
        json.dumps({"layers": {"L7": {"status": "PASS", "required": False}}}, ensure_ascii=False),
        "{非法 JSON",
        None,
    ],
)
def test_verify_skips_l7_line_when_required_ran_or_unreadable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    pack_content: str | None,
) -> None:
    """L7 必需、已运行或证据包异常时，不打印 L7 非必需提示且不报错。"""
    pack_path = tmp_path / "trust_evidence_pack.json"
    if pack_content is not None:
        pack_path.write_text(pack_content, encoding="utf-8")
    fake_decision = SimpleNamespace(
        verdict=Verdict.VERIFIED,
        reasons=[],
        human_eco=[],
        conditionals=[],
        not_run=[],
    )
    monkeypatch.setattr(cli, "run_verify", lambda project, out, spec_path=None, **_kw: (fake_decision, pack_path))

    cli.main(["verify", "demo.eprj2", "--out", str(tmp_path)])
    out = capsys.readouterr().out
    assert "L7：非必需，未运行" not in out
    assert f"证据包：{pack_path}" in out


def test_doctor_and_verify_pack_do_not_print_l7_line(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """doctor 与 verify-pack 不应打印 L7 非必需提示。"""
    monkeypatch.setattr(cli, "run_doctor", lambda need_session=True: None)
    cli.main(["doctor"])
    assert "L7：非必需，未运行" not in capsys.readouterr().out

    monkeypatch.setattr(cli, "verify_pack", lambda pack_dir: [])
    cli.main(["verify-pack", str(tmp_path)])
    assert "L7：非必需，未运行" not in capsys.readouterr().out
