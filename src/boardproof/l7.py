"""L7 模型预测台账：让大模型先预测电路工作点，再由 ngspice 仿真裁决。

模型拿到 L2 生成的 SPICE 网表与工况，拿不到仿真结果与断言。每个预测值按 spec ``l7``
段给定的容差与 L2 ``.op`` 结果比对。模型无法由仿真裁决的疑点原样记录、交人工确认。
本层只产出灰区项：模型意见既不能阻断，也不能放行。
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from boardproof import llm
from boardproof.l2 import L2Result

LAYER_NAME = "模型预测台账"
_SPEC_KEYS = ("tolerance_pct", "abs_floor_v", "abs_floor_a")


@dataclass(frozen=True)
class L7Result:
    status: str  # PASS / WARN / ERROR
    conditionals: list[str]
    details: dict[str, Any]


def _load_thresholds(spec_path: Path | None) -> tuple[dict[str, float] | None, str | None]:
    if spec_path is None:
        return None, "缺少验收规格文件"
    try:
        doc = yaml.safe_load(Path(spec_path).read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        return None, f"读取验收规格失败：{exc}"
    section = doc.get("l7") if isinstance(doc, dict) else None
    if not isinstance(section, dict):
        return None, "验收规格缺少 l7 段"
    values: dict[str, float] = {}
    for key in _SPEC_KEYS:
        value = section.get(key)
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            return None, f"验收规格 l7.{key} 必须为非负数"
        values[key] = float(value)
    return values, None


def build_questions(l2_result: L2Result) -> list[dict[str, Any]]:
    """由 L2 工况点生成问题列表；``simulated`` 为裁决值，不进入提示词。"""
    details = l2_result.details
    node_map = details.get("node_map") or {}
    questions: list[dict[str, Any]] = []

    def _add(vin: float, quantity: str, target: str, simulated: float) -> None:
        questions.append(
            {
                "id": f"q{len(questions) + 1}",
                "vin_v": vin,
                "quantity": quantity,
                "target": target,
                "simulated": simulated,
            }
        )

    for point in details.get("points") or []:
        op = point.get("op")
        if not isinstance(op, dict):
            continue
        vin = point["vin_v"]
        supply_net = op["supply"]["net"]
        for net, value in sorted(op["nodes"].items()):
            if net != supply_net and node_map.get(net) != "0":
                _add(vin, "voltage", net, value)
        for designator, element in sorted(op["elements"].items()):
            current = element.get("i", element.get("i_out"))
            # 直流稳态下电容电流恒为 0，不作为问题
            if current is not None and "note" not in element:
                _add(vin, "current", designator, current)
    return questions


def build_prompt(l2_result: L2Result, questions: list[dict[str, Any]]) -> str:
    asked = [
        {k: q[k] for k in ("id", "vin_v", "quantity", "target")} for q in questions
    ]
    return "\n".join(
        [
            "你是电路评审员。下面是由原理图网表生成的 SPICE 元件网表（不含电源与分析语句）。",
            "请只凭推理预测直流工作点，不要运行任何工具。你的预测随后由 ngspice 仿真裁决。",
            "",
            "## SPICE 网表",
            str(l2_result.details.get("netlist") or ""),
            "",
            "## 网络名到 SPICE 节点",
            json.dumps(l2_result.details.get("node_map") or {}, ensure_ascii=False),
            "供电为接在供电网络与节点 0 之间的理想直流电压源，电压为各问题的 vin_v。",
            "电流正方向为「网表中该元件行的第一个节点流向第二个节点」，"
            "例如行 `R1 a b 1000` 的电流为 (V(a) − V(b)) / 1000，若 b 电位更高则为负值。"
            "请逐个元件对照网表行的节点顺序确定符号，不要按直觉的电流方向取正。",
            "",
            "## 问题",
            "voltage 的 target 是网络名，单位 V；current 的 target 是元件位号，单位 A。",
            json.dumps(asked, ensure_ascii=False),
            "",
            "## 输出",
            "只输出一个 JSON 对象，不要输出其他文字：",
            '{"predictions": [{"id": "q1", "value": 0.0}], '
            '"concerns": ["仿真无法验证、需要人工确认的设计疑点"]}',
        ]
    )


def parse_reply(text: str) -> tuple[dict[str, float], list[str]]:
    """从模型回复中取出预测值与疑点；格式不符抛 ValueError。"""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("回复中没有 JSON 对象")
    data = json.loads(text[start : end + 1])
    predictions = data.get("predictions") if isinstance(data, dict) else None
    if not isinstance(predictions, list):
        raise ValueError("回复缺少 predictions 数组")
    values: dict[str, float] = {}
    for item in predictions:
        if not isinstance(item, dict):
            continue
        value = item.get("value")
        if type(value) in (int, float) and math.isfinite(value):
            values[str(item.get("id"))] = float(value)
    raw_concerns = data.get("concerns")
    concerns = (
        [str(c).strip() for c in raw_concerns if str(c).strip()]
        if isinstance(raw_concerns, list)
        else []
    )
    return values, concerns


def _allowed(question: dict[str, Any], limits: dict[str, float]) -> float:
    floor = limits["abs_floor_v" if question["quantity"] == "voltage" else "abs_floor_a"]
    return max(floor, abs(question["simulated"]) * limits["tolerance_pct"] / 100.0)


def _verdict(question: dict[str, Any], value: float | None, limits: dict[str, float]) -> str:
    """数值相符记 MATCH，电流数值相符但方向相反记 SIGN_FLIP，其余按不符或未作答。"""
    if value is None:
        return "NO_ANSWER"
    simulated = question["simulated"]
    allowed = _allowed(question, limits)
    if abs(value - simulated) <= allowed:
        return "MATCH"
    if question["quantity"] == "current" and abs(value + simulated) <= allowed:
        return "SIGN_FLIP"
    return "MISMATCH"


def _consensus(verdicts: list[str]) -> str:
    answered = [v for v in verdicts if v != "NO_ANSWER"]
    if not answered:
        return "NO_ANSWER"
    if all(v == "MATCH" for v in answered):
        return "ALL_MATCH"
    if all(v == "MISMATCH" for v in answered):
        return "ALL_WRONG"
    return "SPLIT"


def _error(message: str) -> L7Result:
    return L7Result(
        "ERROR",
        [f"[L7] 未能完成模型评审：{message}"],
        {"reasons": [message], "models": [], "questions": []},
    )


def run(
    l2_result: L2Result,
    spec_path: Path | None,
    model_specs: list[str],
    ask: Callable[[str, str], llm.Reply] = llm.ask,
) -> L7Result:
    """向每个模型提问并用 L2 结果裁决；任何失败都只记为灰区项。"""
    if not model_specs:
        return _error("未指定模型（写法为 通道:模型名）")
    limits, limit_error = _load_thresholds(spec_path)
    if limits is None:
        return _error(str(limit_error))
    questions = build_questions(l2_result)
    if not questions:
        return _error("L2 没有可用于裁决的仿真工作点")
    prompt = build_prompt(l2_result, questions)

    models: list[dict[str, Any]] = []
    conditionals: list[str] = []
    answers: dict[str, dict[str, dict[str, Any]]] = {q["id"]: {} for q in questions}

    for label in model_specs:
        record: dict[str, Any] = {"model": label}
        models.append(record)
        try:
            reply = ask(label, prompt)
            record.update(
                reported_model=reply.reported_model,
                endpoint=reply.endpoint,
                reply=reply.text,
                reply_sha256=hashlib.sha256(reply.text.encode("utf-8")).hexdigest(),
            )
            values, concerns = parse_reply(reply.text)
        except (llm.ModelError, ValueError) as exc:
            record.update(status="FAILED", error=str(exc))
            conditionals.append(f"[L7] {label} 调用或解析失败：{exc}")
            continue

        counts = {"MATCH": 0, "SIGN_FLIP": 0, "MISMATCH": 0, "NO_ANSWER": 0}
        for q in questions:
            value = values.get(q["id"])
            verdict = _verdict(q, value, limits)
            counts[verdict] += 1
            answers[q["id"]][label] = {"value": value, "verdict": verdict}
        record.update(
            status="ANSWERED",
            matched=counts["MATCH"],
            sign_flipped=counts["SIGN_FLIP"],
            mismatched=counts["MISMATCH"],
            unanswered=counts["NO_ANSWER"],
            concerns=concerns,
        )
        if counts["SIGN_FLIP"]:
            conditionals.append(
                f"[L7] {label}：{counts['SIGN_FLIP']}/{len(questions)} 项数值相符但电流方向相反"
            )
        wrong = counts["MISMATCH"] + counts["NO_ANSWER"]
        if wrong:
            conditionals.append(
                f"[L7] {label}：{wrong}/{len(questions)} 项预测与仿真不符或未作答，见台账"
            )
        if concerns:
            conditionals.append(
                f"[L7] {label} 提出 {len(concerns)} 条仿真未裁决的疑点，需人工确认"
            )

    for q in questions:
        q["answers"] = answers[q["id"]]
        q["consensus"] = _consensus([a["verdict"] for a in q["answers"].values()])

    if not any(m["status"] == "ANSWERED" for m in models):
        status = "ERROR"
    else:
        status = "WARN" if conditionals else "PASS"
    summary = "；".join(
        f"{m['model']} {m['matched']}/{len(questions)} 相符"
        if m["status"] == "ANSWERED"
        else f"{m['model']} 失败"
        for m in models
    )
    return L7Result(
        status,
        conditionals,
        {
            "reasons": [],
            "note": summary,
            "thresholds": limits,
            "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            "models": models,
            "questions": questions,
        },
    )


def render_markdown(result: L7Result) -> str:
    """渲染台账 Markdown。"""
    models = result.details.get("models") or []
    labels = [m["model"] for m in models]
    lines = ["# 模型预测台账（L7）", "", f"- 层状态：`{result.status}`"]
    for m in models:
        if m["status"] == "ANSWERED":
            lines.append(
                f"- `{m['model']}`（服务端报告：{m.get('reported_model') or '未提供'}，"
                f"接口：{m.get('endpoint') or '未知'}）：相符 {m['matched']}，"
                f"方向相反 {m.get('sign_flipped', 0)}，不符 {m['mismatched']}，"
                f"未答 {m['unanswered']}"
            )
        else:
            lines.append(f"- `{m['model']}`：失败，{m['error']}")
    questions = result.details.get("questions") or []
    if questions:
        lines += ["", "| 工况 Vin | 量 | 对象 | 仿真值 | " + " | ".join(labels) + " | 归类 |"]
        lines.append("| " + " | ".join(["---"] * (len(labels) + 5)) + " |")
        for q in questions:
            cells = []
            for label in labels:
                answer = q["answers"].get(label)
                if answer is None or answer["value"] is None:
                    cells.append("—")
                else:
                    mark = {"MATCH": "✅", "SIGN_FLIP": "↔", "MISMATCH": "❌"}[answer["verdict"]]
                    cells.append(f"{mark} {answer['value']:.4g}")
            lines.append(
                f"| {q['vin_v']} | {q['quantity']} | {q['target']} | {q['simulated']:.4g} | "
                + " | ".join(cells)
                + f" | {q['consensus']} |"
            )
    for m in models:
        if m.get("concerns"):
            lines += ["", f"## {m['model']} 提出的疑点（仿真未裁决）", ""]
            lines += [f"- {' '.join(c.split())}" for c in m["concerns"]]
    for reason in result.details.get("reasons") or []:
        lines += ["", f"- {reason}"]
    return "\n".join(lines) + "\n"
