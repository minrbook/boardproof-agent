"""命令行入口。"""

import argparse
import hashlib
import json
from pathlib import Path

from boardproof import l2, l3, l7, warn_items
from boardproof.doctor import run_doctor
from boardproof.l8 import EvidenceBuildError, verify_pack
from boardproof.verdict_arbiter import Verdict
from boardproof.verify import DEFAULT_OUT_DIR, run_verify


def _load_pack_json(pack_path: Path | str) -> dict | None:
    """读取已写出证据包 JSON；失败返回 None。"""
    try:
        target = Path(pack_path)
        if target.is_dir():
            target = target / "trust_evidence_pack.json"
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _is_l7_optional_not_run_data(data: dict | None) -> bool:
    """判断证据包字典中 L7 是否为非必需且未运行。"""
    if not isinstance(data, dict):
        return False
    layers = data.get("layers")
    if not isinstance(layers, dict):
        return False
    l7 = layers.get("L7")
    if not isinstance(l7, dict):
        return False
    required = l7.get("required")
    if required is None:
        required = False
    if not isinstance(required, bool):
        return False
    return (not required) and l7.get("status") == "NOT_RUN"


def _l7_is_optional_not_run(pack_path: Path | str) -> bool:
    """检查已写出证据包中 L7 是否为非必需且未运行。"""
    return _is_l7_optional_not_run_data(_load_pack_json(pack_path))


def _print_warn_items(data: dict | None) -> None:
    """若证据包存在超门限但判灰区的数值项，打印醒目汇总。"""
    if not isinstance(data, dict):
        return
    items = warn_items.collect(data)
    if not items:
        return
    print("超限预警项（实际值 / 门限 / 倍数）：")
    for item in items:
        print(f"- {warn_items.format_line(item)}")


def _print_fix_plan(data: dict | None) -> None:
    """若证据包启用了 --fix-plan，输出白名单内修复计划与说明。"""
    if not isinstance(data, dict):
        return
    fp = data.get("fix_plan")
    if not isinstance(fp, dict) or fp.get("enabled") is not True:
        return
    print("修复计划（白名单内，由人执行）：")
    raw_planned = fp.get("planned")
    planned = (
        [item for item in raw_planned if isinstance(item, dict)]
        if isinstance(raw_planned, list)
        else []
    )
    if planned:
        for item in planned:
            layer = item.get("layer", "")
            action = item.get("action", "")
            print(f"- [FIX_PLAN][{layer}] {action}")
    else:
        print("- 无")
    raw_errors = fp.get("errors")
    errors = [str(err) for err in raw_errors] if isinstance(raw_errors, list) else []
    if errors:
        print("修复计划错误：")
        for err in errors:
            print(f"- {err}")
    print("说明：只出修复计划，不自动修改工程，由人执行修复")


def _split_models(raw: str | None) -> list[str]:
    return [item.strip() for item in (raw or "").split(",") if item.strip()]


def _review(netlist: str, spec: str, models: list[str], out_dir: str) -> int:
    """只凭导出的网表与规格运行 L2 与 L7；不给放行结论。"""
    if not models:
        print("--models 不能为空，写法如 bl:qwen4-max,claude:claude-sonnet-5-5")
        return 2
    try:
        enet_text = Path(netlist).read_text(encoding="utf-8")
    except (OSError, ValueError) as exc:
        print(f"读取网表失败：{exc}")
        return 2
    spec_path = Path(spec).expanduser().resolve()
    l2_result = l2.run(enet_text, spec_path)
    print(f"L2 仿真：{l2_result.status}")
    for reason in l2_result.reasons:
        print(f"- {reason}")
    result = l7.run(l2_result, spec_path, models)
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)
    ledger = {
        "netlist_sha256": hashlib.sha256(enet_text.encode("utf-8")).hexdigest(),
        "spec_sha256": l2_result.details.get("spec_sha256"),
        "ngspice_version": l2_result.details.get("ngspice_version"),
        "l2_status": l2_result.status,
        "l7_status": result.status,
        "conditionals": result.conditionals,
        **result.details,
    }
    (target / "l7_ledger.json").write_text(
        json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (target / "l7_ledger.md").write_text(l7.render_markdown(result), encoding="utf-8")
    print(f"L7 模型预测台账：{result.status}")
    if result.details.get("note"):
        print(f"- {result.details['note']}")
    for item in result.conditionals:
        print(f"- {item}")
    print(f"台账：{target / 'l7_ledger.md'}")
    print("说明：review 只做仿真与模型比对，不是放行结论；放行请用 verify")
    return 1 if result.status == "ERROR" else 0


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
    verify_parser.add_argument(
        "--fix-plan",
        action="store_true",
        help="只出修复计划，不自动修改工程，由人执行修复；白名单内项列入修复计划，越界项写入人工 ECO",
    )

    verify_parser.add_argument(
        "--profile",
        default=l3.DEFAULT_PROFILE,
        metavar="NAME|PATH",
        help=f"降额 profile：内置名（{'、'.join(l3.BUILTIN_PROFILES)}）或 YAML 路径，默认 {l3.DEFAULT_PROFILE}",
    )
    l7_group = verify_parser.add_mutually_exclusive_group()
    l7_group.add_argument(
        "--models",
        default=None,
        metavar="通道:模型,…",
        help="运行 L7 模型预测台账；通道取 claude/codex/bl/openai",
    )
    l7_group.add_argument(
        "--skip-llm",
        action="store_true",
        help="明确跳过 L7 模型评审；严格模式下该层列入未执行，结论最高 CONDITIONAL",
    )

    review_parser = sub.add_parser(
        "review", help="用导出的网表做仿真与模型预测比对（不需要 lceda-pro）"
    )
    review_parser.add_argument("--netlist", required=True, help=".enet 网表路径")
    review_parser.add_argument("--spec", required=True, help="验收规格 YAML")
    review_parser.add_argument("--models", required=True, help="通道:模型，逗号分隔")
    review_parser.add_argument("--out", default="review_out", metavar="DIR", help="台账输出目录")

    verify_pack_parser = sub.add_parser("verify-pack", help="校验证据包 SHA-256 清单完整性")
    verify_pack_parser.add_argument("pack_dir", help="证据包目录路径")

    args = parser.parse_args(argv)

    if args.command == "verify":
        try:
            decision, pack_path = run_verify(
                args.project,
                args.out,
                spec_path=args.spec,
                fix_plan=args.fix_plan,
                profile=args.profile,
                skip_llm=args.skip_llm,
                **({"models": _split_models(args.models)} if args.models else {}),
            )
        except EvidenceBuildError as exc:
            print("EVIDENCE_BUILD_ERROR")
            print(f"- {exc}")
            raise SystemExit(2) from None
        pack_data = _load_pack_json(pack_path)
        print(decision.verdict.value)
        for title, items in (
            ("阻断原因：", decision.reasons),
            ("人工 ECO：", decision.human_eco),
            ("灰区项：", decision.conditionals),
        ):
            if items:
                print(title)
                for item in items:
                    print(f"- {item}")
        _print_warn_items(pack_data)
        if decision.not_run:
            print("未执行（必需）：")
            for item in decision.not_run:
                print(f"- {item}")
        _print_fix_plan(pack_data)
        if _is_l7_optional_not_run_data(pack_data):
            print("L7：非必需，未运行")
        print(f"证据包：{pack_path}")
        if decision.verdict != Verdict.VERIFIED:
            raise SystemExit(1)
        return

    if args.command == "review":
        code = _review(args.netlist, args.spec, _split_models(args.models), args.out)
        if code:
            raise SystemExit(code)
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


if __name__ == "__main__":
    main()
