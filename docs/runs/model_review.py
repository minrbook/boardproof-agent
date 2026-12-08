"""Generate the contest prompts or score saved model replies with BoardProof L7."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from pathlib import Path

from boardproof import l2, l7, llm

ROOT = Path(__file__).resolve().parents[2]
CASES = {"case1": "case1_pwr_led", "case3": "case3_relay_isolation"}
VERDICTS = ("matched", "sign_flipped", "mismatched", "unanswered")


def review_saved(case: str, ledger_path: Path | None, reply_path: Path | None, model: str | None) -> int:
    stem = CASES[case]
    netlist = (ROOT / "examples" / "netlists" / f"{stem}.enet").read_text(encoding="utf-8")
    spec = (ROOT / "cases" / stem / "acceptance_spec.yaml").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="boardproof-model-review-") as directory:
        spec_path = Path(directory) / "acceptance_spec.yaml"
        spec_path.write_bytes(spec.encode("utf-8"))
        simulation = l2.run(netlist, spec_path)
        questions = l7.build_questions(simulation)
        if simulation.status != "PASS" or len(questions) != 15:
            raise ValueError(
                f"{case} 仿真应为 PASS 并生成 15 道题，实际为 "
                f"{simulation.status} / {len(questions)}。{simulation.reasons}"
            )

        prompt = l7.build_prompt(simulation, questions)
        if ledger_path is None and reply_path is None:
            sys.stdout.buffer.write(prompt.encode("utf-8"))
            return 0

        if ledger_path is not None:
            saved = json.loads(ledger_path.read_text(encoding="utf-8"))
            hashes = {"netlist_sha256": netlist, "spec_sha256": spec, "prompt_sha256": prompt}
            for field, value in hashes.items():
                # Live verify hashes the YAML file bytes. The archived fixtures also
                # include the canonical LF representation used by this replay tool.
                variants = (value, value.replace("\n", "\r\n")) if field == "spec_sha256" else (value,)
                if saved[field] not in {hashlib.sha256(item.encode("utf-8")).hexdigest() for item in variants}:
                    raise ValueError(f"{ledger_path} 的 {field} 与本次计算不一致")
            records = {row["model"]: row for row in saved["models"]}
            for label, record in records.items():
                if "reply_sha256" in record:
                    digest = hashlib.sha256(record["reply"].encode("utf-8")).hexdigest()
                    if digest != record["reply_sha256"]:
                        raise ValueError(f"{label} 的回复哈希不一致")
        elif reply_path is not None and model is not None:
            records = {model: {"reply": reply_path.read_text(encoding="utf-8")}}
        else:
            raise ValueError("--reply 和 --model 必须一起指定")

        def ask(label: str, current_prompt: str) -> llm.Reply:
            if current_prompt != prompt:
                raise ValueError("送评分的提示词与本次生成的提示词不一致")
            record = records[label]
            if record.get("status") == "FAILED":
                raise llm.ModelError(record["error"])
            return llm.Reply(record["reply"], record.get("reported_model"), record.get("endpoint"))

        result = l7.run(simulation, spec_path, list(records), ask=ask)
        if ledger_path is not None:
            for row in result.details["models"]:
                stored = records[row["model"]]
                fields = ("status", *VERDICTS)
                if any(row.get(field) != stored.get(field) for field in fields):
                    raise ValueError(f"{row['model']} 的复算状态或计数与台账不一致")
            for actual, original in zip(result.details["questions"], saved["questions"], strict=True):
                if actual["id"] != original["id"] or actual["answers"] != original["answers"]:
                    raise ValueError(f"{case} 第 {actual['id']} 题的复算结果与台账不一致")

        sys.stdout.write(l7.render_markdown(result))
        return 1 if result.status == "ERROR" else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=CASES)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--ledger", type=Path, help="离线复核已有模型台账")
    source.add_argument("--reply", type=Path, help="评分一个 UTF-8 模型原始回复文件")
    parser.add_argument("--model", help="使用 --reply 时填写模型名称或通道:模型")
    args = parser.parse_args()
    if (args.reply is None) != (args.model is None):
        parser.error("--reply 和 --model 必须一起指定")
    try:
        return review_saved(args.case, args.ledger, args.reply, args.model)
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(2, f"模型台账复核失败：{exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
