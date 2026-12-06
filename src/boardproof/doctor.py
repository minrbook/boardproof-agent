"""环境检查：只探测真实可用性，不伪造结果。"""

import re
import shutil
import subprocess

from boardproof.verdict_arbiter import Decision, Evidence, arbitrate

# 实测命令：lceda-pro doctor 应返回 ok: true（实现方案 §3.3，具体输出格式待 W1 Spike 核实）。
TOOLS = {
    "lceda-pro": ["lceda-pro", "doctor"],
    "ngspice": ["ngspice", "--version"],
}


def probe(name: str, command: list[str]) -> str | None:
    """工具可用返回 None，否则返回失败原因。"""
    if shutil.which(command[0]) is None:
        return f"{name} 不在 PATH 中"
    try:
        run = subprocess.run(command, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"{name} 调用失败：{exc}"
    if run.returncode != 0:
        return f"{name} 退出码 {run.returncode}"
    if name == "lceda-pro" and not re.search(
        r"""["']?ok["']?\s*[:=]\s*true""", run.stdout, re.IGNORECASE
    ):
        return "lceda-pro doctor 输出未确认 ok: true"
    return None


def run_doctor() -> Decision | None:
    """任一工具不可用返回 ENV_NOT_READY 裁决，全部就绪返回 None。"""
    errors = [
        reason for name, cmd in TOOLS.items() if (reason := probe(name, cmd))
    ]
    return arbitrate(Evidence(env_errors=errors)) if errors else None
