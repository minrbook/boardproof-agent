"""L1 证据层纯判定逻辑：官方 ERC/DRC 与 BOM 最小门禁（失败闭合）。

原理图仅存在 warn 级 ERC/DRC 提示时，L1 不算硬失败（状态为 WARN），而是将警告归入
conditionals，使仲裁总结论最高为 CONDITIONAL、拿不到 VERIFIED，这与「VERIFIED 要求 L1 为 PASS」一致。
"""

import base64
import binascii
import csv
from dataclasses import dataclass, field
import io
from typing import Any, Literal

REQUIRED_RAW_KEYS = ("version", "schematics", "pcbs", "bom_b64", "errors")
REQUIRED_BOM_COLUMNS = ("Designator", "Quantity", "Footprint", "Supplier Part")
MAX_RULE_PREVIEW = 5


@dataclass(frozen=True)
class L1Result:
    """L1 层判定结果。"""

    status: Literal["PASS", "WARN", "FAIL", "ERROR"]
    reasons: list[str]
    summary: dict[str, Any]
    conditionals: list[str] = field(default_factory=list)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _prefix(text: str) -> str:
    return text if text.startswith("[L1]") else f"[L1] {text}"


def _preview_rules(items: list[str]) -> str:
    seen: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.append(item)
    if not seen:
        return ""
    if len(seen) <= MAX_RULE_PREVIEW:
        return "、".join(seen)
    return "、".join(seen[:MAX_RULE_PREVIEW]) + f" 等 {len(seen)} 类规则"


def _judge_schematics(
    schematics: Any, errors: list[str], fails: list[str], warns: list[str]
) -> tuple[int, int, int]:
    if not isinstance(schematics, list):
        errors.append("[L1] 采集结果字段 schematics 类型错误（预期为列表）")
        return 0, 0, 0

    page_count = 0
    total_violations = 0
    total_warnings = 0
    for idx, sch in enumerate(schematics, start=1):
        if not isinstance(sch, dict):
            errors.append(f"[L1] 第 {idx} 项原理图数据格式错误（预期为对象）")
            continue
        if not {"name", "page", "violations"}.issubset(sch):
            errors.append(f"[L1] 第 {idx} 项原理图缺少必需字段（name/page/violations）")
            continue
        violations = sch["violations"]
        if not isinstance(violations, list):
            errors.append(
                f"[L1] 原理图「{sch['name']}/{sch['page']}」的 violations 不是列表"
            )
            continue

        page_count += 1
        sch_label = f"{sch['name']}/{sch['page']}"
        if not violations:
            continue

        hard_tags: list[str] = []
        warn_tags: list[str] = []
        hard_count = 0
        warn_count = 0
        for v in violations:
            if not isinstance(v, dict):
                errors.append(f"[L1] 原理图「{sch_label}」违规项格式错误（预期为对象）")
                continue
            rule = str(v.get("rule") or "未知规则")
            raw_type = v.get("type")
            # 失败闭合：仅显式 type == "warn" 归为警告，其余（error/fatalError/未知/缺失）均按硬违规处理。
            if isinstance(raw_type, str) and raw_type == "warn":
                warn_count += 1
                warn_tags.append(f"{rule}(warn)")
            else:
                hard_count += 1
                vtype = raw_type.strip() if isinstance(raw_type, str) else ""
                hard_tags.append(f"{rule}({vtype or 'unknown'})")

        total_violations += hard_count
        total_warnings += warn_count

        if hard_count:
            preview = _preview_rules(hard_tags)
            detail = f"（{preview}）" if preview else ""
            fails.append(
                f"[L1] 原理图「{sch_label}」存在 {hard_count} 条 ERC/DRC 违规{detail}"
            )
        if warn_count:
            preview = _preview_rules(warn_tags)
            detail = f"（{preview}）" if preview else ""
            warns.append(
                f"[L1] 原理图「{sch_label}」存在 {warn_count} 条 ERC/DRC 警告{detail}"
            )

    return page_count, total_violations, total_warnings


def _judge_pcbs(pcbs: Any, errors: list[str], fails: list[str]) -> tuple[int, int]:
    if not isinstance(pcbs, list):
        errors.append("[L1] 采集结果字段 pcbs 类型错误（预期为列表）")
        return 0, 0

    pcb_count = 0
    pcb_failed = 0
    required = {"name", "state", "totalCount", "failedItems", "violations"}

    for idx, pcb in enumerate(pcbs, start=1):
        if not isinstance(pcb, dict):
            errors.append(f"[L1] 第 {idx} 项 PCB 数据格式错误（预期为对象）")
            continue
        if not required.issubset(pcb):
            errors.append(
                f"[L1] 第 {idx} 项 PCB 缺少必需字段（name/state/totalCount/failedItems/violations）"
            )
            continue

        pcb_count += 1
        name = str(pcb["name"])
        state = pcb["state"]
        total_count = pcb["totalCount"]
        failed_items = pcb["failedItems"]
        violations = pcb["violations"]

        if (
            not isinstance(state, str)
            or not _is_int(total_count)
            or not _is_int(failed_items)
            or not isinstance(violations, list)
            or total_count < 0
            or failed_items < 0
        ):
            pcb_failed += 1
            errors.append(f"[L1] PCB「{name}」DRC 结果字段缺失或类型异常")
            continue

        if state != "passed" or total_count > 0 or failed_items > 0 or len(violations) > 0:
            pcb_failed += 1
            rule_names: list[str] = []
            for v in violations:
                if not isinstance(v, dict):
                    errors.append(f"[L1] PCB「{name}」违规项格式错误（预期为对象）")
                    continue
                rule = str(v.get("ruleName") or v.get("errorType") or "未知规则")
                rule_names.append(rule)
            preview = _preview_rules(rule_names)
            rule_desc = f"，规则：{preview}" if preview else ""
            violation_num = max(total_count, len(violations))
            fails.append(
                f"[L1] PCB「{name}」DRC 未通过（state={state}，违规数={violation_num}，"
                f"失败项={failed_items}{rule_desc}）"
            )

    return pcb_count, pcb_failed


def _judge_bom(bom_b64: Any, errors: list[str], fails: list[str]) -> int:
    # TODO: 联网核验现货（需要联网，未实现）
    if bom_b64 is None:
        fails.append("[L1] BOM 为空或未导出")
        return 0
    if not isinstance(bom_b64, str):
        errors.append("[L1] BOM 字段类型错误（预期为 base64 字符串或 null）")
        return 0
    if not bom_b64.strip():
        fails.append("[L1] BOM 为空或未导出")
        return 0

    try:
        raw_bytes = base64.b64decode(bom_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        errors.append(f"[L1] BOM base64 解码失败：{exc}")
        return 0

    if not raw_bytes:
        fails.append("[L1] BOM 为空或未导出")
        return 0
    if raw_bytes.startswith(b"\xfe\xff"):
        errors.append("[L1] BOM UTF-16LE 解码失败：检测到不匹配的 UTF-16BE BOM 头")
        return 0

    try:
        text = raw_bytes.decode("utf-16-le")
    except UnicodeDecodeError as exc:
        errors.append(f"[L1] BOM UTF-16LE 解码失败：{exc}")
        return 0

    if text.startswith("\ufeff"):
        text = text[1:]

    reader = csv.reader(io.StringIO(text), delimiter="\t")
    rows = [row for row in reader if row and any(cell.strip() for cell in row)]
    if len(rows) <= 1:
        fails.append("[L1] BOM 为空或未导出")
        return 0

    header = [col.strip() for col in rows[0]]
    data_rows = rows[1:]
    missing_cols = [col for col in REQUIRED_BOM_COLUMNS if col not in header]
    if missing_cols:
        fails.append(f"[L1] BOM 缺少必需列：{'、'.join(missing_cols)}")

    col_index = {col: header.index(col) for col in REQUIRED_BOM_COLUMNS if col in header}
    des_idx = col_index.get("Designator")

    for row_no, row in enumerate(data_rows, start=1):
        des_val = row[des_idx].strip() if (des_idx is not None and des_idx < len(row)) else ""
        row_tag = f"（位号 {des_val}）" if des_val else ""
        for col, idx in col_index.items():
            val = row[idx].strip() if idx < len(row) else ""
            if not val:
                if col == "Supplier Part":
                    fails.append(
                        f"[L1] BOM 第 {row_no} 行{row_tag}缺少立创编号（Supplier Part 为空）"
                    )
                else:
                    fails.append(f"[L1] BOM 第 {row_no} 行{row_tag}列 {col} 为空")

    return len(data_rows)


def judge(raw: dict[str, Any]) -> L1Result:
    """根据采集到的原始结构化结果判定 L1 状态（优先级 ERROR > FAIL > WARN > PASS）。"""
    empty_summary: dict[str, Any] = {
        "lceda_pro_version": None,
        "schematic_pages": 0,
        "schematic_violations": 0,
        "schematic_warnings": 0,
        "pcb_count": 0,
        "pcb_failed": 0,
        "bom_rows": 0,
        "stock_check": "NOT_RUN",
    }
    if not isinstance(raw, dict):
        return L1Result(
            status="ERROR",
            reasons=["[L1] 采集结果格式错误：预期为 JSON 对象"],
            conditionals=[],
            summary=empty_summary,
        )

    errors: list[str] = []
    fails: list[str] = []
    warns: list[str] = []

    missing_keys = [k for k in REQUIRED_RAW_KEYS if k not in raw]
    if missing_keys:
        errors.append(f"[L1] 采集结果缺少必需字段：{'、'.join(missing_keys)}")

    version = raw.get("version")
    if version is not None and not isinstance(version, str):
        errors.append("[L1] 采集结果字段 version 类型错误（预期为字符串或 null）")
        version = None

    raw_errors = raw.get("errors")
    if "errors" in raw:
        if not isinstance(raw_errors, list):
            errors.append("[L1] 采集结果字段 errors 类型错误（预期为列表）")
        else:
            for item in raw_errors:
                errors.append(_prefix(str(item)))

    sch_pages, sch_violations, sch_warnings = (
        _judge_schematics(raw.get("schematics"), errors, fails, warns)
        if "schematics" in raw
        else (0, 0, 0)
    )
    pcb_count, pcb_failed = (
        _judge_pcbs(raw.get("pcbs"), errors, fails) if "pcbs" in raw else (0, 0)
    )

    no_docs = (
        isinstance(raw.get("schematics"), list)
        and isinstance(raw.get("pcbs"), list)
        and len(raw["schematics"]) == 0
        and len(raw["pcbs"]) == 0
    )
    if no_docs:
        errors.append("[L1] 工程中未检测到任何原理图或 PCB，无法判定通过")
        bom_rows = 0
    elif "bom_b64" in raw:
        bom_rows = _judge_bom(raw.get("bom_b64"), errors, fails)
    else:
        bom_rows = 0

    summary = {
        "lceda_pro_version": version,
        "schematic_pages": sch_pages,
        "schematic_violations": sch_violations,
        "schematic_warnings": sch_warnings,
        "pcb_count": pcb_count,
        "pcb_failed": pcb_failed,
        "bom_rows": bom_rows,
        "stock_check": "NOT_RUN",
    }

    if errors:
        return L1Result(
            status="ERROR", reasons=[*errors, *fails], conditionals=[], summary=summary
        )
    if fails:
        return L1Result(status="FAIL", reasons=fails, conditionals=[], summary=summary)
    if warns:
        return L1Result(status="WARN", reasons=[], conditionals=warns, summary=summary)
    return L1Result(status="PASS", reasons=[], conditionals=[], summary=summary)
