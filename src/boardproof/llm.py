"""模型接入：以「通道:模型名」指定，每次调用只发一条提示词、取回文本。

通道：``claude``（Claude Code CLI）、``codex``（Codex CLI）、``bl``（阿里云百炼 CLI）、
``openai``（任意 OpenAI 兼容接口，读 ``BOARDPROOF_OPENAI_BASE_URL`` 与
``BOARDPROOF_OPENAI_API_KEY``）。CLI 通道在空临时目录中运行并关闭或限制工具。
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import tomllib
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

TIMEOUT_S = 600
CHANNELS = ("claude", "codex", "bl", "openai")


class ModelError(Exception):
    """模型调用失败。"""


@dataclass(frozen=True)
class Reply:
    text: str
    reported_model: str | None  # 服务端自报的模型名；通道不提供时为 None
    endpoint: str | None  # 实际请求的主机名，用于识别中转


def _host(url: str) -> str:
    return urlsplit(url).hostname or url


def _run(command: list[str], cwd: str, stdin: str | None = None) -> str:
    try:
        done = subprocess.run(
            command,
            cwd=cwd,
            input=stdin if stdin is not None else "",
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
        )
    except FileNotFoundError:
        raise ModelError(f"未找到命令 {command[0]}") from None
    except subprocess.TimeoutExpired:
        raise ModelError(f"{command[0]} 超时（>{TIMEOUT_S}s）") from None
    if done.returncode != 0:
        tail = (done.stderr or done.stdout).strip()[-300:]
        raise ModelError(f"{command[0]} 退出码 {done.returncode}：{tail}")
    return done.stdout


def _ask_claude(model: str, prompt: str) -> Reply:
    with tempfile.TemporaryDirectory() as tmp:
        out = _run(
            [
                "claude", "-p", "--model", model, "--output-format", "json",
                "--tools", "", "--safe-mode", "--strict-mcp-config",
                "--no-session-persistence",
            ],
            tmp,
            prompt,
        )
    data = json.loads(out)
    if data.get("is_error"):
        raise ModelError(str(data.get("result"))[:300])
    usage = data.get("modelUsage")
    reported = ", ".join(sorted(usage)) if isinstance(usage, dict) and usage else None
    base = os.environ.get("ANTHROPIC_BASE_URL") or "https://api.anthropic.com"
    return Reply(str(data.get("result") or ""), reported, _host(base))


def _codex_endpoint() -> str | None:
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    try:
        config = tomllib.loads((home / "config.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    provider = config.get("model_providers", {}).get(config.get("model_provider"), {})
    base = provider.get("base_url")
    return _host(base) if base else None


def _ask_codex(model: str, prompt: str) -> Reply:
    with tempfile.TemporaryDirectory() as tmp:
        last = Path(tmp) / "last.txt"
        _run(
            [
                "codex", "exec", "--model", model, "--sandbox", "read-only",
                "--skip-git-repo-check", "--ephemeral",
                "--output-last-message", str(last), "-",
            ],
            tmp,
            prompt,
        )
        if not last.is_file():
            raise ModelError("codex 未产出回复")
        return Reply(last.read_text(encoding="utf-8"), None, _codex_endpoint())


def _chat_reply(data: object, endpoint: str) -> Reply:
    try:
        text = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise ModelError(f"回复结构无法识别：{str(data)[:300]}") from None
    return Reply(str(text), data.get("model"), endpoint)


def _ask_bl(model: str, prompt: str) -> Reply:
    with tempfile.TemporaryDirectory() as tmp:
        messages = Path(tmp) / "messages.json"
        messages.write_text(
            json.dumps([{"role": "user", "content": prompt}], ensure_ascii=False),
            encoding="utf-8",
        )
        out = _run(
            [
                "bl", "text", "chat", "--model", model, "--messages-file", str(messages),
                "--output", "json", "--max-tokens", "8192",
            ],
            tmp,
        )
    data = json.loads(out)
    if isinstance(data, dict) and "choices" in data:
        return _chat_reply(data, "dashscope (bl)")
    for key in ("content", "text"):
        if isinstance(data, dict) and isinstance(data.get(key), str):
            return Reply(data[key], data.get("model"), "dashscope (bl)")
    raise ModelError(f"回复结构无法识别：{out[:300]}")


def _ask_openai(model: str, prompt: str) -> Reply:
    base = os.environ.get("BOARDPROOF_OPENAI_BASE_URL")
    key = os.environ.get("BOARDPROOF_OPENAI_API_KEY")
    if not base or not key:
        raise ModelError("缺少 BOARDPROOF_OPENAI_BASE_URL 或 BOARDPROOF_OPENAI_API_KEY")
    body = {"model": model, "messages": [{"role": "user", "content": prompt}]}
    request = urllib.request.Request(
        base.rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            data = json.load(response)
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise ModelError(f"请求失败：{exc}") from None
    return _chat_reply(data, _host(base))


def ask(spec: str, prompt: str) -> Reply:
    """按「通道:模型名」调用模型。"""
    channel, _, model = spec.partition(":")
    if channel not in CHANNELS or not model:
        raise ModelError(f"模型写法应为 通道:模型名，通道取 {'/'.join(CHANNELS)}")
    caller = {
        "claude": _ask_claude,
        "codex": _ask_codex,
        "bl": _ask_bl,
        "openai": _ask_openai,
    }[channel]
    try:
        return caller(model, prompt)
    except json.JSONDecodeError as exc:
        raise ModelError(f"{channel} 输出不是 JSON：{exc}") from None
