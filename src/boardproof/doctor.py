"""环境检查：只探测真实可用性，不伪造结果。"""

from collections.abc import Iterable
import shutil
import subprocess

from boardproof.lceda import parse_json_envelope
from boardproof.verdict_arbiter import Decision, Evidence, arbitrate

TOOLS = {
    "lceda-pro": ["lceda-pro", "doctor"],
    "ngspice": ["ngspice", "--version"],
}

SESSION_HINT = "请先用 `lceda-pro open --headless true` 启动会话"


def probe(name: str, command: list[str], need_session: bool = True) -> str | None:
    """工具可用返回 None，否则返回失败原因。"""
    if shutil.which(command[0]) is None:
        return f"{name} 不在 PATH 中"
    try:
        run = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"{name} 调用失败：{exc}"

    if name == "lceda-pro":
        envelope = parse_json_envelope(run.stdout)
        if envelope is None:
            if run.returncode != 0:
                return f"{name} 退出码 {run.returncode}"
            return "lceda-pro doctor 输出未找到有效的 JSON 信封"
        if envelope.get("ok") is not True:
            err = envelope.get("error")
            if isinstance(err, dict):
                detail = err.get("message") or err.get("code")
                if detail:
                    return f"lceda-pro doctor 返回失败：{detail}"
            return "lceda-pro doctor 输出未确认 ok: true"
        if need_session:
            value = envelope.get("value")
            if not isinstance(value, dict) or value.get("connected") is not True:
                return f"lceda-pro 会话未连接，{SESSION_HINT}"
        return None

    if run.returncode != 0:
        return f"{name} 退出码 {run.returncode}"
    return None


def run_doctor(
    need_session: bool = True, tools: Iterable[str] | None = None
) -> Decision | None:
    """任一工具不可用返回 ENV_NOT_READY 裁决，全部就绪返回 None。"""
    selected = list(TOOLS) if tools is None else list(tools)
    errors: list[str] = []
    for name in selected:
        cmd = TOOLS.get(name)
        if cmd is None:
            errors.append(f"未知的依赖工具：{name}")
            continue
        reason = probe(name, cmd, need_session=need_session)
        if reason is not None:
            errors.append(reason)
    return arbitrate(Evidence(env_errors=errors)) if errors else None
