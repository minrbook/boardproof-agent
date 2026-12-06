#!/usr/bin/env bash
# 用途：在本机通过 lceda-pro 重新生成案例 1（case1_pwr_led）的 .eprj3 工程并复制到输出目录。
# 用法：rebuild.sh [OUT_DIR]
#       OUT_DIR 默认为 <脚本所在目录>/out
# 环境变量：
#   LCEDA_BIN           lceda-pro 可执行文件名或路径（默认：lceda-pro）
#   LCEDA_PROJECTS_DIR  编辑器默认工程目录（默认：$HOME/LCEDA-Pro/projects）
# 依赖：lceda-pro、python3
# 注意：
#   1. 重建前会删除 "$LCEDA_PROJECTS_DIR/case1_pwr_led" 目录。
#   2. 脚本退出时会调用 lceda-pro stop 停止 lceda-pro 服务，会影响本机其他 lceda-pro 会话。

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  echo "用法：$0 [OUT_DIR]"
  echo "  OUT_DIR 默认为 $SCRIPT_DIR/out"
  echo "环境变量："
  echo "  LCEDA_BIN           默认 lceda-pro"
  echo "  LCEDA_PROJECTS_DIR  默认 \$HOME/LCEDA-Pro/projects"
  exit 0
fi

if [[ $# -gt 1 ]]; then
  echo "用法：$0 [OUT_DIR]" >&2
  exit 1
fi

OUT_DIR="${1:-$SCRIPT_DIR/out}"
if [[ -z "$OUT_DIR" || "$OUT_DIR" == "/" || -z "${OUT_DIR//\//}" ]]; then
  echo "错误：OUT_DIR 不能为空或根目录 '/'" >&2
  exit 1
fi

LCEDA_BIN="${LCEDA_BIN:-lceda-pro}"
if [[ -z "${LCEDA_PROJECTS_DIR+x}" ]]; then
  if [[ -z "${HOME:-}" ]]; then
    echo "错误：未设置 LCEDA_PROJECTS_DIR 且 HOME 为空" >&2
    exit 1
  fi
  LCEDA_PROJECTS_DIR="$HOME/LCEDA-Pro/projects"
fi

if [[ -z "$LCEDA_PROJECTS_DIR" || "$LCEDA_PROJECTS_DIR" == "/" || -z "${LCEDA_PROJECTS_DIR//\//}" ]]; then
  echo "错误：LCEDA_PROJECTS_DIR 不能为空或根目录 '/'" >&2
  exit 1
fi

if ! command -v "$LCEDA_BIN" >/dev/null 2>&1; then
  echo "错误：未找到可执行文件：$LCEDA_BIN" >&2
  exit 1
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "错误：未找到依赖 python3" >&2
  exit 1
fi

PROJECT_NAME=case1_pwr_led
TARGET="$LCEDA_PROJECTS_DIR/$PROJECT_NAME"
SESSION=""
OPEN_COUNT=0

cleanup() {
  if [[ -n "${SESSION:-}" ]]; then
    "$LCEDA_BIN" session close --session "$SESSION" --destroy >/dev/null 2>&1 || true
    SESSION=""
  fi
  "$LCEDA_BIN" stop >/dev/null 2>&1 || true
}

close_session() {
  if [[ -n "${SESSION:-}" ]]; then
    local sid="$SESSION"
    SESSION=""
    "$LCEDA_BIN" session close --session "$sid" --destroy >/dev/null 2>&1 || true
  fi
}

open_session() {
  OPEN_COUNT=$((OPEN_COUNT + 1))
  local log_file="$OUT_DIR/logs/open_${OPEN_COUNT}.log"
  local rc=0

  if [[ $# -gt 0 ]]; then
    "$LCEDA_BIN" open "$@" --headless true >"$log_file" 2>&1 || rc=$?
  else
    "$LCEDA_BIN" open --headless true >"$log_file" 2>&1 || rc=$?
  fi

  if [[ $rc -ne 0 ]]; then
    echo "错误：lceda-pro open 失败（退出码 $rc），日志尾部（$log_file）：" >&2
    tail -n 30 "$log_file" >&2 || true
    exit 1
  fi

  local sid=""
  local parse_rc=0
  sid="$(python3 - "$log_file" <<'PY'
import json
import sys

log_path = sys.argv[1]
session_id = ""
with open(log_path, "r", encoding="utf-8", errors="replace") as f:
    for raw in f:
        if not raw.startswith("{"):
            continue
        try:
            obj = json.loads(raw)
        except Exception:
            continue
        if isinstance(obj, dict):
            val = obj.get("value")
            if isinstance(val, dict) and val.get("sessionId"):
                session_id = str(val["sessionId"])
                break

if not session_id:
    sys.exit(1)
print(session_id)
PY
)" || parse_rc=$?

  if [[ $parse_rc -ne 0 || -z "$sid" ]]; then
    echo "错误：未能从 $log_file 解析 value.sessionId，日志尾部：" >&2
    tail -n 30 "$log_file" >&2 || true
    exit 1
  fi

  SESSION="$sid"
}

run_step() {
  local name="$1"
  local js="$2"
  local stdout_log="$OUT_DIR/logs/${name}.stdout.log"
  local stderr_log="$OUT_DIR/logs/${name}.stderr.log"
  local json_out="$OUT_DIR/${name}.json"

  if [[ ! -f "$js" ]]; then
    echo "错误：脚本不存在：$js" >&2
    exit 1
  fi

  local rc=0
  "$LCEDA_BIN" invoke --session "$SESSION" --timeout 300000 --code-file "$js" \
    >"$stdout_log" 2>"$stderr_log" || rc=$?

  python3 - "$name" "$stdout_log" "$json_out" "$rc" <<'PY'
import json
import sys

name, stdout_log, json_out, rc_str = sys.argv[1:5]
rc = int(rc_str)

with open(stdout_log, "r", encoding="utf-8", errors="replace") as f:
    matched = [line for line in f if line.startswith("{")]

if not matched:
    print(f"错误：步骤 {name} 的 stdout 中未找到以 '{{' 开头的 JSON 行（退出码：{rc}）", file=sys.stderr)
    sys.exit(1)

chosen_line = None
data = None
for line in reversed(matched):
    try:
        obj = json.loads(line)
    except Exception:
        continue
    if isinstance(obj, dict) and "ok" in obj:
        chosen_line = line
        data = obj
        break

if chosen_line is None:
    chosen_line = matched[-1]
    with open(json_out, "w", encoding="utf-8") as out:
        out.write(chosen_line)
    try:
        data = json.loads(chosen_line)
    except Exception as exc:
        print(f"错误：步骤 {name} 的 JSON 解析失败：{exc}", file=sys.stderr)
        sys.exit(1)
else:
    with open(json_out, "w", encoding="utf-8") as out:
        out.write(chosen_line)

ok = isinstance(data, dict) and data.get("ok") is True
value = data.get("value") if isinstance(data, dict) else None
errors = value.get("errors") if isinstance(value, dict) else None
err_field = data.get("error") if isinstance(data, dict) else None

if not ok or not isinstance(errors, list) or len(errors) != 0:
    print(f"错误：步骤 {name} 执行失败", file=sys.stderr)
    print(f"  error: {json.dumps(err_field, ensure_ascii=False)}", file=sys.stderr)
    print(f"  value.errors: {json.dumps(errors, ensure_ascii=False)}", file=sys.stderr)
    sys.exit(1)

if rc != 0:
    print(f"错误：步骤 {name} 的 lceda-pro invoke 返回非零退出码：{rc}", file=sys.stderr)
    sys.exit(1)

if name == "01_schematic":
    components = value.get("components")
    comp_count = len(components) if isinstance(components, (list, dict)) else "未知"  # 01 返回以位号为键的字典（执行者修正）
    sch_drc = value.get("schDrc") or []
    drc_count = len(sch_drc) if isinstance(sch_drc, list) else "未知"
    print(f"[{name}] 摘要：器件数={comp_count}，原理图 DRC 条数={drc_count}")
elif name == "02_pcb":
    auto_route = value.get("autoRoute") if isinstance(value.get("autoRoute"), dict) else {}
    pcb_drc = value.get("pcbDrc") if isinstance(value.get("pcbDrc"), dict) else {}
    print(
        f"[{name}] 摘要：autoRoute.state={auto_route.get('state', '未知')}，"
        f"pcbDrc.state={pcb_drc.get('state', '未知')}，"
        f"pcbDrc.totalCount={pcb_drc.get('totalCount', '未知')}"
    )
else:
    print(f"[{name}] 完成")
PY
}

trap cleanup EXIT

mkdir -p "$OUT_DIR/logs"

echo "删除目标工程目录（若存在）：$TARGET"
rm -rf -- "$TARGET"

open_session
run_step 01_schematic "$SCRIPT_DIR/scripts/01_create_schematic.js"
close_session

EPRJ3_FILE="$TARGET/$PROJECT_NAME.eprj3"
if [[ ! -f "$EPRJ3_FILE" ]]; then
  echo "错误：未找到生成的工程文件：$EPRJ3_FILE" >&2
  exit 1
fi

open_session --path "$EPRJ3_FILE"
run_step 02_pcb "$SCRIPT_DIR/scripts/02_pcb.js"
close_session

SRC_REAL="$(cd "$LCEDA_PROJECTS_DIR" && pwd)/$PROJECT_NAME"
DST_REAL="$(cd "$OUT_DIR" && pwd)/$PROJECT_NAME"
if [[ "$SRC_REAL" != "$DST_REAL" ]]; then
  rm -rf -- "$OUT_DIR/$PROJECT_NAME"
  cp -r -- "$TARGET" "$OUT_DIR/$PROJECT_NAME"
fi

echo "重建工程路径：$OUT_DIR/$PROJECT_NAME"
echo "下一步命令："
echo "  boardproof verify \"$OUT_DIR/$PROJECT_NAME\" --out \"$OUT_DIR/evidence\""
