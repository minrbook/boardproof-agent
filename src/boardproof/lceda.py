"""lceda-pro CLI 适配层：负责子进程调用、JSON 信封解析、采集与清理（仅停自己拉起的服务）。"""

from collections.abc import Sequence
import json
from pathlib import Path
import subprocess
import tempfile
from typing import Any

from boardproof.layers import is_layer_id

LCEDA_BIN = "lceda-pro"
OPEN_TIMEOUT_S = 60.0
INVOKE_TIMEOUT_MS = 180_000
INVOKE_PROC_TIMEOUT_S = 210.0
CLEANUP_TIMEOUT_S = 30.0


class LcedaError(RuntimeError):
    """lceda-pro 调用或响应解析失败。"""


# 在 lceda-pro invoke 的 async 函数体中执行：
# 一次调用完成版本读取、工程树轮询、全部原理图页 ERC/DRC、BOM 导出、.enet 网表导出、全部 PCB DRC 与 PCB 几何采集。
# L1 相关步骤失败记入 result.errors；网表导出失败单独记入 result.enet_errors，几何采集失败单独记入 result.geometry_errors，均不影响 L1 判定。
COLLECT_JS = """
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const toBase64 = (bytes) => {
  let binary = '';
  const chunkSize = 0x8000;
  for (let i = 0; i < bytes.length; i += chunkSize) {
    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunkSize));
  }
  if (typeof btoa === 'function') {
    return btoa(binary);
  }
  return Buffer.from(bytes).toString('base64');
};

const result = {
  version: null,
  schematics: [],
  pcbs: [],
  pcb_geometry: [],
  geometry_errors: [],
  bom_b64: null,
  enet: null,
  enet_errors: [],
  errors: [],
};

// 1. 获取编辑器版本
try {
  const ver = await eda.sys_Environment.getEditorCurrentVersion();
  result.version = ver != null ? String(ver) : null;
} catch (e) {
  result.errors.push(`获取编辑器版本失败：${String(e)}`);
}

// 2. 轮询工程树，等待原理图或 PCB 列表就绪（每 500ms 一次，最多 30 次）
let schs = [];
let pcbs = [];
for (let i = 0; i < 30; i++) {
  try {
    await eda.dmt_Project.waitForReady();
  } catch (e) {
    // waitForReady 偶发失败时继续轮询工程树
  }
  try {
    const s = await eda.dmt_Schematic.getAllSchematicsInfo();
    schs = Array.isArray(s) ? s : [];
  } catch (e) {
    schs = [];
  }
  try {
    const p = await eda.dmt_Pcb.getAllPcbsInfo();
    pcbs = Array.isArray(p) ? p : [];
  } catch (e) {
    pcbs = [];
  }
  if (schs.length > 0 || pcbs.length > 0) {
    break;
  }
  await sleep(500);
}

if (schs.length === 0 && pcbs.length === 0) {
  result.errors.push('工程树加载超时，未发现任何原理图或 PCB');
  return result;
}

// 3. 逐页检查原理图 ERC/DRC
for (const sch of schs) {
  const schName = sch && sch.name != null ? String(sch.name) : '未命名原理图';
  const pages = sch && Array.isArray(sch.page) ? sch.page : [];
  if (pages.length === 0) {
    result.errors.push(`原理图「${schName}」缺少图页信息`);
    continue;
  }
  for (const pg of pages) {
    const pageName = pg && pg.name != null ? String(pg.name) : '未命名图页';
    try {
      if (!pg || !pg.uuid) {
        result.errors.push(`原理图「${schName}/${pageName}」缺少 uuid`);
        continue;
      }
      await eda.dmt_EditorControl.openDocument(pg.uuid);
      await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
      const rawViolations = await eda.sch_Drc.check(true, false, true);
      if (!Array.isArray(rawViolations)) {
        result.errors.push(`原理图「${schName}/${pageName}」DRC 返回非数组结果`);
        continue;
      }
      const violations = rawViolations.map((v) => ({
        rule: v && v.rule != null ? String(v.rule) : '未知规则',
        type: v && v.type != null ? String(v.type) : 'unknown',
      }));
      result.schematics.push({
        name: schName,
        page: pageName,
        violations,
      });
    } catch (e) {
      result.errors.push(`原理图「${schName}/${pageName}」DRC 执行失败：${String(e)}`);
    }
  }
}

// 4. 导出原理图 BOM（UTF-16LE + TAB 分隔 CSV，转 base64 回传）
try {
  const bomFile = await eda.sch_ManufactureData.getBomFile('bom', 'csv');
  if (bomFile) {
    const buf = await bomFile.arrayBuffer();
    result.bom_b64 = toBase64(new Uint8Array(buf));
  } else {
    result.bom_b64 = null;
  }
} catch (e) {
  result.errors.push(`导出 BOM 失败：${String(e)}`);
}

// 4.5 导出原理图 JLCEDA 网表（.enet JSON 文本，供 L2 仿真；失败不写入 result.errors）
try {
  const netlistFile = await eda.sch_ManufactureData.getNetlistFile('netlist', 'JLCEDA');
  if (netlistFile) {
    result.enet = await netlistFile.text();
  } else {
    result.enet_errors.push('导出网表失败：getNetlistFile 返回空对象');
  }
} catch (e) {
  result.enet_errors.push(`导出网表失败：${String(e)}`);
}

// 5. 逐板检查 PCB DRC 并采集 PCB 几何图元
for (const pcb of pcbs) {
  const pcbName = pcb && pcb.name != null ? String(pcb.name) : '未命名PCB';
  if (!pcb || !pcb.uuid) {
    result.errors.push(`PCB「${pcbName}」缺少 uuid`);
    result.geometry_errors.push(`PCB「${pcbName}」缺少 uuid，无法采集几何`);
    continue;
  }
  try {
    await eda.dmt_EditorControl.openDocument(pcb.uuid);
  } catch (e) {
    const code = e && e.code ? `[${e.code}] ` : '';
    result.errors.push(`PCB「${pcbName}」DRC 执行失败：${code}${String(e)}`);
    result.geometry_errors.push(`PCB「${pcbName}」打开文档失败，无法采集几何：${code}${String(e)}`);
    continue;
  }

  try {
    const report = await eda.pcb_Drc.checkDetailed({ includeGroups: false });
    if (!report || typeof report !== 'object') {
      result.errors.push(`PCB「${pcbName}」DRC 返回无效结果`);
    } else if (!Array.isArray(report.violations)) {
      result.errors.push(`PCB「${pcbName}」DRC 缺少有效的 violations 列表`);
    } else {
      const violations = report.violations.map((v) => ({
        ruleName: v && v.ruleName != null ? String(v.ruleName) : '',
        errorType: v && v.errorType != null ? String(v.errorType) : '',
        explanation: v && v.explanation != null ? String(v.explanation) : '',
      }));
      result.pcbs.push({
        name: pcbName,
        state: report.state != null ? String(report.state) : null,
        totalCount: typeof report.totalCount === 'number' ? report.totalCount : null,
        failedItems: typeof report.failedItems === 'number' ? report.failedItems : null,
        violations,
      });
    }
  } catch (e) {
    const code = e && e.code ? `[${e.code}] ` : '';
    result.errors.push(`PCB「${pcbName}」DRC 执行失败：${code}${String(e)}`);
  }

  // 采集当前 PCB 图元几何（供 L4；每个 getAll 独立 try/catch，失败不写入 result.errors）
  const geom = {
    name: pcbName,
    uuid: String(pcb.uuid),
    pads: [],
    lines: [],
    vias: [],
    arcs: [],
    polylines: [],
    fills: [],
    pours: [],
    poureds: [],
    regions: [],
  };
  const geomGetters = [
    ['pads', () => eda.pcb_PrimitivePad.getAll()],
    ['lines', () => eda.pcb_PrimitiveLine.getAll()],
    ['vias', () => eda.pcb_PrimitiveVia.getAll()],
    ['arcs', () => eda.pcb_PrimitiveArc.getAll()],
    ['polylines', () => eda.pcb_PrimitivePolyline.getAll()],
    ['fills', () => eda.pcb_PrimitiveFill.getAll()],
    ['pours', () => eda.pcb_PrimitivePour.getAll()],
    ['poureds', () => eda.pcb_PrimitivePoured.getAll()],
    ['regions', () => eda.pcb_PrimitiveRegion.getAll()],
  ];
  for (const [key, getter] of geomGetters) {
    try {
      const rawItems = await getter();
      if (!Array.isArray(rawItems)) {
        result.geometry_errors.push(`PCB「${pcbName}」采集 ${key} 返回非数组结果`);
      } else {
        geom[key] = JSON.parse(JSON.stringify(rawItems));
      }
    } catch (e) {
      result.geometry_errors.push(`PCB「${pcbName}」采集 ${key} 失败：${String(e)}`);
    }
  }
  result.pcb_geometry.push(geom);
}

return result;
""".strip()


def parse_json_envelope(text: str) -> dict[str, Any] | None:
    """逐行查找以 `{` 开头且可解析为 JSON 对象的行，优先返回含 `ok` 字段的信封。"""
    fallback: dict[str, Any] | None = None
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("{"):
            continue
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            if "ok" in parsed:
                return parsed
            if fallback is None:
                fallback = parsed
    return fallback


def _format_envelope_error(envelope: dict[str, Any]) -> str:
    err = envelope.get("error")
    if isinstance(err, dict):
        code = err.get("code")
        msg = err.get("message")
        if code and msg:
            return f"{code}: {msg}"
        if msg:
            return str(msg)
        if code:
            return str(code)
    if err is not None:
        return str(err)
    return "响应未返回 ok: true"


def _resolve_open_target(project_root_path: Path) -> Path:
    """确定传给 `lceda-pro open --path` 的工程文件路径。"""
    target = Path(project_root_path)
    if target.is_file():
        return target
    if target.is_dir():
        matches = sorted(
            p for p in target.iterdir() if p.is_file() and p.suffix.lower() == ".eprj3"
        )
        if len(matches) == 1:
            return matches[0]
        if not matches:
            raise LcedaError(f"目录内未找到 .eprj3 工程文件：{target}")
        raise LcedaError(f"目录内找到多个 .eprj3 工程文件：{target}")
    raise LcedaError(f"工程路径不存在或类型不支持：{target}")


def run_json(args: Sequence[str], timeout: float = 120.0) -> dict[str, Any]:
    """调用 lceda-pro 并解析 stdout 中的 JSON 信封；超时或找不到信封时抛出 LcedaError。"""
    cmd = list(args) if (args and args[0] == LCEDA_BIN) else [LCEDA_BIN, *args]
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise LcedaError(f"lceda-pro 命令超时（{timeout}s）：{' '.join(cmd)}") from exc
    except OSError as exc:
        raise LcedaError(f"lceda-pro 执行失败：{exc}") from exc

    envelope = parse_json_envelope(proc.stdout)
    if envelope is None:
        detail = (proc.stderr or proc.stdout).strip()
        snippet = f"，输出摘要：{detail[:200]}" if detail else ""
        raise LcedaError(
            f"lceda-pro 输出未找到有效 JSON 信封（退出码 {proc.returncode}）{snippet}"
        )
    return envelope


_REQUIRED_LAYER_PRIMITIVE_KEYS: tuple[str, ...] = (
    "pads",
    "lines",
    "arcs",
    "polylines",
    "fills",
    "pours",
    "poureds",
)


def _validate_pcb_geometry_layers(raw: dict[str, Any]) -> None:
    """在采集入口 Python 侧校验 pcb_geometry 中所有图元层号必须为正整数 int（不做类型转换）。"""
    pcb_geometry = raw.get("pcb_geometry")
    if not isinstance(pcb_geometry, list):
        return

    geom_errors = raw.get("geometry_errors")
    if not isinstance(geom_errors, list):
        geom_errors = []
        raw["geometry_errors"] = geom_errors

    for pcb_idx, pcb in enumerate(pcb_geometry):
        if not isinstance(pcb, dict):
            continue
        pcb_name = str(pcb.get("name") or f"PCB#{pcb_idx + 1}")

        for prim_key in _REQUIRED_LAYER_PRIMITIVE_KEYS:
            items = pcb.get(prim_key)
            if not isinstance(items, list):
                continue
            for idx, item in enumerate(items):
                if not isinstance(item, dict):
                    continue
                layer = item.get("layer")
                if not is_layer_id(layer):
                    geom_errors.append(
                        f"PCB「{pcb_name}」{prim_key}[{idx}] 的 layer 必须为正整数 int：{layer!r}"
                    )

        vias = pcb.get("vias")
        if isinstance(vias, list):
            for idx, via in enumerate(vias):
                if not isinstance(via, dict):
                    continue
                for layer_key in ("layer", "startLayer", "endLayer"):
                    if layer_key in via and via[layer_key] is not None:
                        lval = via[layer_key]
                        if not is_layer_id(lval):
                            geom_errors.append(
                                f"PCB「{pcb_name}」vias[{idx}] 的 {layer_key} 必须为正整数 int：{lval!r}"
                            )

        regions = pcb.get("regions")
        if isinstance(regions, list):
            for idx, reg in enumerate(regions):
                if not isinstance(reg, dict):
                    continue
                if "layer" in reg and reg["layer"] is not None:
                    lval = reg["layer"]
                    if not is_layer_id(lval):
                        geom_errors.append(
                            f"PCB「{pcb_name}」regions[{idx}] 的 layer 必须为正整数 int：{lval!r}"
                        )


def collect(project_root_path: Path) -> dict[str, Any]:
    """打开工程、执行一次采集脚本，并在 finally 中关闭本次会话；仅当服务由本次采集拉起时才停止服务。"""
    raw: dict[str, Any] = {
        "version": None,
        "schematics": [],
        "pcbs": [],
        "pcb_geometry": [],
        "geometry_errors": [],
        "bom_b64": None,
        "enet": None,
        "enet_errors": [],
        "errors": [],
    }

    # 在 open 前检查服务是否已在运行；探测失败或缺少有效 value 时保守视为已运行，避免误停外部服务。
    server_preexisting = True
    try:
        doctor_resp = run_json(["doctor"], timeout=CLEANUP_TIMEOUT_S)
        doctor_val = doctor_resp.get("value")
        if doctor_resp.get("ok") is True and isinstance(doctor_val, dict):
            if doctor_val.get("connected") is False:
                server_preexisting = False
            elif doctor_val.get("connected") is True:
                server_preexisting = True
    except LcedaError:
        server_preexisting = True

    cleanup: dict[str, Any] = {
        "server_preexisting": server_preexisting,
        "session_close": "未执行（未建立会话）",
        "stop": "未执行",
    }
    session_id: str | None = None
    code_file: Path | None = None

    try:
        open_target = _resolve_open_target(project_root_path)
        open_resp = run_json(
            ["open", "--path", str(open_target), "--headless", "true"],
            timeout=OPEN_TIMEOUT_S,
        )
        if open_resp.get("ok") is not True:
            raw["errors"].append(f"打开工程失败：{_format_envelope_error(open_resp)}")
        else:
            open_val = open_resp.get("value")
            if (
                not isinstance(open_val, dict)
                or not isinstance(open_val.get("sessionId"), str)
                or not open_val["sessionId"]
            ):
                raw["errors"].append("打开工程失败：响应缺少有效的 value.sessionId")
            else:
                session_id = open_val["sessionId"]
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    suffix=".js",
                    prefix="boardproof_l1_",
                    encoding="utf-8",
                    delete=False,
                ) as fp:
                    fp.write(COLLECT_JS)
                    code_file = Path(fp.name)

                invoke_resp = run_json(
                    [
                        "invoke",
                        "--session",
                        session_id,
                        "--timeout",
                        str(INVOKE_TIMEOUT_MS),
                        "--code-file",
                        str(code_file),
                    ],
                    timeout=INVOKE_PROC_TIMEOUT_S,
                )
                if invoke_resp.get("ok") is not True:
                    raw["errors"].append(
                        f"执行采集脚本失败：{_format_envelope_error(invoke_resp)}"
                    )
                else:
                    invoke_val = invoke_resp.get("value")
                    if isinstance(invoke_val, dict):
                        raw = invoke_val
                        _validate_pcb_geometry_layers(raw)
                    else:
                        raw["errors"].append("执行采集脚本失败：返回值 value 不是 JSON 对象")
    except LcedaError as exc:
        raw["errors"].append(str(exc))
    finally:
        if code_file is not None:
            code_file.unlink(missing_ok=True)
        if session_id is not None:
            try:
                close_resp = run_json(
                    ["session", "close", "--session", session_id, "--destroy"],
                    timeout=CLEANUP_TIMEOUT_S,
                )
                if close_resp.get("ok") is True:
                    cleanup["session_close"] = "ok"
                else:
                    cleanup["session_close"] = (
                        f"关闭会话失败：{_format_envelope_error(close_resp)}"
                    )
            except LcedaError as exc:
                cleanup["session_close"] = f"关闭会话失败：{exc}"
        if server_preexisting:
            cleanup["stop"] = "跳过：服务在采集前已在运行"
        else:
            try:
                stop_resp = run_json(["stop"], timeout=CLEANUP_TIMEOUT_S)
                if stop_resp.get("ok") is True:
                    cleanup["stop"] = "ok"
                else:
                    cleanup["stop"] = (
                        f"停止 lceda-pro 失败：{_format_envelope_error(stop_resp)}"
                    )
            except LcedaError as exc:
                cleanup["stop"] = f"停止 lceda-pro 失败：{exc}"

    return {"raw": raw, "cleanup": cleanup}
