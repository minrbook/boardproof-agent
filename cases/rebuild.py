"""Rebuild cases 1–3 with JLCEDA without replacing existing projects."""

import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import uuid

from boardproof import lceda
from case4_drc_clean_overcurrent.eco import session, write_log
from jsinline import load_script


CASES = {"case1": "case1_pwr_led", "case2": "case2_pwr_led_defect", "case3": "case3_relay_isolation"}
CASES_DIR = Path(__file__).resolve().parent


def require_netlist_self_check(value: dict, step: str = "01_create_schematic") -> None:
    if not isinstance(value, dict):
        raise RuntimeError(f"{step} 返回值无效（需为 dict）")
    summary = value.get("netlistSummary")
    if not isinstance(summary, dict):
        raise RuntimeError(f"{step} 缺少有效的 netlistSummary（需为 dict）")
    if summary.get("parsed") is not True:
        raise RuntimeError(f"{step} 的 netlistSummary.parsed 不为 True")
    verification = summary.get("verification")
    if not isinstance(verification, dict):
        raise RuntimeError(f"{step} 缺少有效的 netlistSummary.verification（需为 dict）")
    if verification.get("ok") is not True:
        raise RuntimeError(f"{step} 的 netlistSummary.verification.ok 不为 True")
    if verification.get("reason") is not None:
        raise RuntimeError(f"{step} 的 netlistSummary.verification.reason 非空：{verification.get('reason')!r}")
    derivation_errors = verification.get("derivationErrors")
    if not isinstance(derivation_errors, list) or derivation_errors:
        raise RuntimeError(f"{step} 的 netlistSummary.verification.derivationErrors 必须为空列表")
    expected_nets = verification.get("expectedNets")
    if not isinstance(expected_nets, dict) or not expected_nets:
        raise RuntimeError(f"{step} 的 netlistSummary.verification.expectedNets 必须为非空 dict")
    missing_nets = verification.get("missingNets")
    if not isinstance(missing_nets, list) or missing_nets:
        raise RuntimeError(f"{step} 的 netlistSummary.verification.missingNets 必须为空列表")
    extra_nets = verification.get("extraNets")
    if not isinstance(extra_nets, list) or extra_nets:
        raise RuntimeError(f"{step} 的 netlistSummary.verification.extraNets 必须为空列表")


def run_step(session_id: str, script: Path, log: Path) -> dict:
    response = lceda.run_json(
        ("invoke", "--session", session_id, "--timeout", "300000", "--code-file", str(script)),
        timeout=330,
    )
    with log.open("x", encoding="utf-8") as stream:
        json.dump(response, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    value = response.get("value")
    if response.get("ok") is not True or not isinstance(value, dict) or value.get("errors") != []:
        raise RuntimeError(f"EDA 步骤失败，详见 {log}")
    return value


def rebuild(case: str, out: Path, projects: Path) -> None:
    project_name = CASES[case]
    destination = out / project_name
    variant = out / "case2_l1_error"
    logs = out / "logs"
    paths = [destination, out / "01_schematic.json", out / "02_pcb.json", logs]
    if case == "case2":
        paths.append(variant)
    for path in paths:
        if path.exists() or path.is_symlink():
            raise FileExistsError(f"输出路径已存在，请使用新目录：{path}")
    logs.mkdir(parents=True)

    scripts = CASES_DIR / project_name / "scripts"
    name = f"{project_name}_{uuid.uuid4().hex[:10]}"
    source = load_script(scripts / "01_create_schematic.js")
    declaration = f"const PROJECT_NAME = '{project_name}';"
    if source.count(declaration) != 1:
        raise RuntimeError(f"找不到唯一工程名声明：{scripts / '01_create_schematic.js'}")
    with tempfile.TemporaryDirectory(prefix="boardproof-rebuild-") as directory:
        schematic = Path(directory) / "create.js"
        schematic.write_text(source.replace(declaration, f"const PROJECT_NAME = '{name}';"), encoding="utf-8")
        with session() as session_id:
            schematic_value = run_step(session_id, schematic, out / "01_schematic.json")
        require_netlist_self_check(schematic_value)

    project = projects / name / f"{name}.eprj3"
    if not project.is_file():
        raise FileNotFoundError(f"找不到新工程，请核对编辑器工程目录：{project}")
    with session(project) as session_id:
        run_step(session_id, scripts / "02_pcb.js", out / "02_pcb.json")

    shutil.copytree(project.parent, destination)
    (destination / project.name).rename(destination / f"{project_name}.eprj3")
    outputs = [destination]
    if case == "case2":
        shutil.copytree(destination, variant)
        truncated = (variant / f"{project_name}.eprj3").rename(variant / f"{variant.name}.eprj3")
        with truncated.open("r+b") as stream:
            stream.truncate(truncated.stat().st_size // 2)
        outputs.append(variant)

    write_log(logs / "projects.json", {"eda_project": str(project), "copies": [str(path) for path in outputs]})
    spec = CASES_DIR / project_name / "acceptance_spec.yaml"
    for output in outputs:
        print(f"工程路径：{output}")
        evidence = out / "evidence" / output.name
        print(f'boardproof verify "{output}" --spec "{spec}" --out "{evidence}"')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=CASES)
    parser.add_argument("out", type=Path, nargs="?")
    default_projects = Path.home() / ("Documents/LCEDA-Pro/projects" if os.name == "nt" else "LCEDA-Pro/projects")
    parser.add_argument("--projects-dir", type=Path, default=Path(os.environ.get("LCEDA_PROJECTS_DIR") or default_projects))
    args = parser.parse_args()
    out = args.out if args.out is not None else CASES_DIR / CASES[args.case] / "out"
    lceda.LCEDA_BIN = os.environ.get("LCEDA_BIN") or lceda.LCEDA_BIN
    try:
        rebuild(args.case, out.expanduser().resolve(), args.projects_dir.expanduser().resolve())
    except (OSError, RuntimeError, ValueError, KeyError) as exc:
        print(f"重建失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
