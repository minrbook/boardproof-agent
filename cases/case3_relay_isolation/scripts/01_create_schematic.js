// 01_create_schematic.js - Stage 1 schematic build script for case3_relay_isolation (lceda-pro 4.1.124)
// Executed as an async function body with global `eda`.
//
// 电路说明（自设计，Apache-2.0）：
// 5V 继电器隔离板：线圈由 J1 输入的 5V 供电，由外部开关控制（非控制信号直驱；真实产品
// 一般加驱动管，本案例为聚焦隔离做了简化）。负载侧经 K1 常开触点接 24V DC / 3A 阻性负载。

const result = {
  projectUuid: null,
  projectInfoKeys: [],
  boards: [],
  schematics: [],
  pcbs: [],
  components: {},
  wires: [],
  netflags: [],
  schDrc: null,
  netlistSummary: null,
  bom_text: null,
  steps: [],
  errors: [],
};

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function errToObj(err) {
  if (!err) return { message: String(err) };
  if (typeof err === 'string') return { message: err };
  return {
    name: err.name || 'Error',
    message: err.message || String(err),
    code: err.code !== undefined ? err.code : undefined,
  };
}

function addStep(step, data) {
  result.steps.push(Object.assign({ step }, data || {}));
}

function addError(step, message, details) {
  const entry = { step, message };
  if (details !== undefined) entry.details = details;
  result.errors.push(entry);
}

async function retryAsync(fn, opts) {
  const maxAttempts = (opts && opts.maxAttempts) || 20;
  const delayMs = (opts && opts.delayMs) || 1000;
  const isValid = (opts && opts.isValid) || ((v) => v !== undefined && v !== null);
  let lastError = null;
  let lastValue = undefined;
  for (let attempt = 1; attempt <= maxAttempts; attempt++) {
    try {
      const val = await fn(attempt);
      lastValue = val;
      if (isValid(val)) {
        return { ok: true, value: val, attempts: attempt };
      }
    } catch (e) {
      lastError = errToObj(e);
    }
    if (attempt < maxAttempts) {
      await sleep(delayMs);
    }
  }
  return { ok: false, lastError, lastValue, attempts: maxAttempts };
}

async function waitProjectReady(tag) {
  try {
    if (eda.dmt_Project && typeof eda.dmt_Project.waitForReady === 'function') {
      await eda.dmt_Project.waitForReady();
      addStep('waitForReady', { tag, ok: true });
      return true;
    }
    addStep('waitForReady', { tag, ok: false, note: 'waitForReady not a function' });
    return false;
  } catch (e) {
    const eo = errToObj(e);
    addStep('waitForReady', { tag, ok: false, error: eo });
    addError('waitForReady:' + tag, 'waitForReady failed', eo);
    return false;
  }
}

function getSchematicPages(sch) {
  if (!sch || typeof sch !== 'object') return [];
  if (Array.isArray(sch.page)) return sch.page;
  if (Array.isArray(sch.pages)) return sch.pages;
  return [];
}

async function pollSchematics(tag, extraCheck) {
  const pollRes = await retryAsync(
    async () => {
      const schs = await eda.dmt_Schematic.getAllSchematicsInfo();
      if (!Array.isArray(schs) || schs.length === 0) return null;
      if (extraCheck) {
        const extraOk = await extraCheck(schs);
        if (!extraOk) return null;
      }
      return schs;
    },
    {
      maxAttempts: 30,
      delayMs: 500,
      isValid: (v) => Array.isArray(v) && v.length > 0,
    }
  );
  addStep('pollSchematics', {
    tag,
    ok: pollRes.ok,
    attempts: pollRes.attempts,
    count: Array.isArray(pollRes.value) ? pollRes.value.length : 0,
    lastError: pollRes.lastError || undefined,
  });
  return pollRes.ok ? pollRes.value : [];
}

async function fetchProjectTree(tag) {
  let boards = [];
  let schematics = [];
  let pcbs = [];
  try {
    const b = await eda.dmt_Board.getAllBoardsInfo();
    boards = Array.isArray(b) ? b : [];
  } catch (e) {
    addError('fetchProjectTree:' + tag, 'getAllBoardsInfo failed', errToObj(e));
  }
  try {
    const s = await eda.dmt_Schematic.getAllSchematicsInfo();
    schematics = Array.isArray(s) ? s : [];
  } catch (e) {
    addError('fetchProjectTree:' + tag, 'getAllSchematicsInfo failed', errToObj(e));
  }
  try {
    const p = await eda.dmt_Pcb.getAllPcbsInfo();
    pcbs = Array.isArray(p) ? p : [];
  } catch (e) {
    addError('fetchProjectTree:' + tag, 'getAllPcbsInfo failed', errToObj(e));
  }
  addStep('fetchProjectTree', { tag, boards, schematics, pcbs });
  return { boards, schematics, pcbs };
}

function collectStringValues(obj) {
  const vals = [];
  if (!obj || typeof obj !== 'object') return vals;
  for (const k of Object.keys(obj)) {
    const v = obj[k];
    if (typeof v === 'string' && v) {
      vals.push({ key: k, value: v });
    } else if (v && typeof v === 'object') {
      if (typeof v.uuid === 'string' && v.uuid) vals.push({ key: k + '.uuid', value: v.uuid });
      if (typeof v.name === 'string' && v.name) vals.push({ key: k + '.name', value: v.name });
    }
  }
  return vals;
}

function findLinkedDocs(board, schematics, pcbs) {
  if (!board || typeof board !== 'object') return { schematic: null, pcb: null };
  const entries = collectStringValues(board);
  const allStrings = new Set(entries.map((e) => e.value));

  let matchedSch = schematics.find((s) => s && s.uuid && allStrings.has(s.uuid)) || null;
  if (!matchedSch) {
    const schHints = entries.filter((e) => /sch/i.test(e.key));
    for (const schHint of schHints) {
      matchedSch =
        schematics.find((s) => s && (s.uuid === schHint.value || s.name === schHint.value)) || null;
      if (matchedSch) break;
    }
  }

  let matchedPcb = pcbs.find((p) => p && p.uuid && allStrings.has(p.uuid)) || null;
  if (!matchedPcb) {
    const pcbHints = entries.filter((e) => /pcb/i.test(e.key));
    for (const pcbHint of pcbHints) {
      matchedPcb =
        pcbs.find((p) => p && (p.uuid === pcbHint.value || p.name === pcbHint.value)) || null;
      if (matchedPcb) break;
    }
  }

  return { schematic: matchedSch, pcb: matchedPcb };
}

function extractPrimitiveId(res) {
  if (!res || !res.ok) return null;
  const v = res.value;
  if (typeof v === 'string' || typeof v === 'number') return String(v);
  if (v && typeof v === 'object') {
    return v.primitiveId || v.id || v.uuid || v.componentId || null;
  }
  return null;
}

function extractPinsFromGeometry(res) {
  if (!res || !res.ok) return null;
  const v = res.value;
  if (Array.isArray(v)) return v;
  if (v && typeof v === 'object') {
    if (Array.isArray(v.pins)) return v.pins;
    if (Array.isArray(v.items)) return v.items;
    if (Array.isArray(v.data)) return v.data;
  }
  return null;
}

function getBBoxCenter(bbox) {
  if (!bbox || typeof bbox !== 'object') return null;
  if (
    typeof bbox.minX === 'number' &&
    typeof bbox.maxX === 'number' &&
    typeof bbox.minY === 'number' &&
    typeof bbox.maxY === 'number'
  ) {
    return { x: (bbox.minX + bbox.maxX) / 2, y: (bbox.minY + bbox.maxY) / 2 };
  }
  if (
    typeof bbox.left === 'number' &&
    typeof bbox.right === 'number' &&
    typeof bbox.top === 'number' &&
    typeof bbox.bottom === 'number'
  ) {
    return { x: (bbox.left + bbox.right) / 2, y: (bbox.top + bbox.bottom) / 2 };
  }
  if (
    typeof bbox.x1 === 'number' &&
    typeof bbox.x2 === 'number' &&
    typeof bbox.y1 === 'number' &&
    typeof bbox.y2 === 'number'
  ) {
    return { x: (bbox.x1 + bbox.x2) / 2, y: (bbox.y1 + bbox.y2) / 2 };
  }
  if (
    typeof bbox.x === 'number' &&
    typeof bbox.y === 'number' &&
    typeof bbox.width === 'number' &&
    typeof bbox.height === 'number'
  ) {
    return { x: bbox.x + bbox.width / 2, y: bbox.y + bbox.height / 2 };
  }
  return null;
}

function isFiniteCoord(x, y) {
  return typeof x === 'number' && Number.isFinite(x) && typeof y === 'number' && Number.isFinite(y);
}

function pointOnOrthoSegment(px, py, x1, y1, x2, y2, eps = 1e-6) {
  if (Math.abs(x1 - x2) <= eps) {
    return (
      Math.abs(px - x1) <= eps &&
      py >= Math.min(y1, y2) - eps &&
      py <= Math.max(y1, y2) + eps
    );
  }
  if (Math.abs(y1 - y2) <= eps) {
    return (
      Math.abs(py - y1) <= eps &&
      px >= Math.min(x1, x2) - eps &&
      px <= Math.max(x1, x2) + eps
    );
  }
  return false;
}

function orthoSegmentsIntersect(ax1, ay1, ax2, ay2, bx1, by1, bx2, by2, eps = 1e-6) {
  const aHoriz = Math.abs(ay1 - ay2) <= eps;
  const bHoriz = Math.abs(by1 - by2) <= eps;
  const aVert = Math.abs(ax1 - ax2) <= eps;
  const bVert = Math.abs(bx1 - bx2) <= eps;

  if (aHoriz && bHoriz) {
    return (
      Math.abs(ay1 - by1) <= eps &&
      Math.max(Math.min(ax1, ax2), Math.min(bx1, bx2)) <=
        Math.min(Math.max(ax1, ax2), Math.max(bx1, bx2)) + eps
    );
  }
  if (aVert && bVert) {
    return (
      Math.abs(ax1 - bx1) <= eps &&
      Math.max(Math.min(ay1, ay2), Math.min(by1, by2)) <=
        Math.min(Math.max(ay1, ay2), Math.max(by1, by2)) + eps
    );
  }
  if (aHoriz && bVert) {
    return (
      bx1 >= Math.min(ax1, ax2) - eps &&
      bx1 <= Math.max(ax1, ax2) + eps &&
      ay1 >= Math.min(by1, by2) - eps &&
      ay1 <= Math.max(by1, by2) + eps
    );
  }
  if (aVert && bHoriz) {
    return (
      ax1 >= Math.min(bx1, bx2) - eps &&
      ax1 <= Math.max(bx1, bx2) + eps &&
      by1 >= Math.min(ay1, ay2) - eps &&
      by1 <= Math.max(ay1, ay2) + eps
    );
  }
  return false;
}

function vectorToCardinal(dx, dy) {
  if (Math.abs(dx) < 1e-9 && Math.abs(dy) < 1e-9) return null;
  if (Math.abs(dx) >= Math.abs(dy)) {
    return dx > 0
      ? { dx: 1, dy: 0, axis: 'x', label: '+x' }
      : { dx: -1, dy: 0, axis: 'x', label: '-x' };
  }
  return dy > 0
    ? { dx: 0, dy: 1, axis: 'y', label: '+y' }
    : { dx: 0, dy: -1, axis: 'y', label: '-y' };
}

function sideToCardinal(side) {
  const s = String(side || '').toLowerCase();
  if (s === 'left') return { dx: -1, dy: 0, axis: 'x', label: 'left(-x)' };
  if (s === 'right') return { dx: 1, dy: 0, axis: 'x', label: 'right(+x)' };
  if (s === 'top') return { dx: 0, dy: 1, axis: 'y', label: 'top(y_ambiguous)' };
  if (s === 'bottom') return { dx: 0, dy: -1, axis: 'y', label: 'bottom(y_ambiguous)' };
  return null;
}

function stubHitsOtherPin(pin, dir, stubLen, allPins) {
  const x2 = pin.x + dir.dx * stubLen;
  const y2 = pin.y + dir.dy * stubLen;
  for (const other of allPins) {
    if (other.pin === pin) continue;
    if (Math.abs(other.pin.x - pin.x) < 1e-6 && Math.abs(other.pin.y - pin.y) < 1e-6) continue;
    if (pointOnOrthoSegment(other.pin.x, other.pin.y, pin.x, pin.y, x2, y2)) {
      return true;
    }
  }
  return false;
}

function stubHitsExistingStub(pin, dir, stubLen, existingStubs) {
  if (!Array.isArray(existingStubs) || existingStubs.length === 0) return false;
  const x2 = pin.x + dir.dx * stubLen;
  const y2 = pin.y + dir.dy * stubLen;
  for (const seg of existingStubs) {
    if (orthoSegmentsIntersect(pin.x, pin.y, x2, y2, seg[0], seg[1], seg[2], seg[3])) {
      return true;
    }
  }
  return false;
}

function computeOutwardDirection(pin, compPins, compBodyBBox, allPins, stubLen, existingStubs) {
  const validPins = compPins.filter((p) => isFiniteCoord(p.x, p.y));
  const pinCentroid = validPins.length
    ? {
        x: validPins.reduce((acc, p) => acc + p.x, 0) / validPins.length,
        y: validPins.reduce((acc, p) => acc + p.y, 0) / validPins.length,
      }
    : null;

  const centroidDir = pinCentroid
    ? vectorToCardinal(pin.x - pinCentroid.x, pin.y - pinCentroid.y)
    : null;

  const bboxCenter = getBBoxCenter(pin.bodyBBox || compBodyBBox);
  const bboxDir = bboxCenter ? vectorToCardinal(pin.x - bboxCenter.x, pin.y - bboxCenter.y) : null;

  const pinSide = pin.side || 'unknown';
  const sideDir = sideToCardinal(pinSide);

  let crossCheck = 'unknown';
  if (!centroidDir) {
    crossCheck = 'centroid_zero';
  } else if (!sideDir) {
    crossCheck = 'side_unknown';
  } else if (pinSide === 'left') {
    crossCheck = centroidDir.dx === -1 ? 'match' : 'mismatch';
  } else if (pinSide === 'right') {
    crossCheck = centroidDir.dx === 1 ? 'match' : 'mismatch';
  } else if (pinSide === 'top' || pinSide === 'bottom') {
    crossCheck = centroidDir.axis === 'y' ? 'axis_match_y_sign_from_centroid' : 'mismatch';
  }

  let chosenDir = null;
  let chosenSource = null;

  const candidates = [];
  if (centroidDir) candidates.push({ dir: centroidDir, source: 'centroid' });
  if (bboxDir) candidates.push({ dir: bboxDir, source: 'bodyBBox' });
  if (sideDir) candidates.push({ dir: sideDir, source: 'side' });
  candidates.push(
    { dir: { dx: 1, dy: 0, axis: 'x', label: '+x' }, source: 'fallback_+x' },
    { dir: { dx: -1, dy: 0, axis: 'x', label: '-x' }, source: 'fallback_-x' },
    { dir: { dx: 0, dy: 1, axis: 'y', label: '+y' }, source: 'fallback_+y' },
    { dir: { dx: 0, dy: -1, axis: 'y', label: '-y' }, source: 'fallback_-y' }
  );

  for (const c of candidates) {
    if (
      !stubHitsOtherPin(pin, c.dir, stubLen, allPins) &&
      !stubHitsExistingStub(pin, c.dir, stubLen, existingStubs)
    ) {
      chosenDir = c.dir;
      chosenSource = c.source;
      break;
    }
  }
  if (!chosenDir) {
    chosenDir = centroidDir || bboxDir || sideDir || { dx: 0, dy: 1, axis: 'y', label: '+y' };
    chosenSource = 'forced_fallback';
  }

  return {
    pinCentroid,
    bboxCenter,
    centroidDir,
    bboxDir,
    pinSide,
    sideDir,
    crossCheck,
    chosenDir,
    chosenSource,
  };
}

function buildExpectedNets(pinNets) {
  const expected = {};
  for (const [des, pins] of Object.entries(pinNets)) {
    for (const [pinNum, netName] of Object.entries(pins)) {
      if (!expected[netName]) expected[netName] = [];
      expected[netName].push(`${des}.${pinNum}`);
    }
  }
  for (const netName of Object.keys(expected)) {
    expected[netName].sort();
  }
  return expected;
}

function parseNetlistSummary(fileName, fileSize, netlistText) {
  const summary = {
    fileName: fileName || null,
    size: typeof fileSize === 'number' ? fileSize : netlistText.length,
    parsed: false,
  };
  let parsedJson = null;
  try {
    parsedJson = JSON.parse(netlistText);
  } catch (e) {
    summary.parseError = errToObj(e).message;
    summary.preview = netlistText.slice(0, 2000);
    return summary;
  }

  if (parsedJson && typeof parsedJson === 'object' && !Array.isArray(parsedJson)) {
    summary.topKeys = Object.keys(parsedJson).slice(0, 30);
  }

  const netMap = {};
  const addNetPin = (netName, pinRef) => {
    const cleanNet = String(netName || '').trim();
    if (!cleanNet) return;
    if (!netMap[cleanNet]) netMap[cleanNet] = [];
    if (!netMap[cleanNet].includes(pinRef)) netMap[cleanNet].push(pinRef);
  };

  // Format A: explicit nets array or object
  if (parsedJson && parsedJson.nets) {
    if (Array.isArray(parsedJson.nets)) {
      for (const item of parsedJson.nets) {
        if (!item || typeof item !== 'object') continue;
        const netName = item.name || item.net || item.netName;
        const pins = item.pins || item.nodes || item.pads || [];
        if (netName && Array.isArray(pins)) {
          for (const p of pins) {
            if (typeof p === 'string') {
              addNetPin(netName, p);
            } else if (p && typeof p === 'object') {
              const des = p.designator || p.component || p.ref || '?';
              const num = p.pin || p.pinNumber || p.number || p.pad || '?';
              addNetPin(netName, `${des}.${num}`);
            }
          }
        }
      }
    } else if (typeof parsedJson.nets === 'object') {
      for (const [netName, pins] of Object.entries(parsedJson.nets)) {
        if (Array.isArray(pins)) {
          for (const p of pins) {
            if (typeof p === 'string') {
              addNetPin(netName, p);
            } else if (p && typeof p === 'object') {
              const des = p.designator || p.component || p.ref || '?';
              const num = p.pin || p.pinNumber || p.number || p.pad || '?';
              addNetPin(netName, `${des}.${num}`);
            }
          }
        }
      }
    }
  }

  // Format B/C: components map (JLCEDA Pro standard .enet JSON) or components array
  if (Object.keys(netMap).length === 0 && parsedJson && typeof parsedJson === 'object') {
    let compEntries = [];
    if (Array.isArray(parsedJson.components)) {
      compEntries = parsedJson.components.map((c, idx) => [String(idx), c]);
    } else if (parsedJson.components && typeof parsedJson.components === 'object') {
      compEntries = Object.entries(parsedJson.components);
    } else {
      compEntries = Object.entries(parsedJson);
    }

    for (const [key, comp] of compEntries) {
      // JLCEDA Pro .enet：components.<id>.pinInfoMap.<k> = { number, net, ... }（执行者修正：原解析未覆盖此格式）
      if (comp && typeof comp === 'object' && comp.pinInfoMap && typeof comp.pinInfoMap === 'object') {
        const pprops = comp.props && typeof comp.props === 'object' ? comp.props : {};
        const pdes = pprops.Designator || key;
        for (const [pk, info] of Object.entries(comp.pinInfoMap)) {
          if (!info || typeof info !== 'object') continue;
          const pnum = info.number != null && String(info.number).trim() ? String(info.number).trim() : pk;
          if (info.net) addNetPin(info.net, `${pdes}.${pnum}`);
        }
        continue;
      }
      if (!comp || typeof comp !== 'object' || !comp.pins) continue;
      const props = comp.props && typeof comp.props === 'object' ? comp.props : {};
      const des =
        props.Designator ||
        props.designator ||
        comp.Designator ||
        comp.designator ||
        comp.ref ||
        comp.name ||
        key;
      if (Array.isArray(comp.pins)) {
        for (const p of comp.pins) {
          if (!p || typeof p !== 'object') continue;
          const netName = p.net || p.netName || p.network;
          const pinNum = p.pinNumber || p.number || p.pin || p.name || '?';
          if (netName) addNetPin(netName, `${des}.${pinNum}`);
        }
      } else if (typeof comp.pins === 'object') {
        for (const [pinKey, pinVal] of Object.entries(comp.pins)) {
          const netName =
            typeof pinVal === 'string'
              ? pinVal
              : pinVal && typeof pinVal === 'object'
                ? pinVal.net || pinVal.netName || pinVal.name
                : null;
          if (netName) addNetPin(netName, `${des}.${pinKey}`);
        }
      }
    }
  }

  const netNames = Object.keys(netMap);
  if (netNames.length > 0) {
    for (const k of netNames) {
      netMap[k].sort();
    }
    summary.parsed = true;
    summary.nets = netMap;
  } else {
    summary.parsed = false;
    summary.preview = netlistText.slice(0, 2000);
  }
  return summary;
}

function verifyNetlistSummary(summary, expectedNets) {
  const expectedNames = Object.keys(expectedNets).sort();
  if (!summary || !summary.parsed || !summary.nets || typeof summary.nets !== 'object') {
    return {
      ok: false,
      reason: 'netlist_not_parsed',
      expectedNets,
      actualNetNames: [],
      missingNets: expectedNames,
      extraNets: [],
      perNet: {},
    };
  }

  const actualNets = summary.nets;
  const actualNames = Object.keys(actualNets).sort();
  const missingNets = expectedNames.filter(
    (n) => !Object.prototype.hasOwnProperty.call(actualNets, n)
  );
  const extraNets = actualNames.filter(
    (n) => !Object.prototype.hasOwnProperty.call(expectedNets, n)
  );

  const perNet = {};
  let allNetsMatch = true;
  for (const netName of expectedNames) {
    const expected = [...expectedNets[netName]].sort();
    const actual = Array.isArray(actualNets[netName])
      ? Array.from(new Set(actualNets[netName].map((s) => String(s).trim()))).sort()
      : [];
    const missingMembers = expected.filter((m) => !actual.includes(m));
    const extraMembers = actual.filter((m) => !expected.includes(m));
    const exactMatch = missingMembers.length === 0 && extraMembers.length === 0;
    if (!exactMatch) allNetsMatch = false;
    perNet[netName] = {
      exactMatch,
      expected,
      actual,
      missingMembers,
      extraMembers,
    };
  }

  return {
    ok: missingNets.length === 0 && extraNets.length === 0 && allNetsMatch,
    expectedNets,
    actualNetNames: actualNames,
    missingNets,
    extraNets,
    perNet,
  };
}

// =========================================================================
// Case 3 Circuit Tables (实测探底引脚号与 A4 图框坐标 x 0..1170, y 0..825)
// =========================================================================
const COMPONENT_LCSC = {
  J1: 'C492401',   // PZ254V-11-02P（2P 排针，低压 5V 输入）
  K1: 'C165255',   // HF46F-G/5-HS1（5V 线圈 1/6，1 组常开触点 2/3）
  D1: 'C2892570',  // 1N4148W（续流二极管，1=K, 2=A）
  R1: 'C21190',    // 0603WAF1001T5E（1kΩ 指示灯限流）
  D2: 'C2286',     // KT-0603R（红色 LED 指示灯，1=A, 2=K）
  J2: 'C474881',   // KF301-5.0-2P（负载端子）
};

const PLACEMENT_SCH = {
  J1: { x: 150, y: 550 },
  D1: { x: 350, y: 550 },
  K1: { x: 600, y: 550 },
  R1: { x: 850, y: 700 },
  D2: { x: 1000, y: 700 },
  J2: { x: 1000, y: 450 },
};

const PIN_NETS = {
  J1: { '1': '5V', '2': 'GND' },
  K1: { '1': '5V', '6': 'GND', '3': 'LOAD_A', '2': 'LOAD_B' },
  D1: { '1': '5V', '2': 'GND' },
  R1: { '1': '5V', '2': 'LED_A' },
  D2: { '1': 'LED_A', '2': 'GND' },
  J2: { '1': 'LOAD_A', '2': 'LOAD_B' },
};

const EXPECTED_PIN_NAMES = {
  D1: { '1': 'K', '2': 'A' },
  D2: { '1': 'A', '2': 'K' },
};

const EXPECTED_NETS = buildExpectedNets(PIN_NETS);
const DESIGNATORS = Object.keys(PLACEMENT_SCH);

try {
  // =========================================================================
  // Step 1: Initialize — System Library UUID & Device Lookup by LCSC IDs
  // =========================================================================
  const sysLibRes = await retryAsync(
    async () => eda.lib_LibrariesList.getSystemLibraryUuid(),
    {
      maxAttempts: 20,
      delayMs: 1000,
      isValid: (v) => typeof v === 'string' && v.length > 0,
    }
  );
  const sysLibUuid = sysLibRes.ok ? sysLibRes.value : null;
  addStep('getSystemLibraryUuid', {
    ok: sysLibRes.ok,
    sysLibUuid,
    attempts: sysLibRes.attempts,
    lastError: sysLibRes.lastError || undefined,
  });
  if (!sysLibUuid) {
    addError('getSystemLibraryUuid', 'Failed to obtain system library UUID', sysLibRes.lastError);
  }

  const uniqueLcscIds = ['C492401', 'C165255', 'C2892570', 'C21190', 'C2286', 'C474881'];
  const deviceMap = {};

  for (const lcscId of uniqueLcscIds) {
    const devRes = await retryAsync(
      async () => eda.lib_Device.getByLcscIds(lcscId),
      {
        maxAttempts: 20,
        delayMs: 1000,
        isValid: (v) =>
          (Array.isArray(v) && v.length > 0) ||
          Boolean(v && typeof v === 'object' && !Array.isArray(v) && v.name && v.libraryUuid),
      }
    );
    if (devRes.ok) {
      const rawVal = devRes.value;
      const isArr = Array.isArray(rawVal);
      const list = isArr ? rawVal : [rawVal];
      const chosen = isArr
        ? (sysLibUuid && list.find((item) => item && item.libraryUuid === sysLibUuid)) || list[0]
        : rawVal;
      deviceMap[lcscId] = chosen;
      addStep('getByLcscIds', {
        lcscId,
        ok: true,
        attempts: devRes.attempts,
        count: list.length,
        chosen: {
          name: chosen && chosen.name,
          libraryUuid: chosen && chosen.libraryUuid,
          uuid: chosen && chosen.uuid,
          description: chosen && chosen.description,
        },
        matchedSystemLibrary: Boolean(sysLibUuid && chosen && chosen.libraryUuid === sysLibUuid),
      });
    } else {
      addStep('getByLcscIds', {
        lcscId,
        ok: false,
        attempts: devRes.attempts,
        lastError: devRes.lastError || undefined,
      });
      addError('getByLcscIds', `Device not found for LCSC ID ${lcscId}`, {
        lcscId,
        lastError: devRes.lastError,
        lastValue: devRes.lastValue,
      });
    }
  }

  // =========================================================================
  // Step 2: Create Project, Open Project, Inspect & Normalize Board/Sch/PCB
  // =========================================================================
  const PROJECT_NAME = 'case3_relay_isolation';
  const PROJECT_DESC =
    'BoardProof case 3 - 5V relay isolation board (self-designed, Apache-2.0)';

  let createdProjectUuid = null;
  try {
    createdProjectUuid = await eda.dmt_Project.createProject(
      PROJECT_NAME,
      PROJECT_NAME,
      undefined,
      undefined,
      PROJECT_DESC,
      undefined,
      'eprj3'
    );
    addStep('createProject', { ok: Boolean(createdProjectUuid), createdProjectUuid });
    if (!createdProjectUuid) {
      addError('createProject', 'createProject returned empty/falsy UUID', { createdProjectUuid });
    }
  } catch (e) {
    const eo = errToObj(e);
    addStep('createProject', { ok: false, error: eo });
    addError('createProject', 'createProject threw error', eo);
  }

  if (!createdProjectUuid) {
    return result;
  }

  try {
    const openRes = await eda.dmt_Project.openProject(createdProjectUuid);
    addStep('openProject', { ok: true, createdProjectUuid, openRes });
  } catch (e) {
    const eo = errToObj(e);
    addStep('openProject', { ok: false, error: eo });
    addError('openProject', 'openProject failed', eo);
  }

  await waitProjectReady('after_openProject');
  await pollSchematics('after_openProject');

  let projInfo = null;
  try {
    projInfo = await eda.dmt_Project.getCurrentProjectInfo();
    result.projectInfoKeys = projInfo && typeof projInfo === 'object' ? Object.keys(projInfo) : [];
    const resolvedProjectId =
      (projInfo &&
        (projInfo.uuid || projInfo.projectUuid || projInfo.id || projInfo.projectId)) ||
      createdProjectUuid;
    result.projectUuid = resolvedProjectId;
    addStep('getCurrentProjectInfo', {
      ok: Boolean(projInfo),
      keys: result.projectInfoKeys,
      resolvedProjectId,
      createdProjectUuid,
    });
  } catch (e) {
    const eo = errToObj(e);
    result.projectUuid = createdProjectUuid;
    addStep('getCurrentProjectInfo', { ok: false, error: eo, fallbackUuid: createdProjectUuid });
    addError('getCurrentProjectInfo', 'getCurrentProjectInfo failed', eo);
  }

  const projectId = result.projectUuid;

  // Poll project tree (every 500ms, max 60 attempts) until a board has schematic.page.length > 0 and a pcb
  let lastPollErrors = [];
  const boardPollRes = await retryAsync(
    async () => {
      const attemptErrors = [];
      let boards = [];
      let schematics = [];
      let pcbs = [];
      try {
        const b = await eda.dmt_Board.getAllBoardsInfo();
        boards = Array.isArray(b) ? b : [];
      } catch (e) {
        attemptErrors.push({ api: 'getAllBoardsInfo', error: errToObj(e) });
      }
      try {
        const s = await eda.dmt_Schematic.getAllSchematicsInfo();
        schematics = Array.isArray(s) ? s : [];
      } catch (e) {
        attemptErrors.push({ api: 'getAllSchematicsInfo', error: errToObj(e) });
      }
      try {
        const p = await eda.dmt_Pcb.getAllPcbsInfo();
        pcbs = Array.isArray(p) ? p : [];
      } catch (e) {
        attemptErrors.push({ api: 'getAllPcbsInfo', error: errToObj(e) });
      }
      lastPollErrors = attemptErrors;
      const curTree = { boards, schematics, pcbs };
      let matched = null;
      for (const b of boards) {
        const linked = findLinkedDocs(b, schematics, pcbs);
        if (linked.schematic && getSchematicPages(linked.schematic).length > 0 && linked.pcb) {
          matched = { board: b, schematic: linked.schematic, pcb: linked.pcb };
          break;
        }
      }
      return { tree: curTree, matched };
    },
    {
      maxAttempts: 60,
      delayMs: 500,
      isValid: (v) => Boolean(v && v.matched),
    }
  );

  let tree =
    (boardPollRes.ok && boardPollRes.value && boardPollRes.value.tree) ||
    (boardPollRes.lastValue && boardPollRes.lastValue.tree) ||
    { boards: [], schematics: [], pcbs: [] };
  addStep('fetchProjectTree', {
    tag: 'initial_after_open',
    boards: tree.boards,
    schematics: tree.schematics,
    pcbs: tree.pcbs,
  });

  let targetBoard = null;
  let targetSchematic = null;
  let targetPcb = null;

  if (boardPollRes.ok && boardPollRes.value && boardPollRes.value.matched) {
    targetBoard = boardPollRes.value.matched.board;
    targetSchematic = boardPollRes.value.matched.schematic;
    targetPcb = boardPollRes.value.matched.pcb;
  }

  addStep('checkExistingBoard', {
    foundExistingBoard: Boolean(targetBoard),
    attempts: boardPollRes.attempts,
    boardName: targetBoard && targetBoard.name,
    schematicUuid: targetSchematic && targetSchematic.uuid,
    pageCount: targetSchematic ? getSchematicPages(targetSchematic).length : 0,
    pcbUuid: targetPcb && targetPcb.uuid,
  });

  // Create a board only if polling timed out without finding a ready board
  if (!targetBoard) {
    addError(
      'checkExistingBoard',
      'Timed out polling for a board with schematic page and PCB; falling back to createBoard',
      {
        attempts: boardPollRes.attempts,
        boards: tree.boards,
        schematics: tree.schematics,
        pcbs: tree.pcbs,
        lastPollErrors: lastPollErrors.length > 0 ? lastPollErrors : undefined,
      }
    );

    const preSchUuids = new Set(tree.schematics.map((s) => s && s.uuid).filter(Boolean));
    const prePcbUuids = new Set(tree.pcbs.map((p) => p && p.uuid).filter(Boolean));
    const preBoardNames = new Set(tree.boards.map((b) => b && b.name).filter(Boolean));

    let createdBoardName = undefined;
    try {
      createdBoardName = await eda.dmt_Board.createBoard();
      addStep('createBoard', { ok: Boolean(createdBoardName), createdBoardName });
      if (!createdBoardName) {
        addError('createBoard', 'createBoard returned undefined/falsy');
      }
    } catch (e) {
      const eo = errToObj(e);
      addStep('createBoard', { ok: false, error: eo });
      addError('createBoard', 'createBoard threw error', eo);
    }

    await waitProjectReady('after_createBoard');
    await pollSchematics('after_createBoard', async () => {
      const b = await eda.dmt_Board.getAllBoardsInfo();
      return Array.isArray(b) && b.length > 0;
    });

    tree = await fetchProjectTree('after_createBoard');
    targetBoard =
      (createdBoardName && tree.boards.find((b) => b && b.name === createdBoardName)) ||
      tree.boards.find((b) => b && b.name && !preBoardNames.has(b.name)) ||
      tree.boards[0] ||
      null;

    const linked = findLinkedDocs(targetBoard, tree.schematics, tree.pcbs);
    targetSchematic =
      linked.schematic ||
      tree.schematics.find((s) => s && s.uuid && !preSchUuids.has(s.uuid)) ||
      tree.schematics[0] ||
      null;
    targetPcb =
      linked.pcb ||
      tree.pcbs.find((p) => p && p.uuid && !prePcbUuids.has(p.uuid)) ||
      tree.pcbs[0] ||
      null;
  }

  // Cleanup any extra empty boards / schematics / pcbs so only 1 board, 1 schematic, 1 PCB remain
  if (
    targetBoard &&
    targetSchematic &&
    targetPcb &&
    (tree.boards.length > 1 || tree.schematics.length > 1 || tree.pcbs.length > 1)
  ) {
    await waitProjectReady('before_cleanup');
    const deleted = { boards: [], schematics: [], pcbs: [] };

    for (const b of tree.boards) {
      if (b && b.name && b.name !== targetBoard.name) {
        try {
          const r = await eda.dmt_Board.deleteBoard(b.name);
          deleted.boards.push({ name: b.name, res: r });
        } catch (e) {
          addError('cleanup_deleteBoard', `Failed to delete extra board ${b.name}`, errToObj(e));
        }
      }
    }
    for (const s of tree.schematics) {
      if (s && s.uuid && s.uuid !== targetSchematic.uuid) {
        try {
          const r = await eda.dmt_Schematic.deleteSchematic(s.uuid);
          deleted.schematics.push({ uuid: s.uuid, name: s.name, res: r });
        } catch (e) {
          addError(
            'cleanup_deleteSchematic',
            `Failed to delete extra schematic ${s.uuid}`,
            errToObj(e)
          );
        }
      }
    }
    for (const p of tree.pcbs) {
      if (p && p.uuid && p.uuid !== targetPcb.uuid) {
        try {
          const r = await eda.dmt_Pcb.deletePcb(p.uuid);
          deleted.pcbs.push({ uuid: p.uuid, name: p.name, res: r });
        } catch (e) {
          addError('cleanup_deletePcb', `Failed to delete extra pcb ${p.uuid}`, errToObj(e));
        }
      }
    }
    addStep('cleanupExtraDocs', deleted);
    await waitProjectReady('after_cleanup');
    await sleep(500);
    tree = await fetchProjectTree('after_cleanup');
    targetBoard =
      tree.boards.find((b) => b && b.name === targetBoard.name) || tree.boards[0] || targetBoard;
    targetSchematic =
      tree.schematics.find((s) => s && s.uuid === targetSchematic.uuid) ||
      tree.schematics[0] ||
      targetSchematic;
    targetPcb =
      tree.pcbs.find((p) => p && p.uuid === targetPcb.uuid) || tree.pcbs[0] || targetPcb;
  }

  result.boards = tree.boards;
  result.schematics = tree.schematics;
  result.pcbs = tree.pcbs;

  const targetPages = getSchematicPages(targetSchematic);
  const targetPage = targetPages[0] || null;
  const schematicName = targetSchematic && targetSchematic.name;
  const pageName = targetPage && targetPage.name;
  const pageUuid = targetPage && targetPage.uuid;

  addStep('resolveTargetDoc', {
    projectId,
    boardName: targetBoard && targetBoard.name,
    schematicName,
    schematicUuid: targetSchematic && targetSchematic.uuid,
    pageName,
    pageUuid,
    pageCount: targetPages.length,
  });

  if (!projectId || !schematicName || !pageName) {
    addError('resolveTargetDoc', 'Missing required projectId / schematicName / pageName', {
      projectId,
      schematicName,
      pageName,
      pageUuid,
    });
    return result;
  }

  // =========================================================================
  // Step 3: Place 6 Components (Table-Driven), Verify Pin Names, Wire Stubs
  // =========================================================================
  // STUB_LEN = 40 (4 grids = 400 mil) fits cleanly within R1(850,700)-D2(1000,700) 150-unit spacing
  // and keeps all stubs + net flags well inside A4 sheet bounds (x 0..1170, y 0..825).
  const STUB_LEN = 40;

  const NETFLAG_POWER =
    typeof ESCH_SourcePrimitiveComponentNetFlagType !== 'undefined' &&
    ESCH_SourcePrimitiveComponentNetFlagType &&
    ESCH_SourcePrimitiveComponentNetFlagType.POWER
      ? ESCH_SourcePrimitiveComponentNetFlagType.POWER
      : 'Power';
  const NETFLAG_GROUND =
    typeof ESCH_SourcePrimitiveComponentNetFlagType !== 'undefined' &&
    ESCH_SourcePrimitiveComponentNetFlagType &&
    ESCH_SourcePrimitiveComponentNetFlagType.GROUND
      ? ESCH_SourcePrimitiveComponentNetFlagType.GROUND
      : 'Ground';

  const compMeta = {};

  async function placeComponent(designator, lcscId, x, y, rotation) {
    const dev = deviceMap[lcscId];
    if (!dev || !dev.name) {
      addError('placeComponent', `Cannot place ${designator}: device ${lcscId} missing`);
      return null;
    }
    const libraryUuid = dev.libraryUuid || sysLibUuid;
    const opts = {
      projectId,
      schematicName,
      pageName,
      libraryUuid,
      name: dev.name,
      x,
      y,
      designator,
      rotation,
    };
    try {
      const addRes = await eda.sch_SourcePrimitiveComponent.add(opts);
      const primitiveId = extractPrimitiveId(addRes);
      addStep('addComponent', {
        designator,
        lcscId,
        deviceName: dev.name,
        x,
        y,
        rotation,
        addRes,
        primitiveId,
      });
      if (!addRes || !addRes.ok || !primitiveId) {
        addError('addComponent', `Failed to add ${designator}`, { opts, addRes });
      }
      const entry = {
        designator,
        lcscId,
        deviceName: dev.name,
        libraryUuid,
        primitiveId,
        x,
        y,
        rotation,
        pins: [],
        pinMapping: null,
      };
      result.components[designator] = entry;
      compMeta[designator] = { entry, rawPins: [], bodyBBox: null };
      return entry;
    } catch (e) {
      const eo = errToObj(e);
      addStep('addComponent', { designator, lcscId, x, y, rotation, ok: false, error: eo });
      addError('addComponent', `Exception adding ${designator}`, eo);
      return null;
    }
  }

  async function readComponentGeometry(designator) {
    const meta = compMeta[designator];
    if (!meta || !meta.entry || !meta.entry.primitiveId) {
      addError('getGeometry', `Skipped ${designator}: no primitiveId`);
      return [];
    }
    const primitiveId = meta.entry.primitiveId;

    const geoRetry = await retryAsync(
      async () =>
        eda.sch_SourcePin.getGeometry({
          projectId,
          schematicName,
          pageName,
          primitiveId,
        }),
      {
        maxAttempts: 4,
        delayMs: 500,
        isValid: (res) => {
          const p = extractPinsFromGeometry(res);
          return Array.isArray(p) && p.length > 0;
        },
      }
    );

    const geoRes = geoRetry.ok ? geoRetry.value : geoRetry.lastValue;
    const rawPins = extractPinsFromGeometry(geoRes) || [];
    const topBodyBBox =
      geoRes && geoRes.value && !Array.isArray(geoRes.value) && geoRes.value.bodyBBox
        ? geoRes.value.bodyBBox
        : null;

    meta.rawPins = rawPins;
    meta.bodyBBox = topBodyBBox || (rawPins[0] && rawPins[0].bodyBBox) || null;
    meta.entry.pins = rawPins.map((p) => ({
      pinId: p.pinId,
      pinNumber: p.pinNumber,
      pinName: p.pinName,
      x: p.x,
      y: p.y,
      side: p.side,
      length: p.length,
      direction: p.direction,
      bodyBBox: p.bodyBBox || topBodyBBox || undefined,
    }));

    // Optional read-back check via sch_SourcePrimitiveComponent.get
    let readBackOk = null;
    try {
      const getRes = await eda.sch_SourcePrimitiveComponent.get({
        projectId,
        schematicName,
        pageName,
        primitiveId,
      });
      readBackOk = Boolean(getRes && getRes.ok);
    } catch (_) {
      readBackOk = false;
    }

    addStep('getGeometry', {
      designator,
      primitiveId,
      ok: Boolean(geoRes && geoRes.ok && rawPins.length > 0),
      attempts: geoRetry.attempts,
      pinCount: rawPins.length,
      readBackOk,
      pins: meta.entry.pins,
      error: geoRes && !geoRes.ok ? geoRes.error : geoRetry.lastError || undefined,
    });

    if (!geoRes || !geoRes.ok || rawPins.length === 0) {
      addError('getGeometry', `Failed to read pin geometry for ${designator}`, {
        primitiveId,
        geoRes,
        lastError: geoRetry.lastError,
      });
    }
    return rawPins;
  }

  // Place all 6 components according to PLACEMENT_SCH (rotation = 0)
  for (const des of DESIGNATORS) {
    const pos = PLACEMENT_SCH[des];
    await placeComponent(des, COMPONENT_LCSC[des], pos.x, pos.y, 0);
  }

  // Wait for Source API writes to take effect before reading pin geometry
  await sleep(1500);

  for (const des of DESIGNATORS) {
    await readComponentGeometry(des);
  }

  // Strict pinName check for D1 (1=K, 2=A) and D2 (1=A, 2=K); stop immediately on mismatch
  let pinNameCheckFailed = false;
  for (const [des, expectedNames] of Object.entries(EXPECTED_PIN_NAMES)) {
    const rawPins = (compMeta[des] && compMeta[des].rawPins) || [];
    const checks = [];
    const mismatches = [];
    for (const [pinNum, expectedName] of Object.entries(expectedNames)) {
      const pin = rawPins.find((p) => String(p.pinNumber ?? '').trim() === pinNum);
      const actualName = pin ? String(pin.pinName ?? '').trim() : null;
      const ok = Boolean(pin) && actualName.toUpperCase() === expectedName;
      checks.push({
        pinNumber: pinNum,
        expectedPinName: expectedName,
        actualPinName: actualName,
        ok,
      });
      if (!ok) {
        mismatches.push({
          pinNumber: pinNum,
          expectedPinName: expectedName,
          actualPinName: actualName,
        });
      }
    }
    addStep(`verifyPinNames:${des}`, {
      ok: mismatches.length === 0,
      checks,
      mismatches,
    });
    if (mismatches.length > 0) {
      pinNameCheckFailed = true;
      addError(
        `verifyPinNames:${des}`,
        `${des} pin names do not match expected polarity mapping; stopping without guessing`,
        {
          expected: expectedNames,
          checks,
          pins: result.components[des] ? result.components[des].pins : [],
        }
      );
    }
  }

  if (pinNameCheckFailed) {
    return result;
  }

  // Collect all placed pins for global collision checking
  const allPins = [];
  for (const des of DESIGNATORS) {
    const meta = compMeta[des];
    if (!meta || !Array.isArray(meta.rawPins)) continue;
    for (const p of meta.rawPins) {
      if (isFiniteCoord(p.x, p.y)) {
        allPins.push({ designator: des, pin: p });
      }
    }
  }

  // Build stub-wire tasks from PIN_NETS; every pin on every component must exist in PIN_NETS
  const stubTasks = [];
  for (const des of DESIGNATORS) {
    const rawPins = (compMeta[des] && compMeta[des].rawPins) || [];
    const pinMap = PIN_NETS[des] || {};
    const expectedPinNums = Object.keys(pinMap);
    const seenPinNums = new Set();
    const unmappedPins = [];
    const mapping = {};

    for (const p of rawPins) {
      const pinNum = String(p.pinNumber ?? '').trim();
      if (!Object.prototype.hasOwnProperty.call(pinMap, pinNum)) {
        unmappedPins.push({ pinNumber: p.pinNumber, pinName: p.pinName });
        continue;
      }
      seenPinNums.add(pinNum);
      const net = pinMap[pinNum];
      stubTasks.push({ designator: des, pin: p, net });
      mapping[pinNum] = { pinNumber: p.pinNumber, pinName: p.pinName, net };
    }

    const missingPinNums = expectedPinNums.filter((n) => !seenPinNums.has(n));

    if (result.components[des]) {
      result.components[des].pinMapping = mapping;
    }

    const ok = unmappedPins.length === 0 && missingPinNums.length === 0;
    addStep(`matchPins:${des}`, {
      ok,
      mapping,
      unmappedPins,
      missingPinNums,
    });

    if (unmappedPins.length > 0) {
      addError(`matchPins:${des}`, `${des} has pin(s) not declared in PIN_NETS`, {
        unmappedPins,
        expectedPinNums,
        allPins: result.components[des] ? result.components[des].pins : [],
      });
    }
    if (missingPinNums.length > 0) {
      addError(`matchPins:${des}`, `${des} is missing expected pin(s) from PIN_NETS`, {
        missingPinNums,
        expectedPinNums,
        allPins: result.components[des] ? result.components[des].pins : [],
      });
    }
  }

  // Execute stub wires + net flags for all pins (5V / GND / LED_A / LOAD_A / LOAD_B)
  const existingStubSegments = [];
  for (const task of stubTasks) {
    const { designator, pin, net } = task;
    if (!pin || !isFiniteCoord(pin.x, pin.y)) {
      addError('stubWire', `Invalid pin coordinates for ${designator}.${pin && pin.pinNumber}`, {
        designator,
        net,
        pin,
      });
      continue;
    }

    const meta = compMeta[designator];
    const dirInfo = computeOutwardDirection(
      pin,
      meta ? meta.rawPins : [],
      meta ? meta.bodyBBox : null,
      allPins,
      STUB_LEN,
      existingStubSegments
    );

    const endX = pin.x + dirInfo.chosenDir.dx * STUB_LEN;
    const endY = pin.y + dirInfo.chosenDir.dy * STUB_LEN;
    const line = [pin.x, pin.y, endX, endY];
    const pinLabel = `${designator}.${pin.pinNumber}(${pin.pinName || ''})`;

    addStep('pinOutwardDir', {
      forPin: pinLabel,
      net,
      pinCoord: [pin.x, pin.y],
      pinCentroid: dirInfo.pinCentroid,
      bboxCenter: dirInfo.bboxCenter,
      centroidDir: dirInfo.centroidDir,
      pinSide: dirInfo.pinSide,
      sideDir: dirInfo.sideDir,
      crossCheck: dirInfo.crossCheck,
      chosenDir: dirInfo.chosenDir,
      chosenSource: dirInfo.chosenSource,
      stubEnd: [endX, endY],
    });

    // Add stub wire
    try {
      const wireRes = await eda.sch_SourcePrimitiveWire.add({
        projectId,
        schematicName,
        pageName,
        line,
        net,
      });
      existingStubSegments.push(line);
      result.wires.push({
        net,
        from: pinLabel,
        line,
        result: wireRes,
      });
      if (!wireRes || !wireRes.ok) {
        addError('addWire', `Wire add failed for ${pinLabel} (${net})`, { line, wireRes });
      }
    } catch (e) {
      const eo = errToObj(e);
      result.wires.push({ net, from: pinLabel, line, result: { ok: false, error: eo } });
      addError('addWire', `Wire add exception for ${pinLabel} (${net})`, eo);
    }

    // Add net flag at exact end of stub wire (rotation = 0); GND -> Ground, others -> Power
    const nfType = net === 'GND' ? NETFLAG_GROUND : NETFLAG_POWER;
    try {
      const nfRes = await eda.sch_SourcePrimitiveComponent.addNetFlag({
        projectId,
        schematicName,
        pageName,
        type: nfType,
        net,
        x: endX,
        y: endY,
        rotation: 0,
      });
      const nfId = extractPrimitiveId(nfRes);
      result.netflags.push({
        net,
        type: nfType,
        forPin: pinLabel,
        x: endX,
        y: endY,
        rotation: 0,
        primitiveId: nfId,
        result: nfRes,
        geometryVerification: null,
      });
      if (!nfRes || !nfRes.ok) {
        addError('addNetFlag', `NetFlag add failed for ${pinLabel} (${net})`, {
          type: nfType,
          x: endX,
          y: endY,
          nfRes,
        });
      }
    } catch (e) {
      const eo = errToObj(e);
      result.netflags.push({
        net,
        type: nfType,
        forPin: pinLabel,
        x: endX,
        y: endY,
        rotation: 0,
        primitiveId: null,
        result: { ok: false, error: eo },
        geometryVerification: null,
      });
      addError('addNetFlag', `NetFlag add exception for ${pinLabel} (${net})`, eo);
    }
  }

  // =========================================================================
  // Step 4: Wait 1.5s, Verify NetFlags, Open Page, Consistent, Save, DRC, Netlist, BOM
  // =========================================================================
  await sleep(1500);

  // Verify netflag connection point geometry if readable
  let verifiedCount = 0;
  let unverifiedCount = 0;
  for (const nf of result.netflags) {
    if (!nf.primitiveId) {
      nf.geometryVerification = { verified: false, status: '未验证', reason: 'no_primitiveId' };
      unverifiedCount++;
      continue;
    }
    try {
      const nfGeoRes = await eda.sch_SourcePin.getGeometry({
        projectId,
        schematicName,
        pageName,
        primitiveId: nf.primitiveId,
      });
      const nfPins = extractPinsFromGeometry(nfGeoRes);
      if (nfGeoRes && nfGeoRes.ok && Array.isArray(nfPins) && nfPins.length > 0) {
        const matchesEndpoint = nfPins.some(
          (p) =>
            isFiniteCoord(p.x, p.y) &&
            Math.abs(p.x - nf.x) < 1e-6 &&
            Math.abs(p.y - nf.y) < 1e-6
        );
        nf.geometryVerification = {
          verified: true,
          matchesEndpoint,
          pins: nfPins.map((p) => ({
            pinNumber: p.pinNumber,
            pinName: p.pinName,
            x: p.x,
            y: p.y,
            side: p.side,
          })),
        };
        verifiedCount++;
        if (!matchesEndpoint) {
          addError(
            'verifyNetFlag',
            `NetFlag ${nf.net} (${nf.forPin}) pin does not coincide with stub end (${nf.x}, ${nf.y})`,
            nf.geometryVerification
          );
        }
      } else {
        nf.geometryVerification = {
          verified: false,
          status: '未验证',
          reason: nfGeoRes && !nfGeoRes.ok ? nfGeoRes.error : 'empty_pins',
        };
        unverifiedCount++;
      }
    } catch (e) {
      nf.geometryVerification = {
        verified: false,
        status: '未验证',
        reason: errToObj(e),
      };
      unverifiedCount++;
    }
  }
  addStep('verifyNetFlags', {
    total: result.netflags.length,
    verifiedCount,
    unverifiedCount,
    note:
      unverifiedCount > 0
        ? '部分或全部网络标识无法通过 sch_SourcePin.getGeometry 读到引脚几何，已标记未验证，需以 sch_Drc 结果为准'
        : '全部网络标识几何已读取校验',
  });

  // Open schematic page
  if (pageUuid) {
    try {
      const openDocRes = await eda.dmt_EditorControl.openDocument(pageUuid);
      addStep('openDocument', { ok: true, pageUuid, openDocRes });
    } catch (e) {
      const eo = errToObj(e);
      addStep('openDocument', { ok: false, pageUuid, error: eo });
      addError('openDocument', 'openDocument failed', eo);
    }
  } else {
    addError('openDocument', 'Missing pageUuid; skipped openDocument');
  }

  // Wait for all docs consistent
  try {
    const consistentRes = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
    addStep('waitForAllDocsConsistent', { ok: true, consistentRes });
  } catch (e) {
    const eo = errToObj(e);
    addStep('waitForAllDocsConsistent', { ok: false, error: eo });
    addError('waitForAllDocsConsistent', 'waitForAllDocsConsistent failed', eo);
  }

  // Save schematic document
  if (eda.sch_Document && typeof eda.sch_Document.save === 'function') {
    try {
      const saved = await eda.sch_Document.save();
      addStep('saveSchematic', { ok: Boolean(saved), saved });
      if (!saved) {
        addError('saveSchematic', 'eda.sch_Document.save() returned falsy', { saved });
      }
    } catch (e) {
      const eo = errToObj(e);
      addStep('saveSchematic', { ok: false, error: eo });
      addError('saveSchematic', 'eda.sch_Document.save() failed', eo);
    }
  }

  // Run Schematic ERC / DRC
  try {
    const drcRes = await eda.sch_Drc.check(true, false, true);
    result.schDrc = drcRes;
    const summaryByType = {};
    if (Array.isArray(drcRes)) {
      for (const item of drcRes) {
        const t = (item && item.type) || 'unknown';
        summaryByType[t] = (summaryByType[t] || 0) + 1;
      }
    }
    addStep('schDrc', {
      ok: true,
      isArray: Array.isArray(drcRes),
      count: Array.isArray(drcRes) ? drcRes.length : null,
      summaryByType,
    });
  } catch (e) {
    const eo = errToObj(e);
    addStep('schDrc', { ok: false, error: eo });
    addError('schDrc', 'sch_Drc.check failed', eo);
  }

  // Export Netlist (JLCEDA JSON) and strictly verify all 5 expected nets & pin connections
  try {
    const netlistFile = await eda.sch_ManufactureData.getNetlistFile('case3', 'JLCEDA');
    if (netlistFile) {
      const netlistText = await netlistFile.text();
      result.netlistSummary = parseNetlistSummary(netlistFile.name, netlistFile.size, netlistText);
      const netlistVerification = verifyNetlistSummary(result.netlistSummary, EXPECTED_NETS);
      result.netlistSummary.verification = netlistVerification;

      addStep('getNetlistFile', {
        ok: true,
        name: netlistFile.name,
        size: netlistFile.size,
        parsed: result.netlistSummary.parsed,
        netCount: result.netlistSummary.nets ? Object.keys(result.netlistSummary.nets).length : 0,
      });
      addStep('verifyNetlist', netlistVerification);
      if (!netlistVerification.ok) {
        addError(
          'verifyNetlist',
          'Exported netlist does not strictly match expected 5 nets and pin member sets',
          netlistVerification
        );
      }
    } else {
      addStep('getNetlistFile', { ok: false, note: 'Returned falsy File' });
      addError('getNetlistFile', 'getNetlistFile returned falsy value');
    }
  } catch (e) {
    const eo = errToObj(e);
    addStep('getNetlistFile', { ok: false, error: eo });
    addError('getNetlistFile', 'getNetlistFile failed', eo);
  }

  // Export BOM (CSV, UTF-16LE + TAB)
  try {
    const bomFile = await eda.sch_ManufactureData.getBomFile('case3_bom', 'csv');
    if (bomFile) {
      const buf = await bomFile.arrayBuffer();
      const decoded = new TextDecoder('utf-16le').decode(buf);
      result.bom_text = decoded;
      addStep('getBomFile', {
        ok: true,
        name: bomFile.name,
        size: bomFile.size,
        decodedLength: decoded.length,
      });
    } else {
      addStep('getBomFile', { ok: false, note: 'Returned falsy File' });
      addError('getBomFile', 'getBomFile returned falsy value');
    }
  } catch (e) {
    const eo = errToObj(e);
    addStep('getBomFile', { ok: false, error: eo });
    addError('getBomFile', 'getBomFile failed', eo);
  }
} catch (fatalErr) {
  addError('fatal', 'Unhandled exception in script body', errToObj(fatalErr));
}

return result;
