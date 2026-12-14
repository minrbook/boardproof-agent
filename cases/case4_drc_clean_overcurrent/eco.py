"""Build the case and replace the resistor on a separate project copy."""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import uuid

import yaml

from boardproof.lceda import run_json

CASES_DIR = Path(__file__).resolve().parents[1]
if str(CASES_DIR) not in sys.path:
    sys.path.insert(0, str(CASES_DIR))

from jsinline import load_script


CASE = Path(__file__).resolve().parent
BASE_SCRIPTS = CASE.parent / "case1_pwr_led" / "scripts"


def cli(*args):
    response = run_json(args, timeout=330)
    if response.get("ok") is not True:
        raise RuntimeError(response.get("error", response))
    return response.get("value")


@contextmanager
def session(project=None):
    args = ("--path", str(project)) if project else ()
    session_id = cli("open", *args, "--headless", "true")["sessionId"]
    try:
        yield session_id
    finally:
        cli("session", "close", "--session", session_id, "--destroy")


def invoke(session_id, script):
    return cli("invoke", "--session", session_id, "--timeout", "300000",
               "--code-file", str(script))


def write_log(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_spec(path):
    base = BASE_SCRIPTS.parent / "acceptance_spec.yaml"
    spec = yaml.safe_load(base.read_text(encoding="utf-8"))
    for net in spec["l5"]["nets"]:
        upstream = net["net"] in {"5V", "GND"}
        net["current_a"] = 0.060 if upstream else 0.050
        net["basis"] = "案例走线复核包络：LED 支路 50 mA" + (" + 稳压器静态电流 10 mA" if upstream else "")
    path.write_text(yaml.safe_dump(spec, allow_unicode=True, sort_keys=False), encoding="utf-8")


def build(out, projects_dir):
    out.mkdir(parents=True)
    name = "boardproof_case4_" + uuid.uuid4().hex[:10]
    source = load_script(BASE_SCRIPTS / "01_create_schematic.js")
    declaration = "const PROJECT_NAME = 'case1_pwr_led';"
    if source.count(declaration) != 1 or source.count("'C21190'") != 2:
        raise RuntimeError("案例 1 的工程名或 R1 声明已变更")
    source = source.replace(declaration, f"const PROJECT_NAME = '{name}';")
    source = source.replace("'C21190'", "'C23004'")
    with tempfile.TemporaryDirectory(prefix="boardproof-case4-") as directory:
        script = Path(directory) / "create.js"
        script.write_text(source, encoding="utf-8")
        with session() as sid:
            schematic = invoke(sid, script)
    write_log(out / "schematic-build.json", schematic)
    if schematic["errors"]:
        raise RuntimeError(schematic["errors"])

    project = projects_dir / name / (name + ".eprj3")
    with session(project) as sid:
        pcb = invoke(sid, BASE_SCRIPTS / "02_pcb.js")
    write_log(out / "pcb-build.json", pcb)
    if pcb["errors"]:
        raise RuntimeError(pcb["errors"])

    suspect = out / "suspect"
    shutil.copytree(project.parent, suspect)
    write_spec(suspect / "acceptance_spec.yaml")
    return suspect / project.name


def swap(project, old_part, new_part, log):
    with tempfile.TemporaryDirectory(prefix="boardproof-case4-") as directory:
        script = Path(directory) / "swap.js"
        source = (CASE / "replace_r1.js").read_text(encoding="utf-8")
        options = json.dumps({"oldPart": old_part, "newPart": new_part})
        script.write_text(f"const options = {options};\n{source}", encoding="utf-8")
        with session(project) as sid:
            value = invoke(sid, script)
    write_log(log, value)


def repair(source, destination):
    source = source.resolve(strict=True)
    destination = destination.resolve()
    if source.parent in destination.parents:
        raise ValueError("复验副本须放在原工程目录之外")
    if not source.is_file() or source.suffix.lower() != ".eprj3":
        raise ValueError("请指定疑似故障板的 .eprj3 文件")
    log = destination.parent / f"{destination.name}.eco.json"
    if destination.exists() or log.exists():
        raise FileExistsError(f"修复输出或记录已存在：{destination}")
    with tempfile.TemporaryDirectory(prefix="boardproof-case4-eco-", dir=destination.parent) as directory:
        staging = Path(directory)
        copy = staging / "project"
        shutil.copytree(source.parent, copy)
        swap(copy / source.name, "C23004", "C21190", staging / "eco.json")
        # The editor can still hold a handle on its session directory on Windows.
        ready_copy = staging / "saved"
        shutil.copytree(copy, ready_copy)
        ready_copy.rename(destination)
        (staging / "eco.json").rename(log)
    return destination / source.name


def demo(out, projects_dir):
    from boardproof.verify import run_verify
    from check import compare

    suspect = build(out, projects_dir)
    result, before = run_verify(suspect, out / "before", fix_plan=True, skip_llm=True)
    print(f"修复前 {result.verdict.value}，证据包 {before.parent}", flush=True)
    if result.verdict.value != "BLOCKED" or not any("I_D1" in reason for reason in result.reasons):
        raise RuntimeError("故障工程未重现 LED 过流阻断，终止演示")
    repaired = repair(suspect, out / "repaired")
    result, after = run_verify(repaired, out / "after", skip_llm=True)
    print(f"复验 {result.verdict.value}，证据包 {after.parent}", flush=True)
    compare(before.parent, after.parent, out / "repaired.eco.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    projects = Path.home() / ("Documents/LCEDA-Pro/projects" if os.name == "nt" else "LCEDA-Pro/projects")
    for command, help_text in (("build", "生成疑似故障板"), ("demo", "重建、验证、换件、复验并比较证据")):
        build_args = commands.add_parser(command, help=help_text)
        build_args.add_argument("out", type=Path)
        build_args.add_argument("--projects-dir", type=Path, default=projects)
    fix_args = commands.add_parser("repair", help="仅对新建副本执行指定的器件替换")
    fix_args.add_argument("project", type=Path)
    fix_args.add_argument("destination", type=Path)
    args = parser.parse_args()
    if args.command == "repair":
        print(repair(args.project, args.destination))
        return
    args_out, args_projects = args.out.resolve(), args.projects_dir.expanduser().resolve()
    if args.command == "build":
        print(build(args_out, args_projects))
    else:
        demo(args_out, args_projects)


if __name__ == "__main__":
    main()
