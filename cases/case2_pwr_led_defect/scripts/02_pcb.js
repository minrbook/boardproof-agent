// [案例2] 项目名同步为 case2_pwr_led_defect
// 02_pcb.js - Stage 2 PCB build script for case2_pwr_led_defect (lceda-pro 4.1.124)
// Executed as an async function body with global `eda`.

// ===================== Layout & Execution Constants =====================
const BOARD_MIN_X = 0;
const BOARD_MIN_Y = 0;
const BOARD_MAX_X = 1400;
const BOARD_MAX_Y = 900;
const BOARD_OUTLINE_LAYER = 11; // OUTLINE
const BOARD_OUTLINE_WIDTH = 10; // mil
const PAD_EDGE_CLEARANCE = 40;  // mil

const LAYER_TOP_COPPER = 1;
const LAYER_BOTTOM_COPPER = 2;
const LAYER_TOP_SILKSCREEN = 3;
const AUTO_ROUTE_LAYERS = [LAYER_TOP_COPPER, LAYER_BOTTOM_COPPER];

const MANUAL_TRACK_LAYER = LAYER_TOP_COPPER;
const MANUAL_TRACK_WIDTH = 12; // mil
const MIN_SEGMENT_LEN = 0.01;  // mil

const EXPECTED_COMPONENTS = ['J1', 'C1', 'U1', 'C2', 'D1', 'R1'];
const PLACEMENT = {
  J1: { x: 150, y: 450, rotation: 0 },
  C1: { x: 400, y: 450, rotation: 0 },
  U1: { x: 700, y: 450, rotation: 0 },
  C2: { x: 1000, y: 450, rotation: 0 },
  D1: { x: 700, y: 220, rotation: 0 },
  R1: { x: 1000, y: 220, rotation: 0 },
};

const PCB_POLL_INTERVAL_MS = 500;
const PCB_POLL_MAX_ATTEMPTS = 60;
const IMPORT_WAIT_MS = 2000;
const IMPORT_POLL_INTERVAL_MS = 500;
const IMPORT_POLL_MAX_ATTEMPTS = 10;
const AUTOROUTE_POLL_INTERVAL_MS = 1000;
const AUTOROUTE_POLL_MAX_ATTEMPTS = 120;
const DRC_MAX_VIOLATIONS = 30;
const POSITION_TOLERANCE_MIL = 0.5;

// ===================== Helpers =====================
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const result = {
  pcbUuid: null,
  tab: null,
  imported: null,
  components: {},
  nets: [],
  pads: {},
  ratsBefore: {},
  autoRoute: null,
  tracksAfterAuto: null,
  manualTracks: [],
  // [案例2 缺陷1a：L1 DRC] 记录被删除的 5V 走线（J1.1 断连缺陷）
  defects: {
    j1Pin1Pad: null,
    deletedTracks: [],
  },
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

  const placedByDes = {};
  for (const c of placedStates) {
    const key = c.designator ? String(c.designator).trim() : String(c.id || 'UNKNOWN');
    placedByDes[key] = c;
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
    if (!Number.isFinite(dx) || !Number.isFinite(dy) || dx > POSITION_TOLERANCE_MIL || dy > POSITION_TOLERANCE_MIL) {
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

  // 6. Read back all pads for every component & check board edge clearance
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
    padCounts: Object.fromEntries(
      Object.entries(result.pads).map(([k, v]) => [k, v.length])
    ),
    clearanceViolationCount: clearanceViolations.length,
    clearanceViolations,
  });

  if (clearanceViolations.length > 0) {
    recordError('padEdgeClearance', 'One or more pads violate board edge clearance', {
      clearanceMil: PAD_EDGE_CLEARANCE,
      violations: clearanceViolations,
    });
  }

  // 7. Draw board outline (0,0)-(1400,900) mil on layer 11, width 10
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

  // 9. Auto-routing (job model)
  await activatePcbTab('activateDocumentBeforeAutoRoute');

  const cornerStyle =
    typeof EPCB_AutoRoutingCornerStyle !== 'undefined' &&
    EPCB_AutoRoutingCornerStyle.DEGREE_45 !== undefined
      ? EPCB_AutoRoutingCornerStyle.DEGREE_45
      : 0;
  const existingPrimitiveMode =
    typeof EPCB_AutoRoutingExistingPrimitiveMode !== 'undefined' &&
    EPCB_AutoRoutingExistingPrimitiveMode.KEEP !== undefined
      ? EPCB_AutoRoutingExistingPrimitiveMode.KEEP
      : 'keep';
  const optimization =
    typeof EPCB_AutoRoutingOptimization !== 'undefined' &&
    EPCB_AutoRoutingOptimization.COMPLETION !== undefined
      ? EPCB_AutoRoutingOptimization.COMPLETION
      : 1;

  const autoRouteProps = {
    RoutingNets: netsToRoute,
    cornerStyle,
    existingPrimitiveMode,
    optimization,
    layers: AUTO_ROUTE_LAYERS,
  };

  let autoRouteFailed = false;

  if (netsToRoute.length === 0) {
    autoRouteFailed = true;
    result.autoRoute = {
      attempted: false,
      state: 'skipped',
      reason: 'No nets with >= 2 pads found',
      props: autoRouteProps,
    };
    recordError('autoRoute', 'No routable nets (>= 2 pads) found from pad nets');
  } else if (
    !eda.pcb_Document ||
    typeof eda.pcb_Document.startAutoRouting !== 'function' ||
    typeof eda.pcb_Document.getAutoJobStatus !== 'function'
  ) {
    autoRouteFailed = true;
    result.autoRoute = {
      attempted: false,
      state: 'failed',
      reason: 'startAutoRouting or getAutoJobStatus unavailable',
      props: autoRouteProps,
    };
    recordError('autoRoute', 'Auto-routing API unavailable on eda.pcb_Document');
  } else {
    try {
      const job = await eda.pcb_Document.startAutoRouting(autoRouteProps);
      const jobId = typeof job === 'string' ? job : job?.jobId ?? null;
      recordStep('startAutoRouting', { props: autoRouteProps, job: safeJson(job), jobId });

      if (!jobId) {
        autoRouteFailed = true;
        result.autoRoute = {
          attempted: true,
          jobId: null,
          state: 'failed',
          rawJob: safeJson(job),
          props: autoRouteProps,
        };
        recordError('startAutoRouting', 'startAutoRouting did not return a jobId', {
          job: safeJson(job),
        });
      } else {
        let lastStatus = null;
        let polls = 0;
        let reachedTerminal = false;

        for (let attempt = 1; attempt <= AUTOROUTE_POLL_MAX_ATTEMPTS; attempt++) {
          polls = attempt;
          await sleep(AUTOROUTE_POLL_INTERVAL_MS);
          try {
            lastStatus = await eda.pcb_Document.getAutoJobStatus(jobId);
          } catch (pollErr) {
            recordError('getAutoJobStatus', pollErr, { jobId, attempt });
            autoRouteFailed = true;
            lastStatus = { jobId, state: 'failed', error: serializeError(pollErr) };
            reachedTerminal = true;
            break;
          }

          const st = lastStatus?.state;
          if (st === 'completed' || st === 'failed' || st === 'canceled') {
            reachedTerminal = true;
            break;
          }
        }

        const finalState = lastStatus?.state ?? (reachedTerminal ? 'failed' : 'timeout');
        if (!reachedTerminal || finalState !== 'completed') {
          autoRouteFailed = true;
          recordError('autoRoute', `Auto-routing did not complete cleanly: ${finalState}`, {
            jobId,
            polls,
            status: safeJson(lastStatus),
          });
        }

        result.autoRoute = {
          attempted: true,
          props: autoRouteProps,
          jobId,
          polls,
          timedOut: !reachedTerminal,
          state: finalState,
          progress: lastStatus?.progress ?? null,
          error: lastStatus?.error !== undefined ? safeJson(lastStatus.error) : null,
          partial: lastStatus?.partial !== undefined ? lastStatus.partial : null,
        };
        recordStep('autoRouteFinal', result.autoRoute);
      }
    } catch (err) {
      autoRouteFailed = true;
      result.autoRoute = {
        attempted: true,
        state: 'failed',
        error: serializeError(err),
        props: autoRouteProps,
      };
      recordError('startAutoRouting', err, { props: autoRouteProps });
    }
  }

  // 10. Summarize tracks after auto-routing
  result.tracksAfterAuto = await summarizeTracks('tracksAfterAuto');

  // 11. Conditional manual routing fallback
  // Only route manually when auto-routing failed OR a net has zero tracks after auto-routing.
  let netsNeedingManual = [];
  if (result.tracksAfterAuto.available) {
    netsNeedingManual = netsToRoute.filter((netName) => {
      const entry = result.tracksAfterAuto.byNet[netName];
      return !entry || entry.segments === 0;
    });
  } else if (autoRouteFailed) {
    netsNeedingManual = [...netsToRoute];
  }

  if (autoRouteFailed && result.tracksAfterAuto.available && netsNeedingManual.length === 0) {
    recordStep('manualRouteDecision', {
      triggered: false,
      autoRouteFailed: true,
      note: 'Auto-routing reported failure, but every routable net already has >= 1 track segment; skipping manual overlay to avoid duplicating existing copper.',
    });
  } else if (netsNeedingManual.length > 0) {
    // Explicit notice required prior to manual fallback:
    // This is the "closest feasible method": orthogonal L-shaped top-layer tracks
    // do not guarantee crossing-free routing; any crossings must be exposed by DRC.
    recordStep('manualRouteNote', {
      triggered: true,
      autoRouteFailed,
      method: 'closest feasible method',
      note: 'Closest feasible method: top-layer 12mil L-shaped manual tracks (horizontal then vertical via (x2,y1), pads sorted by x). Crossings are NOT guaranteed avoided and will be exposed by DRC rather than hidden.',
      targetNets: netsNeedingManual,
    });

    for (const netName of netsNeedingManual) {
      const netPads = (padsByNet[netName] || [])
        .filter((p) => Number.isFinite(p.x) && Number.isFinite(p.y))
        .slice()
        .sort((a, b) => a.x - b.x || a.y - b.y);

      for (let i = 0; i < netPads.length - 1; i++) {
        const a = netPads[i];
        const b = netPads[i + 1];
        const x1 = a.x;
        const y1 = a.y;
        const x2 = b.x;
        const y2 = b.y;

        const segmentsToCreate = [];
        // Horizontal first: (x1, y1) -> (x2, y1)
        if (Math.abs(x2 - x1) >= MIN_SEGMENT_LEN) {
          segmentsToCreate.push({
            segmentType: 'H',
            startX: x1,
            startY: y1,
            endX: x2,
            endY: y1,
          });
        }
        // Then vertical: (x2, y1) -> (x2, y2)
        if (Math.abs(y2 - y1) >= MIN_SEGMENT_LEN) {
          segmentsToCreate.push({
            segmentType: 'V',
            startX: x2,
            startY: y1,
            endX: x2,
            endY: y2,
          });
        }

        for (const seg of segmentsToCreate) {
          try {
            const line = await eda.pcb_PrimitiveLine.create(
              netName,
              MANUAL_TRACK_LAYER,
              seg.startX,
              seg.startY,
              seg.endX,
              seg.endY,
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
              fromPad: `${a.des}.${a.num}`,
              toPad: `${b.des}.${b.num}`,
              segmentType: seg.segmentType,
              layer: MANUAL_TRACK_LAYER,
              startX: seg.startX,
              startY: seg.startY,
              endX: seg.endX,
              endY: seg.endY,
              lineWidth: MANUAL_TRACK_WIDTH,
              ok,
              primitiveId,
            });
            if (!ok) {
              recordError('manualTrackCreate', 'pcb_PrimitiveLine.create returned falsy', {
                net: netName,
                seg,
              });
            }
          } catch (err) {
            recordError('manualTrackCreate', err, { net: netName, seg });
            result.manualTracks.push({
              net: netName,
              fromPad: `${a.des}.${a.num}`,
              toPad: `${b.des}.${b.num}`,
              segmentType: seg.segmentType,
              layer: MANUAL_TRACK_LAYER,
              startX: seg.startX,
              startY: seg.startY,
              endX: seg.endX,
              endY: seg.endY,
              lineWidth: MANUAL_TRACK_WIDTH,
              ok: false,
              error: serializeError(err),
            });
          }
        }
      }
    }

    recordStep('manualRouteCompleted', {
      targetNets: netsNeedingManual,
      segmentsAttempted: result.manualTracks.length,
      segmentsSucceeded: result.manualTracks.filter((t) => t.ok).length,
    });
  } else {
    recordStep('manualRouteDecision', {
      triggered: false,
      autoRouteFailed,
      note: 'All routable nets already have tracks after auto-routing; manual fallback skipped.',
    });
  }

  // [案例2 缺陷1a：L1 DRC] 自动布线完成后、DRC 之前：找出 J1.1（5V）焊盘中心，删除所有网络为 5V 且任一端点距该焊盘中心 <= 1 mil 的走线
  try {
    const j1Pads = Array.isArray(result.pads.J1) ? result.pads.J1 : [];
    const j1Pin1 =
      j1Pads.find((p) => String(p.num).trim() === '1' && String(p.net).trim() === '5V') || null;
    result.defects.j1Pin1Pad = j1Pin1;

    if (!j1Pin1 || !Number.isFinite(j1Pin1.x) || !Number.isFinite(j1Pin1.y)) {
      recordStep('defect1a_deleteJ1Pin1Track', {
        ok: false,
        reason: 'J1 pin 1 pad (net 5V) not found or invalid coordinates',
        j1Pads,
      });
      recordError(
        'defect1a_deleteJ1Pin1Track',
        'J1 pin 1 pad (net 5V) not found or invalid coordinates',
        { j1Pads }
      );
    } else if (
      !eda.pcb_PrimitiveLine ||
      typeof eda.pcb_PrimitiveLine.getAll !== 'function' ||
      typeof eda.pcb_PrimitiveLine.delete !== 'function'
    ) {
      recordStep('defect1a_deleteJ1Pin1Track', {
        ok: false,
        reason: 'eda.pcb_PrimitiveLine.getAll or delete unavailable',
      });
      recordError(
        'defect1a_deleteJ1Pin1Track',
        'eda.pcb_PrimitiveLine.getAll or delete is not a function'
      );
    } else {
      const rawLines = await eda.pcb_PrimitiveLine.getAll();
      const lines = Array.isArray(rawLines) ? rawLines : [];
      const matchedTracks = [];

      for (const raw of lines) {
        const st = readLineState(raw);
        const netName = st.net === undefined || st.net === null ? '' : String(st.net).trim();
        if (netName !== '5V') continue;
        const distStart = Math.hypot(st.startX - j1Pin1.x, st.startY - j1Pin1.y);
        const distEnd = Math.hypot(st.endX - j1Pin1.x, st.endY - j1Pin1.y);
        const hitStart = Number.isFinite(distStart) && distStart <= 1;
        const hitEnd = Number.isFinite(distEnd) && distEnd <= 1;
        if (hitStart || hitEnd) {
          matchedTracks.push({
            id: st.id ?? null,
            net: netName,
            layer: st.layer ?? null,
            startX: st.startX,
            startY: st.startY,
            endX: st.endX,
            endY: st.endY,
            distStartMil: Number.isFinite(distStart) ? Math.round(distStart * 1000) / 1000 : null,
            distEndMil: Number.isFinite(distEnd) ? Math.round(distEnd * 1000) / 1000 : null,
          });
        }
      }

      const tracksToDelete = matchedTracks.filter(
        (t) => t.id !== null && t.id !== undefined && t.id !== ''
      );
      const idsToDelete = tracksToDelete.map((t) => t.id);

      if (idsToDelete.length === 0) {
        recordStep('defect1a_deleteJ1Pin1Track', {
          ok: false,
          j1Pin1,
          totalLinesScanned: lines.length,
          matchedCount: matchedTracks.length,
          deletedCount: 0,
        });
        recordError(
          'defect1a_deleteJ1Pin1Track',
          'Deleted 0 tracks: no 5V track within 1 mil of J1.1 pad center found',
          { j1Pin1, totalLinesScanned: lines.length, matchedTracks }
        );
      } else {
        const delRes = await eda.pcb_PrimitiveLine.delete(idsToDelete);
        const delOk = Boolean(delRes);
        if (delOk) {
          result.defects.deletedTracks = tracksToDelete;
        }
        recordStep('defect1a_deleteJ1Pin1Track', {
          ok: delOk,
          j1Pin1,
          deletedCount: delOk ? idsToDelete.length : 0,
          deleteResult: safeJson(delRes),
          deletedTracks: tracksToDelete,
        });
        if (!delOk) {
          recordError(
            'defect1a_deleteJ1Pin1Track',
            'eda.pcb_PrimitiveLine.delete returned falsy',
            { idsToDelete, deleteResult: safeJson(delRes) }
          );
        }
      }
    }
  } catch (err) {
    recordStep('defect1a_deleteJ1Pin1Track', { ok: false, error: serializeError(err) });
    recordError('defect1a_deleteJ1Pin1Track', err);
  }

  // 12. Summarize final tracks
  result.tracksFinal = await summarizeTracks('tracksFinal');

  // 13. Run PCB DRC (detailed + boolean gate)
  await activatePcbTab('activateDocumentBeforeDrc');

  try {
    const drcRaw = await eda.pcb_Drc.checkDetailed({ includeGroups: false });
    const rawViolations = Array.isArray(drcRaw?.violations) ? drcRaw.violations : [];
    const failedItems = drcRaw?.failedItems ?? null;
    const incomplete =
      (typeof failedItems === 'number' && failedItems > 0) ||
      drcRaw?.state === 'incomplete';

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

  // 14. Save PCB document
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

  // 15. Final nets list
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
