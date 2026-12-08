"""工程验证主流程：路径解析、前置检查、隔离副本采集、L1–L6 判定、仲裁与 L8 证据包原子落盘。"""

import dataclasses
from datetime import datetime
import hashlib
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any

from boardproof import fix_plan as fix_plan_mod
from boardproof import l1, l2, l3, l4, l5, l6, l7, l8, lceda
from boardproof.doctor import run_doctor
from boardproof.verdict_arbiter import Decision, Evidence, arbitrate

SUPPORTED_EXTENSIONS: tuple[str, ...] = (".eprj2", ".eprj3")
DEFAULT_OUT_DIR = "evidence_out"
L1_LAYER_LABEL = "L1 官方 ERC/DRC"
L2_LAYER_LABEL = "L2 ngspice 仿真"
L3_LAYER_LABEL = "L3 降额"
L4_LAYER_LABEL = "L4 爬电/电气间隙"
L5_LAYER_LABEL = "L5 I²R 估算"
L6_LAYER_LABEL = "L6 变异击杀率"

# 默认档位下 L1–L6、L8 均已实现，不再有未实现的必需层；L7 默认非必需。
# --profile strict 时 L7 为必需层：未给 --models 即列入 not_run，结论最高 CONDITIONAL。
# --skip-llm 明确跳过 L7：严格模式下列入 not_run。
UNIMPLEMENTED_LAYERS: tuple[tuple[str, str], ...] = ()

EVIDENCE_NOTE = (
    "已实现 L1–L6、L8；"
    "L7 默认非必需；--profile strict 下必需"
)


def resolve_project(path: str | Path) -> tuple[str, Path, Path]:
    """校验并解析工程入口，返回 (kind, project_path, root_dir)。"""
    raw_path = Path(path).expanduser()
    if not raw_path.exists():
        raise SystemExit(f"工程路径不存在：{path}")

    resolved = raw_path.resolve()
    if resolved.is_dir():
        matches = sorted(
            p for p in resolved.iterdir() if p.is_file() and p.suffix.lower() == ".eprj3"
        )
        if not matches:
            raise SystemExit(f"目录内未找到 .eprj3 工程文件：{resolved}")
        if len(matches) > 1:
            names = "、".join(p.name for p in matches)
            raise SystemExit(
                f"目录内找到多个 .eprj3 工程文件（{names}），请明确指定目标文件：{resolved}"
            )
        return ("eprj3", matches[0], resolved)

    if not resolved.is_file():
        raise SystemExit(f"不支持的工程路径类型：{resolved}")

    suffix = resolved.suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        supported = " / ".join(SUPPORTED_EXTENSIONS)
        raise SystemExit(
            f"不支持的工程扩展名「{resolved.suffix or '(无)'}」，仅支持：{supported}"
        )

    kind = suffix.lstrip(".")
    return (kind, resolved, resolved.parent)


def _sha256_file(file_path: Path) -> str:
    digest = hashlib.sha256()
    with file_path.open("rb") as fp:
        for chunk in iter(lambda: fp.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def project_hash(root_dir_or_file: Path) -> str:
    """计算工程指纹：单文件取 sha256；目录对「相对路径+各文件 sha256」排序后再 sha256。"""
    target = Path(root_dir_or_file)
    if target.is_file():
        return _sha256_file(target)

    entries: list[tuple[str, str]] = []
    for current_root, dirnames, filenames in os.walk(target):
        dirnames.sort()
        filenames.sort()
        base = Path(current_root)
        for filename in filenames:
            file_path = base / filename
            if file_path.is_file():
                rel = file_path.relative_to(target).as_posix()
                entries.append((rel, _sha256_file(file_path)))

    entries.sort(key=lambda item: item[0])
    outer = hashlib.sha256()
    for rel, file_digest in entries:
        outer.update(f"{rel}\0{file_digest}\n".encode("utf-8"))
    return outer.hexdigest()


def _build_layers(
    l1_layer: dict[str, Any],
    l2_layer: dict[str, Any],
    l3_layer: dict[str, Any],
    l4_layer: dict[str, Any],
    l5_layer: dict[str, Any],
    l6_layer: dict[str, Any],
    l7_layer: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    unimplemented = dict(UNIMPLEMENTED_LAYERS)
    layers: dict[str, dict[str, Any]] = {
        "L1": l1_layer,
        "L2": l2_layer,
        "L3": l3_layer,
        "L4": l4_layer,
        "L5": l5_layer,
        "L6": l6_layer,
        "L7": l7_layer or {
            "status": "NOT_RUN",
            "required": False,
            "name": "多模型台账",
        },
    }
    if "L8" in unimplemented:
        layers["L8"] = {
            "status": "NOT_RUN",
            "required": True,
            "name": unimplemented["L8"],
        }
    return layers


def _collect_artifacts(
    resolved_spec_path: Path | None,
    raw_enet: Any,
    l2_layer: dict[str, Any],
    resolved_profile: l3.ResolvedProfile | None = None,
) -> dict[str, bytes]:
    """收集可用原始工件原样字节；缺失项跳过不写入。"""
    artifacts: dict[str, bytes] = {}
    if resolved_spec_path is not None and resolved_spec_path.is_file():
        try:
            artifacts["acceptance_spec.yaml"] = resolved_spec_path.read_bytes()
        except OSError:
            pass
    profile = resolved_profile or l3.resolve_profile(None)
    if (
        profile.error is None
        and profile.path is not None
        and profile.artifact_name is not None
    ):
        try:
            artifacts[profile.artifact_name] = profile.path.read_bytes()
        except OSError:
            pass
    if isinstance(raw_enet, str) and raw_enet:
        artifacts["netlist.enet"] = raw_enet.encode("utf-8")
    l2_netlist = l2_layer.get("netlist")
    if isinstance(l2_netlist, str) and l2_netlist:
        artifacts["l2_netlist.cir"] = l2_netlist.encode("utf-8")
    return artifacts


def _write_evidence_pack(
    out_dir: str | Path,
    project_path: Path,
    kind: str,
    sha256_before: str,
    sha256_after: str,
    lceda_pro_version: str | None,
    l1_layer: dict[str, Any],
    l2_layer: dict[str, Any],
    l3_layer: dict[str, Any],
    l4_layer: dict[str, Any],
    l5_layer: dict[str, Any],
    l6_layer: dict[str, Any],
    decision: Decision,
    artifacts: dict[str, bytes] | None = None,
    *,
    fix_plan_record: dict[str, Any],
    l7_layer: dict[str, Any] | None = None,
    profile_meta: dict[str, Any] | None = None,
) -> Path:
    now = datetime.now().astimezone()
    stamp = now.strftime("%Y%m%d-%H%M%S")
    dir_name = f"{project_path.stem}_{stamp}"

    pack: dict[str, Any] = {
        "schema_version": 9,
        "generated_at": now.isoformat(timespec="seconds"),
        "project": {
            "path": str(project_path),
            "kind": kind,
            "sha256_before": sha256_before,
            "sha256_after": sha256_after,
            "unchanged": sha256_before == sha256_after,
        },
        "tools": {
            "lceda_pro_version": lceda_pro_version,
        },
        "profile": profile_meta or {"name": l3.DEFAULT_PROFILE, "strict": False},
        "layers": _build_layers(
            l1_layer=l1_layer,
            l2_layer=l2_layer,
            l3_layer=l3_layer,
            l4_layer=l4_layer,
            l5_layer=l5_layer,
            l6_layer=l6_layer,
            l7_layer=l7_layer,
        ),
        "verdict": decision.verdict.value,
        "blocking_reasons": list(decision.reasons),
        "human_eco": list(decision.human_eco),
        "conditionals": list(decision.conditionals),
        "not_run": list(decision.not_run),
        "note": EVIDENCE_NOTE,
        "fix_plan": fix_plan_record,
    }
    return l8.write_bundle(
        Path(out_dir),
        dir_name,
        pack,
        dict(artifacts) if artifacts is not None else {},
    )


def run_verify(
    path: str | Path,
    out_dir: str | Path = DEFAULT_OUT_DIR,
    spec_path: str | Path | None = None,
    fix_plan: bool = False,
    models: list[str] | None = None,
    profile: str | Path | None = None,
    skip_llm: bool = False,
) -> tuple[Decision, Path]:
    """执行完整验证流程并写出信任证据包，返回 (Decision, pack_path)。

    ``skip_llm`` 表示用户明确跳过 L7：不运行模型；严格模式下列入 ``not_run``，
    默认模式下 L7 仍为非必需，不影响结论。
    """
    """执行完整验证流程并写出信任证据包，返回 (Decision, pack_path)。"""
    kind, project_path, root_dir = resolve_project(path)
    hash_target = project_path if kind == "eprj2" else root_dir
    sha256_before = project_hash(hash_target)

    # 解析降额 profile：内置名（desktop/strict）或 YAML 路径；解析失败不静默回退，交各层失败闭合。
    resolved_profile = l3.resolve_profile(profile)
    strict_mode = resolved_profile.is_builtin and resolved_profile.name == "strict"
    profile_meta = {
        "name": resolved_profile.name,
        "path": str(resolved_profile.path) if resolved_profile.path is not None else None,
        "sha256": resolved_profile.sha256,
        "source": "builtin" if resolved_profile.is_builtin else "file",
        "strict": strict_mode,
        "error": resolved_profile.error,
    }

    # 解析验收规格文件路径：未显式传入时默认查找工程目录下 acceptance_spec.yaml，缺失则交由 L2/L3/L4/L5/L6 判 ERROR。
    resolved_spec_path: Path | None
    if spec_path is not None:
        resolved_spec_path = Path(spec_path).expanduser().resolve()
    else:
        default_spec = root_dir / "acceptance_spec.yaml"
        resolved_spec_path = default_spec if default_spec.is_file() else None

    # 前置检查：verify 自行启动会话，要求 lceda-pro 与 ngspice 均可用。
    env_decision = run_doctor(need_session=False, tools=("lceda-pro", "ngspice"))
    if env_decision is not None:
        # 环境前置失败时 L1–L6 与未实现层均未执行，一并列入 not_run；仍产出完整 L8 证据包与证书。
        env_decision = dataclasses.replace(
            env_decision,
            not_run=[
                L1_LAYER_LABEL,
                L2_LAYER_LABEL,
                L3_LAYER_LABEL,
                L4_LAYER_LABEL,
                L5_LAYER_LABEL,
                L6_LAYER_LABEL,
                *(f"{code} {name}" for code, name in UNIMPLEMENTED_LAYERS),
            ],
        )
        sha256_after = project_hash(hash_target)
        l1_not_run = {
            "status": "NOT_RUN",
            "reasons": [],
            "conditionals": [],
            "summary": None,
            "cleanup": None,
        }
        l2_not_run = {
            "status": "NOT_RUN",
            "required": True,
            "name": "ngspice 仿真",
            "reasons": [],
        }
        l3_not_run = {
            "status": "NOT_RUN",
            "required": True,
            "name": "降额",
            "reasons": [],
            "conditionals": [],
        }
        l4_not_run = {
            "status": "NOT_RUN",
            "required": True,
            "name": "爬电/电气间隙",
            "reasons": [],
        }
        l5_not_run = {
            "status": "NOT_RUN",
            "required": True,
            "name": "I²R 估算",
            "reasons": [],
            "conditionals": [],
        }
        l6_not_run = {
            "status": "NOT_RUN",
            "required": True,
            "name": "变异自证",
            "reasons": [],
            "conditionals": [],
            "min_kill_rate": None,
            "kill_rate": None,
        }
        env_fix_plan_errors = (
            ["[FIX_PLAN] 环境未就绪，未生成修复计划"] if fix_plan else []
        )
        fix_plan_record = fix_plan_mod.plan_record(
            fix_plan,
            [],
            None,
            [],
            [],
            env_fix_plan_errors,
        )
        artifacts = _collect_artifacts(resolved_spec_path, None, l2_not_run)
        pack_path = _write_evidence_pack(
            out_dir=out_dir,
            project_path=project_path,
            kind=kind,
            sha256_before=sha256_before,
            sha256_after=sha256_after,
            lceda_pro_version=None,
            l1_layer=l1_not_run,
            l2_layer=l2_not_run,
            l3_layer=l3_not_run,
            l4_layer=l4_not_run,
            l5_layer=l5_not_run,
            l6_layer=l6_not_run,
            decision=env_decision,
            artifacts=artifacts,
            fix_plan_record=fix_plan_record,
        )
        return env_decision, pack_path

    # 复制到纯英文临时目录运行，避免编辑器双向同步改动原工程。
    tmp_dir = Path(tempfile.mkdtemp(prefix="boardproof_"))
    try:
        work_dir = tmp_dir / "project"
        if kind == "eprj2":
            work_dir.mkdir()
            safe_name = (
                project_path.name
                if project_path.name.isascii()
                else f"project{project_path.suffix.lower()}"
            )
            copied_target = work_dir / safe_name
            shutil.copy2(project_path, copied_target)
        else:
            shutil.copytree(root_dir, work_dir)
            copied_target = work_dir / project_path.relative_to(root_dir)
        collected = lceda.collect(copied_target)
    except Exception as exc:
        err_text = f"准备或采集工程失败：{exc}"
        collected = {
            "raw": {
                "version": None,
                "schematics": [],
                "pcbs": [],
                "pcb_geometry": [],
                "geometry_errors": [err_text],
                "bom_b64": None,
                "enet": None,
                "enet_errors": [err_text],
                "errors": [err_text],
            },
            "cleanup": {
                "server_preexisting": None,
                "session_close": "未执行",
                "stop": "未执行",
            },
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    raw = collected.get("raw")
    raw_dict = raw if isinstance(raw, dict) else {}
    l1_result = l1.judge(raw)
    l2_result = l2.run(
        raw_dict.get("enet"),
        resolved_spec_path,
        raw_dict.get("enet_errors"),
    )
    l3_result = l3.run(
        raw_dict.get("enet"),
        resolved_spec_path,
        l2_result,
        profile_path=resolved_profile,
    )
    l4_result = l4.run(
        raw_dict.get("pcb_geometry"),
        resolved_spec_path,
        raw_dict.get("geometry_errors"),
        strict=strict_mode,
    )
    l5_result = l5.run(
        raw_dict.get("pcb_geometry"),
        resolved_spec_path,
        raw_dict.get("geometry_errors"),
        profile_path=resolved_profile,
    )
    l6_result = l6.run(
        raw_dict,
        resolved_spec_path,
        lambda: project_hash(hash_target),
        profile_path=resolved_profile,
        strict=strict_mode,
    )
    sha256_after = project_hash(hash_target)

    l1_passed = l1_result.status in ("PASS", "WARN")
    conditionals = list(l1_result.conditionals) if l1_result.status == "WARN" else []
    blockers: list[str] = []
    layer_errors: list[str] = []

    if l1_result.status == "FAIL":
        blockers.extend(l1_result.reasons)
    elif l1_result.status == "ERROR":
        layer_errors.extend(l1_result.reasons)

    if l2_result.status == "FAIL":
        blockers.extend(l2_result.reasons)
    elif l2_result.status == "ERROR":
        layer_errors.extend(l2_result.reasons)

    if l3_result.status == "FAIL":
        blockers.extend(l3_result.reasons)
        conditionals.extend(l3_result.conditionals)
    elif l3_result.status == "WARN":
        conditionals.extend(l3_result.conditionals)
    elif l3_result.status == "ERROR":
        layer_errors.extend(l3_result.reasons)

    if l4_result.status == "FAIL":
        blockers.extend(l4_result.reasons)
    elif l4_result.status == "ERROR":
        layer_errors.extend(l4_result.reasons)

    if l5_result.status == "WARN":
        conditionals.extend(l5_result.conditionals)
    elif l5_result.status == "ERROR":
        layer_errors.extend(l5_result.reasons)

    if l6_result.status == "ERROR":
        layer_errors.extend(l6_result.reasons)
        min_kill_rate = None
        kill_rate = None
    else:
        min_kill_rate = l6_result.min_kill_rate
        kill_rate = l6_result.kill_rate
    conditionals.extend(l6_result.conditionals)

    l1_layer = {
        "status": l1_result.status,
        "reasons": list(l1_result.reasons),
        "conditionals": list(l1_result.conditionals),
        "summary": l1_result.summary,
        "cleanup": collected.get("cleanup"),
    }
    l2_layer = {
        "status": l2_result.status,
        "required": True,
        "name": "ngspice 仿真",
        "reasons": list(l2_result.reasons),
        **l2_result.details,
    }
    l3_layer = {
        "status": l3_result.status,
        "required": True,
        "name": "降额",
        "reasons": list(l3_result.reasons),
        "conditionals": list(l3_result.conditionals),
        **l3_result.details,
    }
    l4_layer = {
        "status": l4_result.status,
        "required": True,
        "name": "爬电/电气间隙",
        "reasons": list(l4_result.reasons),
        **l4_result.details,
    }
    l5_layer = {
        "status": l5_result.status,
        "required": True,
        "name": "I²R 估算",
        "reasons": list(l5_result.reasons),
        "conditionals": list(l5_result.conditionals),
        **l5_result.details,
    }
    l6_layer = {
        "status": l6_result.status,
        "required": True,
        "name": "变异自证",
        "reasons": list(l6_result.reasons),
        "conditionals": list(l6_result.conditionals),
        "min_kill_rate": l6_result.min_kill_rate,
        "kill_rate": l6_result.kill_rate,
        **l6_result.details,
    }

    # 按需生成修复计划（只读各层结果，不回写工程）；白名单加载或修复项生成失败时失败闭合。
    eco_items: list[str] = []
    if fix_plan:
        whitelist, source, wl_errors = fix_plan_mod.load_whitelist(resolved_profile)
        fix_plan_errors: list[str] = list(wl_errors)
        if wl_errors:
            planned_items: list[fix_plan_mod.FixItem] = []
            eco_fix_items: list[fix_plan_mod.FixItem] = []
        else:
            fix_items, build_errors = fix_plan_mod.build_items(
                {
                    "L1": l1_layer,
                    "L2": l2_layer,
                    "L3": l3_layer,
                    "L4": l4_layer,
                    "L5": l5_layer,
                },
                whitelist,
            )
            fix_plan_errors.extend(build_errors)
            planned_items, eco_fix_items = fix_plan_mod.split(fix_items)
            eco_items = [fix_plan_mod.render(item) for item in eco_fix_items]
        if fix_plan_errors:
            layer_errors.extend(fix_plan_errors)
        fix_plan_record = fix_plan_mod.plan_record(
            True,
            whitelist,
            source,
            planned_items,
            eco_fix_items,
            fix_plan_errors,
        )
    else:
        fix_plan_record = fix_plan_mod.plan_record(False, [], None, [], [], [])

    # L7 仅在指定模型时运行；其结果只进灰区项，不进阻断与层错误。
    l7_layer: dict[str, Any] | None = None
    if models:
        l7_result = l7.run(l2_result, resolved_spec_path, models)
        conditionals.extend(l7_result.conditionals)
        l7_layer = {
            "status": l7_result.status,
            "required": strict_mode,
            "name": l7.LAYER_NAME,
            "conditionals": list(l7_result.conditionals),
            **l7_result.details,
        }
    elif strict_mode:
        # 严格模式下 L7 为必需层：未给 --models 或 --skip-llm 即列入 not_run，结论最高 CONDITIONAL。
        l7_layer = {
            "status": "NOT_RUN",
            "required": True,
            "name": l7.LAYER_NAME,
            **({"skipped": True} if skip_llm else {}),
        }
    elif skip_llm:
        l7_layer = {
            "status": "NOT_RUN",
            "required": False,
            "name": l7.LAYER_NAME,
            "skipped": True,
        }

    not_run = [f"{code} {name}" for code, name in UNIMPLEMENTED_LAYERS]
    if strict_mode and not models:
        not_run.append(f"L7 {l7.LAYER_NAME}")
    evidence = Evidence(
        l1_passed=l1_passed,
        blockers=blockers,
        layer_errors=layer_errors,
        eco_items=eco_items,
        conditionals=conditionals,
        not_run=not_run,
        min_kill_rate=min_kill_rate,
        kill_rate=kill_rate,
    )

    decision = arbitrate(evidence)
    artifacts = _collect_artifacts(
        resolved_spec_path, raw_dict.get("enet"), l2_layer, resolved_profile
    )
    pack_path = _write_evidence_pack(
        out_dir=out_dir,
        project_path=project_path,
        kind=kind,
        sha256_before=sha256_before,
        sha256_after=sha256_after,
        lceda_pro_version=l1_result.summary.get("lceda_pro_version"),
        l1_layer=l1_layer,
        l2_layer=l2_layer,
        l3_layer=l3_layer,
        l4_layer=l4_layer,
        l5_layer=l5_layer,
        l6_layer=l6_layer,
        decision=decision,
        artifacts=artifacts,
        fix_plan_record=fix_plan_record,
        l7_layer=l7_layer,
        profile_meta=profile_meta,
    )
    return decision, pack_path
