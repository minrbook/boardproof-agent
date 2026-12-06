"""命令行入口。"""

import argparse

from boardproof.doctor import run_doctor


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="boardproof", description="BoardProof（板证）")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor", help="检查 lceda-pro 与 ngspice 环境")
    sub.add_parser("verify", help="验证 .eprj3 工程（尚未实现）")
    args = parser.parse_args(argv)

    if args.command == "verify":
        raise SystemExit("verify 尚未实现")

    # TODO(待定)：退出码数值待用户拍板，暂用 0 / 1。
    decision = run_doctor()
    if decision is None:
        print("环境就绪：lceda-pro 与 ngspice 均可用")
        return
    print(decision.verdict.value)
    for reason in decision.reasons:
        print(f"- {reason}")
    raise SystemExit(1)
