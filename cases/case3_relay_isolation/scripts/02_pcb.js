// 02_pcb.js - Stage 2 PCB build script for case3_relay_isolation (lceda-pro 4.1.124)
// Executed as an async function body with global `eda`.
//
// 布局与隔离设计意图：
// - LV 指示灯（R1、D2）放在负载端子旁，与高压 LOAD_A 走线/焊盘的最小间距约 4mm
//   （设计意图：满足案例基础隔离门限 间隙 2.0mm/爬电 2.5mm，不满足加严门限 6.0mm/8.0mm）。
// - 全部走线位于顶层（层 1），线宽 10 mil（0.254mm）；高压负载走线（LOAD_A / LOAD_B）也用
//   10 mil，这是本案例有意保留的窄线，由 L5 判预警。
// - 不使用自动布线，全部采用确定性手工走线，放置后先核对全部焊盘中心坐标（误差 <= 0.5 mil），
//   不符即报错停止，不画走线。

// ===================== Layout & Execution Constants =====================
const BOARD_MIN_X = 0;
const BOARD_MIN_Y = 0;
const BOARD_MAX_X = 1800;
const BOARD_MAX_Y = 750;
const BOARD_OUTLINE_LAYER = 11; // OUTLINE
const BOARD_OUTLINE_WIDTH = 10; // mil
const PAD_EDGE_CLEARANCE = 40;  // mil

const LAYER_TOP_COPPER = 1;
const MANUAL_TRACK_LAYER = LAYER_TOP_COPPER;
const MANUAL_TRACK_WIDTH = 10; // mil (0.254 mm；高压负载走线亦有意保留 10 mil 窄线，由 L5 判预警)
const MIN_SEGMENT_LEN = 0.01;  // mil

const EXPECTED_COMPONENTS = ['J1', 'K1', 'D1', 'R1', 'D2', 'J2'];

// 器件摆放坐标（单位：mil）。
// LV 指示灯（R1、D2）放在负载端子旁，与高压 LOAD_A 走线/焊盘最小间距约 4mm
// （满足案例基础隔离门限 间隙 2.0mm/爬电 2.5mm，不满足加严门限 6.0mm/8.0mm）。
const PLACEMENT = {
  J1: { x: 150, y: 500, rotation: 90 },
  D1: { x: 400, y: 500, rotation: 90 },
  K1: { x: 900, y: 500, rotation: 0 },
  R1: { x: 1100, y: 200, rotation: 0 },
  D2: { x: 1350, y: 200, rotation: 180 },
  J2: { x: 1550, y: 505.9, rotation: 90 },
};

// 实测探底期望焊盘中心（单位：mil）；换算依据：
// rotation 90 把相对坐标 (x, y) 变为 (-y, x)；rotation 180 变为 (-x, -y)。
const EXPECTED_PADS = {
  J1: {
    '1': { x: 150, y: 450 },
    '2': { x: 150, y: 550 },
  },
  D1: {
    '1': { x: 400, y: 433.1 },
    '2': { x: 400, y: 566.9 },
  },
  K1: {
    '1': { x: 535.8, y: 407.5 },
    '6': { x: 535.8, y: 592.5 },
    '2': { x: 988.6, y: 407.5 },
    '3': { x: 1264.2, y: 407.5 },
  },
  R1: {
    '1': { x: 1070.3, y: 200 },
    '2': { x: 1129.7, y: 200 },
  },
  D2: {
    '1': { x: 1320.5, y: 200 },
    '2': { x: 1379.5, y: 200 },
  },
  J2: {
    '1': { x: 1550, y: 407.5 },
    '2': { x: 1550, y: 604.3 },
  },
};

// 确定性手工走线表（顶层 10 mil）：折线拆成相邻线段；
// `{ pad: 'X.Y' }` 端点在画线前替换为读回的实际焊盘中心（已核对在 0.5 mil 内）。
const MANUAL_ROUTES = [
  // 5V
  {
    net: '5V',
    points: [{ pad: 'J1.1' }, { x: 150, y: 200 }, { x: 535.8, y: 200 }],
  },
  {
    net: '5V',
    points: [{ x: 535.8, y: 200 }, { pad: 'R1.1' }],
  },
  {
    net: '5V',
    points: [{ pad: 'K1.1' }, { x: 535.8, y: 200 }],
  },
  {
    net: '5V',
    points: [{ pad: 'D1.1' }, { x: 400, y: 407.5 }, { pad: 'K1.1' }],
  },
  // GND
  {
    net: 'GND',
    points: [{ pad: 'J1.2' }, { x: 150, y: 592.5 }, { x: 400, y: 592.5 }],
  },
  {
    net: 'GND',
    points: [{ x: 400, y: 592.5 }, { pad: 'K1.6' }],
  },
  {
    net: 'GND',
    points: [{ pad: 'D1.2' }, { x: 400, y: 592.5 }],
  },
  {
    net: 'GND',
    points: [
      { pad: 'D2.2' },
      { x: 1379.5, y: 100 },
      { x: 60, y: 100 },
      { x: 60, y: 550 },
      { pad: 'J1.2' },
    ],
  },
  // LED_A
  {
    net: 'LED_A',
    points: [{ pad: 'R1.2' }, { pad: 'D2.1' }],
  },
  // LOAD_A（高压负载走线，有意保持 10 mil 窄线，由 L5 判预警）
  {
    net: 'LOAD_A',
    points: [{ pad: 'K1.3' }, { pad: 'J2.1' }],
  },
  // LOAD_B（高压负载走线，有意保持 10 mil 窄线，由 L5 判预警）
  {
    net: 'LOAD_B',
    points: [{ pad: 'K1.2' }, { x: 988.6, y: 604.3 }, { pad: 'J2.2' }],
  },
];

const PCB_POLL_INTERVAL_MS = 500;
const PCB_POLL_MAX_ATTEMPTS = 60;
const IMPORT_WAIT_MS = 2000;
const IMPORT_POLL_INTERVAL_MS = 500;
const IMPORT_POLL_MAX_ATTEMPTS = 10;
const DRC_MAX_VIOLATIONS = 30;
const POSITION_TOLERANCE_MIL = 0.5;
const PAD_POSITION_TOLERANCE_MIL = 0.5;

// ===================== Helpers =====================
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const result = {
  pcbUuid: null,
  tab: null,
  imported: null,
  components: {},
  nets: [],
  pads: {},
  padCheck: null,
  ratsBefore: {},
  manualTracks: [],
  tracksFinal: null,
  pcbDrc: null,
  pcbDrcBool: null,
  saved: null,
  steps: [],
  errors: [],
};

function safeJson(val) {
  if (val === undefined) return null;
  try {
    return JSON.parse(JSON.stringify(val));
  } catch (_) {
    return String(val);
  }
}

function serializeError(err) {
  if (!err) return 'Unknown error';
  if (typeof err === 'string') return err;
  const out = {
    message: err.message || String(err),
  };
  if (err.name) out.name = err.name;
  if (err.code !== undefined) out.code = err.code;
  return out;
}

function recordStep(step, data) {
  result.steps.push({ step, ...(data || {}) });
}

function recordError(step, err, extra) {
  const entry = { step, error: serializeError(err) };
  if (extra !== undefined) entry.extra = safeJson(extra);
  result.errors.push(entry);
}

function readGetter(obj, fnName, propName) {
  if (!obj) return undefined;
  if (typeof obj[fnName] === 'function') return obj[fnName]();
  if (propName && obj[propName] !== undefined) return obj[propName];
  return undefined;
}

function readComponentState(comp) {
  return {
    id: readGetter(comp, 'getState_PrimitiveId', 'primitiveId'),
    designator: readGetter(comp, 'getState_Designator', 'designator'),
    x: readGetter(comp, 'getState_X', 'x'),
    y: readGetter(comp, 'getState_Y', 'y'),
    rotation: readGetter(comp, 'getState_Rotation', 'rotation'),
    layer: readGetter(comp, 'getState_Layer', 'layer'),
  };
}

function readPadState(pad) {
  const rawNum = readGetter(pad, 'getState_PadNumber', 'padNumber');
  const rawX = readGetter(pad, 'getState_X', 'x');
  const rawY = readGetter(pad, 'getState_Y', 'y');
  const rawNet = readGetter(pad, 'getState_Net', 'net');
  return {
    num: rawNum === undefined || rawNum === null ? '' : String(rawNum),
    x: Number(rawX),
    y: Number(rawY),
    net: rawNet === undefined || rawNet === null ? '' : String(rawNet),
  };
}

function readLineState(line) {
  return {
    id: readGetter(line, 'getState_PrimitiveId', 'primitiveId'),
    net: readGetter(line, 'getState_Net', 'net'),
    layer: readGetter(line, 'getState_Layer', 'layer'),
    startX: Number(readGetter(line, 'getState_StartX', 'startX')),
    startY: Number(readGetter(line, 'getState_StartY', 'startY')),
    endX: Number(readGetter(line, 'getState_EndX', 'endX')),
    endY: Number(readGetter(line, 'getState_EndY', 'endY')),
    lineWidth: Number(readGetter(line, 'getState_LineWidth', 'lineWidth')),
  };
}

async function summarizeTracks(stepName) {
  if (!eda.pcb_PrimitiveLine || typeof eda.pcb_PrimitiveLine.getAll !== 'function') {
    const unavailable = {
      available: false,
      reason: 'eda.pcb_PrimitiveLine.getAll is not a function',
      totalSegments: 0,
      totalLengthMil: 0,
      unnettedSegments: 0,
      byNet: {},
    };
    recordStep(stepName, unavailable);
    return unavailable;
  }

  try {
    const rawLines = await eda.pcb_PrimitiveLine.getAll();
    const lines = Array.isArray(rawLines) ? rawLines : [];
    const byNet = {};
    let totalSegments = 0;
    let totalLength = 0;
    let unnettedSegments = 0;

    for (const raw of lines) {
      const st = readLineState(raw);
      const dx = st.endX - st.startX;
      const dy = st.endY - st.startY;
      const len = Number.isFinite(dx) && Number.isFinite(dy) ? Math.hypot(dx, dy) : 0;
      totalSegments += 1;
      totalLength += len;

      const netName = st.net === undefined || st.net === null ? '' : String(st.net).trim();
      if (!netName) {
        unnettedSegments += 1;
        continue;
      }
      if (!byNet[netName]) {
        byNet[netName] = { segments: 0, totalLengthMil: 0, layers: [] };
      }
      byNet[netName].segments += 1;
      byNet[netName].totalLengthMil += len;
      if (st.layer !== undefined && !byNet[netName].layers.includes(st.layer)) {
        byNet[netName].layers.push(st.layer);
      }
    }

    for (const k of Object.keys(byNet)) {
      byNet[k].totalLengthMil = Math.round(byNet[k].totalLengthMil * 100) / 100;
    }

    const summary = {
      available: true,
      rawType: Array.isArray(rawLines) ? 'array' : typeof rawLines,
      totalSegments,
      totalLengthMil: Math.round(totalLength * 100) / 100,
      unnettedSegments,
      byNet,
    };
    recordStep(stepName, summary);
    return summary;
  } catch (err) {
    recordError(stepName, err);
    return {
      available: false,
      error: serializeError(err),
      totalSegments: 0,
      totalLengthMil: 0,
      unnettedSegments: 0,
      byNet: {},
    };
  }
}

async function activatePcbTab(stepName) {
  if (
    result.tab !== null &&
    result.tab !== undefined &&
    eda.dmt_EditorControl &&
    typeof eda.dmt_EditorControl.activateDocument === 'function'
  ) {
    try {
      const act = await eda.dmt_EditorControl.activateDocument(result.tab);
      recordStep(stepName, { activated: safeJson(act) });
      return act;
    } catch (err) {
      recordError(stepName, err);
    }
  }
  return null;
}

// ===================== Main Workflow =====================
try {
  // 1. Wait for project ready & inspect project info
  if (eda.dmt_Project && typeof eda.dmt_Project.waitForReady === 'function') {
    try {
      const projReady = await eda.dmt_Project.waitForReady();
      recordStep('projectWaitForReady', { ready: safeJson(projReady) });
    } catch (err) {
      recordError('projectWaitForReady', err);
    }
  }

  try {
    const projInfo = await eda.dmt_Project.getCurrentProjectInfo();
    recordStep('getCurrentProjectInfo', {
      keys: projInfo && typeof projInfo === 'object' ? Object.keys(projInfo) : [],
      uuid: projInfo?.uuid ?? null,
      name: projInfo?.name ?? null,
    });
  } catch (err) {
    recordError('getCurrentProjectInfo', err);
  }

  // 2. Poll PCB list until non-empty
  let pcbsInfo = [];
  let pcbPollAttempts = 0;
  for (let attempt = 1; attempt <= PCB_POLL_MAX_ATTEMPTS; attempt++) {
    pcbPollAttempts = attempt;
    try {
      const list = await eda.dmt_Pcb.getAllPcbsInfo();
      if (Array.isArray(list) && list.length > 0) {
        pcbsInfo = list;
        break;
      }
    } catch (err) {
      if (attempt === PCB_POLL_MAX_ATTEMPTS) {
        recordError('getAllPcbsInfo', err, { attempt });
      }
    }
    if (attempt < PCB_POLL_MAX_ATTEMPTS) {
      await sleep(PCB_POLL_INTERVAL_MS);
    }
  }

  recordStep('getAllPcbsInfo', {
    attempts: pcbPollAttempts,
    count: pcbsInfo.length,
    pcbs: pcbsInfo.map((p) => ({ name: p?.name ?? null, uuid: p?.uuid ?? null })),
  });

  if (pcbsInfo.length === 0 || !pcbsInfo[0]?.uuid) {
    recordError('getAllPcbsInfo', 'No PCB found in current project after polling');
    return result;
  }

  result.pcbUuid = pcbsInfo[0].uuid;

  // 3. Open PCB document and wait until ready
  try {
    result.tab = await eda.dmt_EditorControl.openDocument(result.pcbUuid);
    recordStep('openDocument', { pcbUuid: result.pcbUuid, tab: safeJson(result.tab) });
  } catch (err) {
    recordError('openDocument', err, { pcbUuid: result.pcbUuid });
    return result;
  }

  if (result.tab === null || result.tab === undefined) {
    recordError('openDocument', 'openDocument returned null/undefined');
    return result;
  }

  try {
    const docReady = await eda.dmt_EditorControl.waitForDocumentReady(result.tab);
    recordStep('waitForDocumentReady', { ready: safeJson(docReady) });
    if (!docReady) {
      recordError('waitForDocumentReady', 'waitForDocumentReady returned falsy', {
        ready: safeJson(docReady),
      });
    }
  } catch (err) {
    recordError('waitForDocumentReady', err);
  }

  await activatePcbTab('activateDocumentInitial');

  // Optional sanity check: list layers
  if (eda.pcb_Layer && typeof eda.pcb_Layer.getAllLayers === 'function') {
    try {
      const layers = await eda.pcb_Layer.getAllLayers();
      recordStep('getAllLayers', {
        count: Array.isArray(layers) ? layers.length : null,
      });
    } catch (err) {
      recordError('getAllLayers', err);
    }
  }

  // 4. Import changes from schematic
  try {
    const imported = await eda.pcb_Document.importChanges(undefined, true);
    result.imported = imported;
    recordStep('importChanges', { imported: safeJson(imported) });
    if (!imported) {
      recordError('importChanges', 'eda.pcb_Document.importChanges returned falsy', {
        imported: safeJson(imported),
      });
    }
  } catch (err) {
    result.imported = false;
    recordError('importChanges', err);
  }

  // Wait ~2s then poll components until expected set is loaded
  await sleep(IMPORT_WAIT_MS);

  let rawComponents = [];
  let compStates = [];
  let compPollAttempts = 0;

  for (let attempt = 1; attempt <= IMPORT_POLL_MAX_ATTEMPTS; attempt++) {
    compPollAttempts = attempt;
    try {
      const allComps = await eda.pcb_PrimitiveComponent.getAll();
      rawComponents = Array.isArray(allComps) ? allComps : [];
      compStates = rawComponents.map(readComponentState);
      const foundSet = new Set(
        compStates.map((c) => (c.designator ? String(c.designator).trim() : ''))
      );
      const allExpectedFound = EXPECTED_COMPONENTS.every((d) => foundSet.has(d));
      if (allExpectedFound && compStates.length >= EXPECTED_COMPONENTS.length) {
        break;
      }
    } catch (err) {
      if (attempt === IMPORT_POLL_MAX_ATTEMPTS) {
        recordError('getAllComponentsAfterImport', err, { attempt });
      }
    }
    if (attempt < IMPORT_POLL_MAX_ATTEMPTS) {
      await sleep(IMPORT_POLL_INTERVAL_MS);
    }
  }

  const importedByDes = {};
  for (const c of compStates) {
    const key = c.designator ? String(c.designator).trim() : '';
    if (key) importedByDes[key] = c;
  }

  const missingDesignators = EXPECTED_COMPONENTS.filter((d) => !importedByDes[d]);
  const extraDesignators = Object.keys(importedByDes).filter(
    (d) => !EXPECTED_COMPONENTS.includes(d)
  );

  recordStep('componentsAfterImport', {
    attempts: compPollAttempts,
    count: compStates.length,
    expectedCount: EXPECTED_COMPONENTS.length,
    foundDesignators: Object.keys(importedByDes),
    missingDesignators,
    extraDesignators,
    snapshot: compStates.map((c) => ({
      des: c.designator,
      id: c.id,
      x: c.x,
      y: c.y,
      rotation: c.rotation,
      layer: c.layer,
    })),
  });

  if (compStates.length !== EXPECTED_COMPONENTS.length || missingDesignators.length > 0) {
    recordError('componentsAfterImport', 'Imported component count or designators mismatch', {
      count: compStates.length,
      expected: EXPECTED_COMPONENTS,
      found: Object.keys(importedByDes),
      missing: missingDesignators,
      extra: extraDesignators,
    });
  }

  // 5. Place components via modify(id, { x, y, rotation })
  const placementLog = [];
  for (const des of EXPECTED_COMPONENTS) {
    const comp = importedByDes[des];
    const target = PLACEMENT[des];
    if (!comp || !comp.id) {
      recordError('placeComponent', `Component ${des} missing or has no primitiveId`);
      placementLog.push({ des, ok: false, reason: 'missing' });
      continue;
    }

    try {
      const modified = await eda.pcb_PrimitiveComponent.modify(comp.id, {
        x: target.x,
        y: target.y,
        rotation: target.rotation,
      });
      const after = modified ? readComponentState(modified) : null;
      placementLog.push({
        des,
        id: comp.id,
        target,
        returned: after ? { x: after.x, y: after.y, rotation: after.rotation } : null,
        ok: Boolean(modified),
      });
      if (!modified) {
        recordError('placeComponent', `modify returned falsy for ${des}`, { id: comp.id, target });
      }
    } catch (err) {
      recordError('placeComponent', err, { des, id: comp.id, target });
      placementLog.push({ des, id: comp.id, target, ok: false });
    }
  }

  // Read back final component positions from canvas
  let placedStates = [];
  try {
    const allAfterPlace = await eda.pcb_PrimitiveComponent.getAll();
    placedStates = Array.isArray(allAfterPlace) ? allAfterPlace.map(readComponentState) : [];
  } catch (err) {
    recordError('readBackComponentsAfterPlace', err);
    placedStates = compStates;
  }

  for (const c of placedStates) {
    const key = c.designator ? String(c.designator).trim() : String(c.id || 'UNKNOWN');
    result.components[key] = {
      id: c.id ?? null,
      x: Number(c.x),
      y: Number(c.y),
      rotation: c.rotation !== undefined ? Number(c.rotation) : null,
    };
  }

  // Verify placed positions match targets
  for (const des of EXPECTED_COMPONENTS) {
    const actual = result.components[des];
    const target = PLACEMENT[des];
    if (!actual) continue;
    const dx = Math.abs(actual.x - target.x);
    const dy = Math.abs(actual.y - target.y);
    if (
      !Number.isFinite(dx) ||
      !Number.isFinite(dy) ||
      dx > POSITION_TOLERANCE_MIL ||
      dy > POSITION_TOLERANCE_MIL
    ) {
      recordError('verifyPlacement', `Component ${des} position mismatch after modify`, {
        target,
        actual,
      });
    }
  }

  recordStep('placeComponents', {
    actions: placementLog,
    readBack: result.components,
  });

  // 6. Read back all pads, verify every expected pad center (<= 0.5 mil), & check edge clearance
  const clearanceViolations = [];
  const allPlacedDesignators = Object.keys(result.components);

  for (const des of allPlacedDesignators) {
    const compEntry = result.components[des];
    if (!compEntry || !compEntry.id) {
      result.pads[des] = [];
      continue;
    }
    try {
      const rawPins = await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(compEntry.id);
      const pins = Array.isArray(rawPins) ? rawPins.map(readPadState) : [];
      result.pads[des] = pins;

      for (const pad of pins) {
        const minX = BOARD_MIN_X + PAD_EDGE_CLEARANCE;
        const maxX = BOARD_MAX_X - PAD_EDGE_CLEARANCE;
        const minY = BOARD_MIN_Y + PAD_EDGE_CLEARANCE;
        const maxY = BOARD_MAX_Y - PAD_EDGE_CLEARANCE;
        if (
          !Number.isFinite(pad.x) ||
          !Number.isFinite(pad.y) ||
          pad.x < minX ||
          pad.x > maxX ||
          pad.y < minY ||
          pad.y > maxY
        ) {
          clearanceViolations.push({
            des,
            pad,
            allowedBounds: { minX, maxX, minY, maxY },
          });
        }
      }
    } catch (err) {
      result.pads[des] = [];
      recordError('getAllPinsByPrimitiveId', err, { des, id: compEntry.id });
    }
  }

  recordStep('readPads', {
    componentCount: Object.keys(result.pads).length,
    padCounts: Object.fromEntries(Object.entries(result.pads).map(([k, v]) => [k, v.length])),
    clearanceViolationCount: clearanceViolations.length,
    clearanceViolations,
  });

  if (clearanceViolations.length > 0) {
    recordError('padEdgeClearance', 'One or more pads violate board edge clearance', {
      clearanceMil: PAD_EDGE_CLEARANCE,
      violations: clearanceViolations,
    });
  }

  // Strictly verify every expected pad center against read-back pads (error <= 0.5 mil);
  // abort immediately (without drawing tracks) on any mismatch, recording both actual & expected.
  const actualPadCenters = {};
  const padCheckItems = [];
  const padMismatches = [];
  const extraPads = [];

  for (const [des, expectedMap] of Object.entries(EXPECTED_PADS)) {
    const actualList = Array.isArray(result.pads[des]) ? result.pads[des] : [];
    const byNum = {};
    for (const pad of actualList) {
      const num = String(pad.num ?? '').trim();
      if (!Object.prototype.hasOwnProperty.call(expectedMap, num)) {
        extraPads.push({ des, pad });
        continue;
      }
      if (!byNum[num]) {
        byNum[num] = pad;
      } else {
        extraPads.push({ des, duplicate: true, pad });
      }
    }

    for (const [padNum, expected] of Object.entries(expectedMap)) {
      const key = `${des}.${padNum}`;
      const actual = byNum[padNum] || null;
      if (!actual || !Number.isFinite(actual.x) || !Number.isFinite(actual.y)) {
        const item = {
          key,
          des,
          num: padNum,
          expected,
          actual: actual ? { x: actual.x, y: actual.y, net: actual.net } : null,
          dx: null,
          dy: null,
          dist: null,
          ok: false,
          reason: actual ? 'non_finite_actual_coord' : 'pad_missing',
        };
        padCheckItems.push(item);
        padMismatches.push(item);
        continue;
      }

      const dx = Math.abs(actual.x - expected.x);
      const dy = Math.abs(actual.y - expected.y);
      const dist = Math.hypot(dx, dy);
      const ok = dist <= PAD_POSITION_TOLERANCE_MIL;
      const item = {
        key,
        des,
        num: padNum,
        expected,
        actual: { x: actual.x, y: actual.y, net: actual.net },
        dx: Math.round(dx * 10000) / 10000,
        dy: Math.round(dy * 10000) / 10000,
        dist: Math.round(dist * 10000) / 10000,
        ok,
      };
      padCheckItems.push(item);
      if (ok) {
        actualPadCenters[key] = {
          des,
          num: padNum,
          x: actual.x,
          y: actual.y,
          net: actual.net,
        };
      } else {
        item.reason = 'exceeds_tolerance';
        padMismatches.push(item);
      }
    }
  }

  result.padCheck = {
    toleranceMil: PAD_POSITION_TOLERANCE_MIL,
    ok: padMismatches.length === 0,
    checkedCount: padCheckItems.length,
    mismatchCount: padMismatches.length,
    pads: padCheckItems,
    mismatches: padMismatches,
    extraPads,
  };

  recordStep('verifyPads', result.padCheck);

  if (padMismatches.length > 0) {
    recordError(
      'verifyPads',
      `Pad center verification failed (${padMismatches.length} mismatch(es) > ${PAD_POSITION_TOLERANCE_MIL} mil); stopping before routing`,
      result.padCheck
    );
    return result;
  }

  // 7. Draw board outline (0,0)-(1800,750) mil on layer 11, width 10
  try {
    const outlineCoords = [
      BOARD_MIN_X,
      BOARD_MIN_Y,
      'L',
      BOARD_MAX_X,
      BOARD_MIN_Y,
      BOARD_MAX_X,
      BOARD_MAX_Y,
      BOARD_MIN_X,
      BOARD_MAX_Y,
      BOARD_MIN_X,
      BOARD_MIN_Y,
    ];
    const poly = eda.pcb_MathPolygon.createPolygon(outlineCoords);
    const pl = await eda.pcb_PrimitivePolyline.create(
      '',
      BOARD_OUTLINE_LAYER,
      poly,
      BOARD_OUTLINE_WIDTH,
      false
    );
    const outlineId = readGetter(pl, 'getState_PrimitiveId', 'primitiveId') ?? null;
    recordStep('drawBoardOutline', {
      bounds: {
        minX: BOARD_MIN_X,
        minY: BOARD_MIN_Y,
        maxX: BOARD_MAX_X,
        maxY: BOARD_MAX_Y,
      },
      layer: BOARD_OUTLINE_LAYER,
      width: BOARD_OUTLINE_WIDTH,
      ok: Boolean(pl),
      primitiveId: outlineId,
    });
    if (!pl) {
      recordError('drawBoardOutline', 'pcb_PrimitivePolyline.create returned falsy');
    }
  } catch (err) {
    recordError('drawBoardOutline', err);
  }

  // 8. Query nets and build ratsBefore from actual pad nets
  try {
    const netsBefore = await eda.pcb_Net.getAllNetsName();
    recordStep('getAllNetsNameBeforeRoute', {
      count: Array.isArray(netsBefore) ? netsBefore.length : null,
      nets: safeJson(netsBefore),
    });
  } catch (err) {
    recordError('getAllNetsNameBeforeRoute', err);
  }

  const padsByNet = {};
  let unnettedPadsCount = 0;

  for (const [des, pinList] of Object.entries(result.pads)) {
    for (const pad of pinList) {
      const netName = pad.net ? String(pad.net).trim() : '';
      if (!netName) {
        unnettedPadsCount += 1;
        continue;
      }
      if (!padsByNet[netName]) padsByNet[netName] = [];
      padsByNet[netName].push({
        des,
        num: pad.num,
        x: pad.x,
        y: pad.y,
        net: netName,
      });
    }
  }

  const netsToRoute = [];
  for (const [netName, netPads] of Object.entries(padsByNet)) {
    const needsRoute = netPads.length >= 2;
    result.ratsBefore[netName] = {
      padCount: netPads.length,
      needsRoute,
      pins: netPads.map((p) => `${p.des}.${p.num}`),
    };
    if (needsRoute) {
      netsToRoute.push(netName);
    }
  }

  recordStep('ratsBefore', {
    netsToRoute,
    unnettedPadsCount,
    summary: result.ratsBefore,
  });

  // 9. Deterministic Manual Routing (Top layer 1, width 10 mil, all polylines split into segments)
  await activatePcbTab('activateDocumentBeforeManualRoute');

  function resolveRoutePoint(pt) {
    if (pt && typeof pt.pad === 'string') {
      const actual = actualPadCenters[pt.pad];
      if (!actual || !Number.isFinite(actual.x) || !Number.isFinite(actual.y)) {
        return null;
      }
      return { x: actual.x, y: actual.y, label: pt.pad };
    }
    if (pt && Number.isFinite(pt.x) && Number.isFinite(pt.y)) {
      return { x: pt.x, y: pt.y, label: `(${pt.x},${pt.y})` };
    }
    return null;
  }

  for (const route of MANUAL_ROUTES) {
    const netName = route.net;
    const resolvedPoints = [];
    let resolveFailed = false;
    for (const pt of route.points) {
      const rp = resolveRoutePoint(pt);
      if (!rp) {
        recordError('manualRouteResolve', `Failed to resolve route point for net ${netName}`, {
          net: netName,
          point: pt,
        });
        resolveFailed = true;
        break;
      }
      resolvedPoints.push(rp);
    }
    if (resolveFailed) continue;

    for (let i = 0; i < resolvedPoints.length - 1; i++) {
      const a = resolvedPoints[i];
      const b = resolvedPoints[i + 1];
      const segLen = Math.hypot(b.x - a.x, b.y - a.y);
      if (!Number.isFinite(segLen) || segLen < MIN_SEGMENT_LEN) {
        recordError('manualTrackCreate', `Degenerate track segment for net ${netName}`, {
          net: netName,
          from: a,
          to: b,
          segLen,
        });
        continue;
      }

      try {
        const line = await eda.pcb_PrimitiveLine.create(
          netName,
          MANUAL_TRACK_LAYER,
          a.x,
          a.y,
          b.x,
          b.y,
          MANUAL_TRACK_WIDTH,
          false
        );
        let primitiveId = null;
        if (Array.isArray(line)) {
          primitiveId = line.map(
            (item) => readGetter(item, 'getState_PrimitiveId', 'primitiveId') ?? null
          );
        } else if (line) {
          primitiveId = readGetter(line, 'getState_PrimitiveId', 'primitiveId') ?? null;
        }
        const ok = Boolean(line);
        result.manualTracks.push({
          net: netName,
          from: a.label,
          to: b.label,
          layer: MANUAL_TRACK_LAYER,
          lineWidth: MANUAL_TRACK_WIDTH,
          startX: a.x,
          startY: a.y,
          endX: b.x,
          endY: b.y,
          ok,
          primitiveId,
        });
        if (!ok) {
          recordError('manualTrackCreate', 'pcb_PrimitiveLine.create returned falsy', {
            net: netName,
            from: a,
            to: b,
            layer: MANUAL_TRACK_LAYER,
            lineWidth: MANUAL_TRACK_WIDTH,
          });
        }
      } catch (err) {
        recordError('manualTrackCreate', err, {
          net: netName,
          from: a,
          to: b,
          layer: MANUAL_TRACK_LAYER,
          lineWidth: MANUAL_TRACK_WIDTH,
        });
        result.manualTracks.push({
          net: netName,
          from: a.label,
          to: b.label,
          layer: MANUAL_TRACK_LAYER,
          lineWidth: MANUAL_TRACK_WIDTH,
          startX: a.x,
          startY: a.y,
          endX: b.x,
          endY: b.y,
          ok: false,
          error: serializeError(err),
        });
      }
    }
  }

  recordStep('manualRouteCompleted', {
    layer: MANUAL_TRACK_LAYER,
    lineWidthMil: MANUAL_TRACK_WIDTH,
    segmentsAttempted: result.manualTracks.length,
    segmentsSucceeded: result.manualTracks.filter((t) => t.ok).length,
  });

  // 10. Summarize final tracks per net
  result.tracksFinal = await summarizeTracks('tracksFinal');

  // 11. Run PCB DRC (detailed + boolean gate)
  await activatePcbTab('activateDocumentBeforeDrc');

  try {
    const drcRaw = await eda.pcb_Drc.checkDetailed({ includeGroups: false });
    const rawViolations = Array.isArray(drcRaw?.violations) ? drcRaw.violations : [];
    const failedItems = drcRaw?.failedItems ?? null;
    const incomplete =
      (typeof failedItems === 'number' && failedItems > 0) || drcRaw?.state === 'incomplete';

    result.pcbDrc = {
      state: drcRaw?.state ?? null,
      totalCount: drcRaw?.totalCount ?? null,
      failedItems,
      checkedAt: drcRaw?.checkedAt ?? null,
      incomplete,
      violationsTotal: rawViolations.length,
      violations: safeJson(rawViolations.slice(0, DRC_MAX_VIOLATIONS)),
    };

    recordStep('pcbDrcDetailed', {
      state: result.pcbDrc.state,
      totalCount: result.pcbDrc.totalCount,
      failedItems: result.pcbDrc.failedItems,
      incomplete: result.pcbDrc.incomplete,
      violationsTotal: result.pcbDrc.violationsTotal,
    });

    if (incomplete) {
      recordError('pcbDrcDetailed', 'DRC result is incomplete and must not be treated as passed', {
        state: result.pcbDrc.state,
        failedItems: result.pcbDrc.failedItems,
      });
    }
  } catch (err) {
    recordError('pcbDrcDetailed', err);
    result.pcbDrc = {
      state: 'incomplete',
      totalCount: null,
      failedItems: null,
      checkedAt: null,
      incomplete: true,
      error: serializeError(err),
      violationsTotal: 0,
      violations: [],
    };
  }

  try {
    const drcBool = await eda.pcb_Drc.check(true, false, false);
    result.pcbDrcBool = drcBool;
    recordStep('pcbDrcBool', { pcbDrcBool: safeJson(drcBool) });
  } catch (err) {
    result.pcbDrcBool = null;
    recordError('pcbDrcBool', err);
  }

  // 12. Save PCB document
  try {
    const saved = await eda.pcb_Document.save();
    result.saved = saved;
    recordStep('save', { saved: safeJson(saved) });
    if (!saved) {
      recordError('save', 'eda.pcb_Document.save() returned falsy', {
        saved: safeJson(saved),
      });
    }
  } catch (err) {
    result.saved = false;
    recordError('save', err);
  }

  recordStep('diskReadCheck', {
    readFileAvailable: Boolean(
      eda.sys_FileSystem && typeof eda.sys_FileSystem.readFileFromFileSystem === 'function'
    ),
    skipped: true,
    note: 'Disk verification delegated to external runner.',
  });

  // 13. Final nets list
  try {
    const finalNets = await eda.pcb_Net.getAllNetsName();
    result.nets = Array.isArray(finalNets) ? safeJson(finalNets) : [];
    recordStep('finalNets', {
      count: result.nets.length,
      nets: result.nets,
      rawType: Array.isArray(finalNets) ? 'array' : typeof finalNets,
    });
  } catch (err) {
    recordError('finalNets', err);
  }
} catch (err) {
  recordError('unhandled', err);
}

return result;
