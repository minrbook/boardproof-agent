"""工程验证主流程：路径解析、前置检查、隔离副本采集、L1 判定、仲裁与证据包落盘。"""

import dataclasses
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any

from boardproof import l1, lceda
from boardproof.doctor import run_doctor
from boardproof.verdict_arbiter import Decision, Evidence, arbitrate

SUPPORTED_EXTENSIONS: tuple[str, ...] = (".eprj2", ".eprj3")
DEFAULT_OUT_DIR = "evidence_out"
L1_LAYER_LABEL = "L1 官方 ERC/DRC"

# 默认档位下 L2–L6、L8 尚未实现，按规则 A 列为必需但未执行层；L7 默认非必需。
# 严格模式下 L7 必需，--skip-llm 仅在严格模式下使其列入 not_run、结论最高 CONDITIONAL；待做 --profile 时实现。
UNIMPLEMENTED_LAYERS: tuple[tuple[str, str], ...] = (
    ("L2", "ngspice 仿真"),
    ("L3", "降额"),
    ("L4", "爬电/电气间隙"),
    ("L5", "I²R 估算"),
    ("L6", "变异击杀率"),
    ("L8", "追溯证书"),
)

EVIDENCE_NOTE = (
    "仅 L1 已实现；L2–L6、L8 必需但未执行（规则 A）；"
    "L7 默认非必需，严格模式下必需（严格模式待 --profile 实现）"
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


def _build_unimplemented_layers() -> dict[str, dict[str, Any]]:
    layers: dict[str, dict[str, Any]] = {}
    for code, name in UNIMPLEMENTED_LAYERS:
        if code == "L8":
            layers["L7"] = {
                "status": "NOT_RUN",
                "required": False,
                "name": "多模型台账",
            }
        layers[code] = {"status": "NOT_RUN", "required": True, "name": name}
    return layers


def _write_evidence_pack(
    out_dir: str | Path,
    project_path: Path,
    kind: str,
    sha256_before: str,
    sha256_after: str,
    lceda_pro_version: str | None,
    l1_layer: dict[str, Any],
    decision: Decision,
) -> Path:
    now = datetime.now().astimezone()
    stamp = now.strftime("%Y%m%d-%H%M%S")
    pack_dir = Path(out_dir) / f"{project_path.stem}_{stamp}"
    pack_dir.mkdir(parents=True, exist_ok=True)
    pack_path = (pack_dir / "trust_evidence_pack.json").resolve()

    pack: dict[str, Any] = {
        "schema_version": 3,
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
        "layers": {
            "L1": l1_layer,
            **_build_unimplemented_layers(),
        },
        "verdict": decision.verdict.value,
        "blocking_reasons": list(decision.reasons),
        "human_eco": list(decision.human_eco),
        "conditionals": list(decision.conditionals),
        "not_run": list(decision.not_run),
        "note": EVIDENCE_NOTE,
    }
    pack_path.write_text(
        json.dumps(pack, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return pack_path


def run_verify(
    path: str | Path, out_dir: str | Path = DEFAULT_OUT_DIR
) -> tuple[Decision, Path]:
    """执行完整验证流程并写出信任证据包，返回 (Decision, pack_path)。"""
    kind, project_path, root_dir = resolve_project(path)
    hash_target = project_path if kind == "eprj2" else root_dir
    sha256_before = project_hash(hash_target)

    # 前置检查：verify 自行启动会话，只要求 lceda-pro 可用且 doctor 返回 ok: true。
    env_decision = run_doctor(need_session=False, tools=("lceda-pro",))
    if env_decision is not None:
        # 环境前置失败时 L1 与未实现层均未执行，一并列入 not_run。
        env_decision = dataclasses.replace(
            env_decision,
            not_run=[
                L1_LAYER_LABEL,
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
        pack_path = _write_evidence_pack(
            out_dir=out_dir,
            project_path=project_path,
            kind=kind,
            sha256_before=sha256_before,
            sha256_after=sha256_after,
            lceda_pro_version=None,
            l1_layer=l1_not_run,
            decision=env_decision,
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
        collected = {
            "raw": {
                "version": None,
                "schematics": [],
                "pcbs": [],
                "bom_b64": None,
                "errors": [f"准备或采集工程失败：{exc}"],
            },
            "cleanup": {"session_close": "未执行", "stop": "未执行"},
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    l1_result = l1.judge(collected.get("raw"))
    sha256_after = project_hash(hash_target)

    not_run = [f"{code} {name}" for code, name in UNIMPLEMENTED_LAYERS]
    if l1_result.status == "PASS":
        evidence = Evidence(l1_passed=True, not_run=not_run, min_kill_rate=None)
    elif l1_result.status == "WARN":
        evidence = Evidence(
            l1_passed=True,
            conditionals=list(l1_result.conditionals),
            not_run=not_run,
            min_kill_rate=None,
        )
    elif l1_result.status == "FAIL":
        evidence = Evidence(
            l1_passed=False,
            blockers=list(l1_result.reasons),
            not_run=not_run,
            min_kill_rate=None,
        )
    else:
        evidence = Evidence(
            l1_passed=False,
            layer_errors=list(l1_result.reasons),
            not_run=not_run,
            min_kill_rate=None,
        )

    decision = arbitrate(evidence)
    l1_layer = {
        "status": l1_result.status,
        "reasons": list(l1_result.reasons),
        "conditionals": list(l1_result.conditionals),
        "summary": l1_result.summary,
        "cleanup": collected.get("cleanup"),
    }
    pack_path = _write_evidence_pack(
        out_dir=out_dir,
        project_path=project_path,
        kind=kind,
        sha256_before=sha256_before,
        sha256_after=sha256_after,
        lceda_pro_version=l1_result.summary.get("lceda_pro_version"),
        l1_layer=l1_layer,
        decision=decision,
    )
    return decision, pack_path
