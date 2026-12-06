"""命令行入口。"""

import argparse
from pathlib import Path

from boardproof.doctor import run_doctor
from boardproof.l8 import EvidenceBuildError, verify_pack
from boardproof.verdict_arbiter import Verdict
from boardproof.verify import DEFAULT_OUT_DIR, run_verify


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="boardproof", description="BoardProof（板证）")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor", help="检查 lceda-pro 与 ngspice 环境")

    verify_parser = sub.add_parser("verify", help="验证 .eprj2 / .eprj3 工程")
    verify_parser.add_argument("project", help="工程文件（.eprj2 / .eprj3）或工程目录路径")
    verify_parser.add_argument(
        "--out",
        default=DEFAULT_OUT_DIR,
        metavar="DIR",
        help=f"证据包输出目录（默认：{DEFAULT_OUT_DIR}）",
    )
    verify_parser.add_argument(
        "--spec",
        default=None,
        metavar="PATH",
        help="L2 断言文件 acceptance_spec.yaml；默认取工程目录下同名文件，缺失则 L2 判层错误",
    )

    verify_pack_parser = sub.add_parser("verify-pack", help="校验证据包 SHA-256 清单完整性")
    verify_pack_parser.add_argument("pack_dir", help="证据包目录路径")

    args = parser.parse_args(argv)

    if args.command == "verify":
        try:
            decision, pack_path = run_verify(args.project, args.out, spec_path=args.spec)
        except EvidenceBuildError as exc:
            print("EVIDENCE_BUILD_ERROR")
            print(f"- {exc}")
            raise SystemExit(2) from None
        print(decision.verdict.value)
        for title, items in (
            ("阻断原因：", decision.reasons),
            ("人工 ECO：", decision.human_eco),
            ("灰区项：", decision.conditionals),
            ("未执行（必需）：", decision.not_run),
        ):
            if items:
                print(title)
                for item in items:
                    print(f"- {item}")
        print(f"证据包：{pack_path}")
        if decision.verdict != Verdict.VERIFIED:
            raise SystemExit(1)
        return

    if args.command == "verify-pack":
        issues = verify_pack(Path(args.pack_dir))
        if not issues:
            print("OK")
            return
        for issue in issues:
            print(issue)
        raise SystemExit(1)

    decision = run_doctor(need_session=True)
    if decision is None:
        print("环境就绪：lceda-pro 与 ngspice 均可用")
        return
    print(decision.verdict.value)
    for reason in decision.reasons:
        print(f"- {reason}")
    raise SystemExit(1)
