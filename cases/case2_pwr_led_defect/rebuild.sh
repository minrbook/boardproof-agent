#!/usr/bin/env bash
# [案例2] 说明文字改为案例 2（确定性阻断，同时生成 L1 失败闭合变体 case2_l1_error）
# 用途：在本机通过 lceda-pro 重新生成案例 2（case2_pwr_led_defect）的 .eprj3 工程并复制到输出目录，并生成失败闭合变体 case2_l1_error。
# 用法：rebuild.sh [OUT_DIR]
#       OUT_DIR 默认为 <脚本所在目录>/out
# 环境变量：
#   LCEDA_BIN           lceda-pro 可执行文件名或路径（默认：lceda-pro）
#   LCEDA_PROJECTS_DIR  编辑器默认工程目录（默认：$HOME/LCEDA-Pro/projects）
# 依赖：lceda-pro、python3
# 注意：
#   1. 重建前会删除 "$LCEDA_PROJECTS_DIR/case2_pwr_led_defect" 目录。
#   2. 脚本只关闭自己打开的 lceda-pro 会话，仅在启动前无运行中服务（由本脚本拉起）时才在退出时执行 lceda-pro stop。

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  echo "用法：$0 [OUT_DIR]"
  echo "  OUT_DIR 默认为 $SCRIPT_DIR/out"
  echo "环境变量："
  echo "  LCEDA_BIN           默认 lceda-pro"
  echo "  LCEDA_PROJECTS_DIR  默认 \$HOME/LCEDA-Pro/projects"
  echo "说明："
  echo "  只关闭本脚本自己打开的 lceda-pro 会话；仅当服务由本脚本拉起时才在退出时执行 lceda-pro stop。"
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

# [案例2] 项目名改为 case2_pwr_led_defect
PROJECT_NAME=case2_pwr_led_defect
TARGET="$LCEDA_PROJECTS_DIR/$PROJECT_NAME"
SESSION=""
OPEN_COUNT=0
SERVER_PREEXISTING=1
OWN_SESSIONS=()
CLOSED_SESSIONS=()

is_session_closed() {
  local target="$1"
  local closed_id
  if [[ ${#CLOSED_SESSIONS[@]} -eq 0 ]]; then
    return 1
  fi
  for closed_id in "${CLOSED_SESSIONS[@]}"; do
    if [[ "$closed_id" == "$target" ]]; then
      return 0
    fi
  done
  return 1
}

close_session_by_id() {
  local sid="$1"
  if [[ -z "$sid" ]]; then
    return 0
  fi
  if is_session_closed "$sid"; then
    return 0
  fi
  "$LCEDA_BIN" session close --session "$sid" --destroy >/dev/null 2>&1 || true
  CLOSED_SESSIONS+=("$sid")
}

close_session() {
  if [[ -n "${SESSION:-}" ]]; then
    local sid="$SESSION"
    SESSION=""
    close_session_by_id "$sid"
  fi
}

check_preexisting_server() {
  local doctor_stdout="$OUT_DIR/logs/doctor_before.stdout.log"
  local doctor_stderr="$OUT_DIR/logs/doctor_before.stderr.log"
  local rc=0
  "$LCEDA_BIN" doctor >"$doctor_stdout" 2>"$doctor_stderr" || rc=$?

  local state=""
  local parse_rc=0
  state="$(python3 - "$doctor_stdout" <<'PY'
import json
import sys

path = sys.argv[1]
connected = None
with open(path, "r", encoding="utf-8", errors="replace") as f:
    lines = [line for line in f if line.startswith("{")]

for line in reversed(lines):
    try:
        obj = json.loads(line)
    except Exception:
        continue
    if isinstance(obj, dict) and obj.get("ok") is not False:
        val = obj.get("value")
        if isinstance(val, dict) and isinstance(val.get("connected"), bool):
            connected = val["connected"]
            break

if connected is True:
    print("running")
elif connected is False:
    print("stopped")
else:
    print("unknown")
PY
)" || parse_rc=$?

  if [[ $parse_rc -ne 0 ]]; then
    state="unknown"
  fi

  if [[ "$state" == "stopped" ]]; then
    SERVER_PREEXISTING=0
    echo "启动前检查：lceda-pro 服务未运行（退出时将停止本脚本启动的服务）。"
  elif [[ "$state" == "running" ]]; then
    SERVER_PREEXISTING=1
    echo "启动前检查：lceda-pro 服务已在运行（退出时保留不停止）。"
  else
    SERVER_PREEXISTING=1
    echo "启动前检查：无法从 lceda-pro doctor 判断服务状态（退出码 ${rc}，无有效 JSON），保守视为已在运行（退出时不停止服务）。"
  fi
}

capture_sessions() {
  local out_json="$1"
  local raw_stdout="${out_json%.json}.stdout.log"
  local raw_stderr="${out_json%.json}.stderr.log"
  local rc=0

  "$LCEDA_BIN" session list >"$raw_stdout" 2>"$raw_stderr" || rc=$?

  python3 - "$raw_stdout" "$out_json" "$rc" <<'PY' || true
import json
import sys

stdout_path, out_json, rc_str = sys.argv[1:4]
rc = int(rc_str)

chosen = None
try:
    with open(stdout_path, "r", encoding="utf-8", errors="replace") as f:
        lines = [line for line in f if line.startswith("{")]
    for line in reversed(lines):
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if isinstance(obj, dict) and ("value" in obj or "ok" in obj):
            chosen = obj
            break
    if chosen is None:
        for line in reversed(lines):
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if isinstance(obj, dict):
                chosen = obj
                break
except Exception:
    chosen = None

if chosen is None:
    chosen = {
        "ok": False,
        "value": [],
        "error": {"code": "NO_JSON", "message": f"session list 未返回 JSON（退出码 {rc}）"},
    }

with open(out_json, "w", encoding="utf-8") as out:
    json.dump(chosen, out, ensure_ascii=False, indent=2)
    out.write("\n")
PY
}

report_session_diff() {
  local before_json="$1"
  local after_json="$2"

  python3 - "$before_json" "$after_json" <<'PY' || true
import json
import sys

before_path, after_path = sys.argv[1:3]


def load_session_ids(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    val = data.get("value")
    if isinstance(val, list):
        ids = set()
        for item in val:
            if isinstance(item, dict) and item.get("sessionId"):
                ids.add(str(item["sessionId"]))
        return ids
    if data.get("ok") is False:
        return set()
    return None


before_ids = load_session_ids(before_path)
after_ids = load_session_ids(after_path)

if before_ids is None:
    print("会话核对：无法解析启动前会话快照（sessions_before.json）。")
elif not before_ids:
    print("会话核对：启动前无已有会话。")
elif after_ids is None:
    print(
        f"会话核对：无法解析退出后会话快照（sessions_after.json），"
        f"未能确认启动前 {len(before_ids)} 个会话是否仍在。"
    )
else:
    missing = sorted(before_ids - after_ids)
    if not missing:
        print(f"会话核对：启动前已有会话（{len(before_ids)} 个）全部仍在。")
    else:
        print(
            f"会话核对：启动前已有会话缺失 {len(missing)}/{len(before_ids)} 个，"
            f"缺失 sessionId：{', '.join(missing)}"
        )
PY
}

cleanup() {
  SESSION=""
  if [[ ${#OWN_SESSIONS[@]} -gt 0 ]]; then
    local sid
    for sid in "${OWN_SESSIONS[@]}"; do
      close_session_by_id "$sid"
    done
  fi

  if [[ "${SERVER_PREEXISTING:-1}" -eq 0 ]]; then
    "$LCEDA_BIN" stop >/dev/null 2>&1 || true
  else
    echo "服务在脚本启动前已在运行，保留不停止"
  fi

  if [[ -d "${OUT_DIR:-}/logs" ]]; then
    capture_sessions "$OUT_DIR/logs/sessions_after.json"
    report_session_diff "$OUT_DIR/logs/sessions_before.json" "$OUT_DIR/logs/sessions_after.json"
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
  OWN_SESSIONS+=("$sid")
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
    comp_count = len(components) if isinstance(components, (list, dict)) else "未知"  # 01 返回以位号为键的字典，同时兼容 list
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

mkdir -p "$OUT_DIR/logs"

check_preexisting_server
capture_sessions "$OUT_DIR/logs/sessions_before.json"

trap cleanup EXIT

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

# [案例2] 生成 L1 失败闭合变体：人为破坏工程文件结构，用于验证 L1 失败闭合
L1_ERROR_NAME=case2_l1_error
L1_ERROR_DIR="$OUT_DIR/$L1_ERROR_NAME"
rm -rf -- "$L1_ERROR_DIR"
cp -r -- "$OUT_DIR/$PROJECT_NAME" "$L1_ERROR_DIR"
mv -- "$L1_ERROR_DIR/$PROJECT_NAME.eprj3" "$L1_ERROR_DIR/$L1_ERROR_NAME.eprj3"
python3 - "$L1_ERROR_DIR/$L1_ERROR_NAME.eprj3" <<'PY'
# 人为破坏工程文件结构，用于验证 L1 失败闭合
import os
import sys

path = sys.argv[1]
orig_size = os.path.getsize(path)
if orig_size <= 0:
    print(f"错误：工程文件为空，无法截断：{path}", file=sys.stderr)
    sys.exit(1)
half_size = orig_size // 2
with open(path, "r+b") as f:
    f.truncate(half_size)
print(f"[case2_l1_error] 人为破坏工程文件结构，用于验证 L1 失败闭合：{path}（{orig_size} -> {half_size} 字节）")
PY

# [案例2] 打印两个变体的 verify 命令
echo "重建工程路径：$OUT_DIR/$PROJECT_NAME"
echo "失败闭合变体路径：$L1_ERROR_DIR"
echo "下一步命令："
echo "  boardproof verify \"$OUT_DIR/$PROJECT_NAME\" --out \"$OUT_DIR/evidence\" --spec \"$SCRIPT_DIR/acceptance_spec.yaml\""
echo "  boardproof verify \"$L1_ERROR_DIR\" --out \"$OUT_DIR/evidence_l1_error\" --spec \"$SCRIPT_DIR/acceptance_spec.yaml\""
