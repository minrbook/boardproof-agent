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

function computeOutwardDirection(pin, compPins, compBodyBBox, allPins, stubLen) {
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
    if (!stubHitsOtherPin(pin, c.dir, stubLen, allPins)) {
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

function simplifyOrthoPolyline(pts) {
  const dedup = [];
  for (const pt of pts) {
    if (
      dedup.length === 0 ||
      Math.abs(dedup[dedup.length - 1][0] - pt[0]) > 1e-9 ||
      Math.abs(dedup[dedup.length - 1][1] - pt[1]) > 1e-9
    ) {
      dedup.push([pt[0], pt[1]]);
    }
  }
  if (dedup.length <= 2) return dedup;

  const cleaned = [dedup[0]];
  for (let i = 1; i < dedup.length - 1; i++) {
    const prev = cleaned[cleaned.length - 1];
    const curr = dedup[i];
    const next = dedup[i + 1];
    const sameX = Math.abs(prev[0] - curr[0]) < 1e-9 && Math.abs(curr[0] - next[0]) < 1e-9;
    const sameY = Math.abs(prev[1] - curr[1]) < 1e-9 && Math.abs(curr[1] - next[1]) < 1e-9;
    const betweenX =
      (curr[0] >= Math.min(prev[0], next[0]) - 1e-9 &&
        curr[0] <= Math.max(prev[0], next[0]) + 1e-9);
    const betweenY =
      (curr[1] >= Math.min(prev[1], next[1]) - 1e-9 &&
        curr[1] <= Math.max(prev[1], next[1]) + 1e-9);
    if ((sameX && betweenY) || (sameY && betweenX)) {
      continue;
    }
    cleaned.push(curr);
  }
  cleaned.push(dedup[dedup.length - 1]);
  return cleaned;
}

function validateOrthoPolyline(pts) {
  if (!Array.isArray(pts) || pts.length < 2) return false;
  for (let i = 0; i < pts.length - 1; i++) {
    const [x1, y1] = pts[i];
    const [x2, y2] = pts[i + 1];
    if (!isFiniteCoord(x1, y1) || !isFiniteCoord(x2, y2)) return false;
    const sameX = Math.abs(x1 - x2) < 1e-9;
    const sameY = Math.abs(y1 - y2) < 1e-9;
    if (!sameX && !sameY) return false;
    if (sameX && sameY) return false;
  }
  return true;
}

function routeLedAWire(rLedPin, r3v3Pin, dAnode, dCathode, allPins, existingStubs, stubLen) {
  const otherPins = allPins.filter((entry) => entry.pin !== rLedPin && entry.pin !== dAnode);
  const bodyMidpoints = [];
  if (r3v3Pin && isFiniteCoord(r3v3Pin.x, r3v3Pin.y)) {
    bodyMidpoints.push([(rLedPin.x + r3v3Pin.x) / 2, (rLedPin.y + r3v3Pin.y) / 2]);
  }
  if (dCathode && isFiniteCoord(dCathode.x, dCathode.y)) {
    bodyMidpoints.push([(dAnode.x + dCathode.x) / 2, (dAnode.y + dCathode.y) / 2]);
  }

  function evaluatePath(rawPts) {
    const pts = simplifyOrthoPolyline(rawPts);
    if (!validateOrthoPolyline(pts)) return null;
    let pinHits = 0;
    let bodyHits = 0;
    let stubHits = 0;
    for (let i = 0; i < pts.length - 1; i++) {
      const [x1, y1] = pts[i];
      const [x2, y2] = pts[i + 1];
      for (const op of otherPins) {
        if (pointOnOrthoSegment(op.pin.x, op.pin.y, x1, y1, x2, y2)) {
          pinHits++;
        }
      }
      for (const [mx, my] of bodyMidpoints) {
        if (pointOnOrthoSegment(mx, my, x1, y1, x2, y2)) {
          bodyHits++;
        }
      }
      for (const seg of existingStubs) {
        if (orthoSegmentsIntersect(x1, y1, x2, y2, seg[0], seg[1], seg[2], seg[3])) {
          stubHits++;
        }
      }
    }
    const bends = pts.length - 2;
    let length = 0;
    for (let i = 0; i < pts.length - 1; i++) {
      length += Math.abs(pts[i + 1][0] - pts[i][0]) + Math.abs(pts[i + 1][1] - pts[i][1]);
    }
    return { pts, pinHits, bodyHits, stubHits, bends, length };
  }

  const candidates = [];
  const ax = rLedPin.x;
  const ay = rLedPin.y;
  const bx = dAnode.x;
  const by = dAnode.y;

  // Straight line if collinear
  if (Math.abs(ax - bx) < 1e-9 || Math.abs(ay - by) < 1e-9) {
    candidates.push([[ax, ay], [bx, by]]);
  }

  // 1-bend L paths
  candidates.push(
    [[ax, ay], [bx, ay], [bx, by]],
    [[ax, ay], [ax, by], [bx, by]]
  );

  // 2-bend / detour paths around component bodies or aligned obstacles
  const offsets = [stubLen, -stubLen, stubLen * 2, -stubLen * 2];
  for (const off of offsets) {
    // Detour vertically (for horizontally aligned pins)
    candidates.push([[ax, ay], [ax, ay + off], [bx, ay + off], [bx, by]]);
    // Detour horizontally (for vertically aligned pins)
    candidates.push([[ax, ay], [ax + off, ay], [ax + off, by], [bx, by]]);
    // Step out horizontally then detour vertically then step in
    candidates.push([
      [ax, ay],
      [ax + off, ay],
      [ax + off, by + off],
      [bx + off, by + off],
      [bx + off, by],
      [bx, by],
    ]);
    candidates.push([
      [ax, ay],
      [ax + off, ay],
      [ax + off, by - off],
      [bx - off, by - off],
      [bx - off, by],
      [bx, by],
    ]);
  }

  const evaluated = candidates.map(evaluatePath).filter(Boolean);
  evaluated.sort((a, b) => {
    if (a.pinHits !== b.pinHits) return a.pinHits - b.pinHits;
    if (a.bodyHits !== b.bodyHits) return a.bodyHits - b.bodyHits;
    if (a.stubHits !== b.stubHits) return a.stubHits - b.stubHits;
    if (a.bends !== b.bends) return a.bends - b.bends;
    return a.length - b.length;
  });

  const best = evaluated[0] || null;
  if (!best) return null;
  const flat = [];
  for (const [x, y] of best.pts) {
    flat.push(x, y);
  }
  return {
    line: flat,
    bends: best.bends,
    pinHits: best.pinHits,
    bodyHits: best.bodyHits,
    stubHits: best.stubHits,
  };
}

function classifyU1PinName(rawName) {
  const n = String(rawName || '').trim().toUpperCase();
  if (!n) return null;
  const hasGnd = n.includes('GND') || n.includes('ADJ');
  const hasVout =
    n === 'VOUT' ||
    n === 'OUT' ||
    n === 'VO' ||
    n === 'V_OUT' ||
    n === 'OUTPUT' ||
    /(^|[^A-Z])VOUT([^A-Z]|$)/.test(n) ||
    /(^|[^A-Z])OUT([^A-Z]|$)/.test(n);
  const hasVin =
    n === 'VIN' ||
    n === 'IN' ||
    n === 'VI' ||
    n === 'V_IN' ||
    n === 'INPUT' ||
    /(^|[^A-Z])VIN([^A-Z]|$)/.test(n) ||
    /(^|[^A-Z])IN([^A-Z]|$)/.test(n);

  const matches = [];
  if (hasVin) matches.push('VIN');
  if (hasVout) matches.push('VOUT');
  if (hasGnd) matches.push('GND');
  return matches.length === 1 ? matches[0] : null;
}

function classifyCapPinName(rawName) {
  const n = String(rawName || '').trim().toUpperCase();
  if (!n) return null;
  const isPos = n === '+' || n.includes('+') || n === 'POS' || n === 'A' || n === 'ANODE';
  const isNeg = n === '-' || n.includes('-') || n === 'NEG' || n === 'K' || n === 'CATHODE';
  if (isPos && !isNeg) return '+';
  if (isNeg && !isPos) return '-';
  return null;
}

function classifyLedPinName(rawName) {
  const n = String(rawName || '').trim().toUpperCase();
  if (!n) return null;
  const isAnode =
    n === 'A' ||
    n === '+' ||
    n.includes('+') ||
    n.includes('ANODE') ||
    /(^|[^A-Z])A([^A-Z]|$)/.test(n);
  const isCathode =
    n === 'K' ||
    n === '-' ||
    n.includes('-') ||
    n.includes('CATHODE') ||
    /(^|[^A-Z])K([^A-Z]|$)/.test(n);
  if (isAnode && !isCathode) return 'A';
  if (isCathode && !isAnode) return 'K';
  return null;
}

function parseNetlistSummary(fileName, fileSize, netlistText) {
  const text = typeof netlistText === 'string' ? netlistText : String(netlistText ?? '');
  const summary = {
    fileName: fileName || null,
    size: typeof fileSize === 'number' ? fileSize : text.length,
    parsed: false,
  };

  let parsedJson = null;
  try {
    parsedJson = JSON.parse(text);
  } catch (e) {
    summary.parseError = `Invalid JSON: ${errToObj(e).message}`;
    summary.preview = text.slice(0, 2000);
    return summary;
  }

  if (!parsedJson || typeof parsedJson !== 'object' || Array.isArray(parsedJson)) {
    summary.parseError = 'Unsupported .enet format: top-level JSON must be an object';
    summary.preview = text.slice(0, 2000);
    return summary;
  }

  summary.topKeys = Object.keys(parsedJson).slice(0, 30);

  const components = parsedJson.components;
  if (!components || typeof components !== 'object' || Array.isArray(components)) {
    summary.parseError = 'Unsupported .enet format: missing object field "components"';
    summary.preview = text.slice(0, 2000);
    return summary;
  }

  const compEntries = Object.entries(components);
  if (compEntries.length === 0) {
    summary.parseError = 'Unsupported .enet format: "components" is empty';
    summary.preview = text.slice(0, 2000);
    return summary;
  }

  const netMap = {};
  const parseErrors = [];
  const addNetPin = (netName, pinRef) => {
    const cleanNet = String(netName || '').trim();
    if (!cleanNet) return;
    if (!netMap[cleanNet]) netMap[cleanNet] = [];
    if (!netMap[cleanNet].includes(pinRef)) netMap[cleanNet].push(pinRef);
  };

  for (const [compKey, comp] of compEntries) {
    if (!comp || typeof comp !== 'object' || Array.isArray(comp)) {
      parseErrors.push(`Component "${compKey}" is not an object`);
      continue;
    }
    const props = comp.props;
    if (!props || typeof props !== 'object' || Array.isArray(props)) {
      parseErrors.push(`Component "${compKey}" missing object field "props"`);
      continue;
    }
    const des = typeof props.Designator === 'string' ? props.Designator.trim() : '';
    if (!des) {
      parseErrors.push(`Component "${compKey}" missing non-empty props.Designator`);
      continue;
    }
    const pinInfoMap = comp.pinInfoMap;
    if (!pinInfoMap || typeof pinInfoMap !== 'object' || Array.isArray(pinInfoMap)) {
      parseErrors.push(`Component "${des}" (${compKey}) missing object field "pinInfoMap"`);
      continue;
    }

    for (const [pk, info] of Object.entries(pinInfoMap)) {
      if (!info || typeof info !== 'object' || Array.isArray(info)) {
        parseErrors.push(`Component "${des}" (${compKey}) pinInfoMap["${pk}"] is not an object`);
        continue;
      }
      const rawNum = info.number;
      const pinNum =
        typeof rawNum === 'string' || (typeof rawNum === 'number' && Number.isFinite(rawNum))
          ? String(rawNum).trim()
          : '';
      if (!pinNum) {
        parseErrors.push(
          `Component "${des}" (${compKey}) pinInfoMap["${pk}"] missing non-empty info.number`
        );
        continue;
      }
      if (info.net !== undefined && info.net !== null && typeof info.net !== 'string') {
        parseErrors.push(
          `Component "${des}" (${compKey}) pin "${pinNum}" has non-string info.net`
        );
        continue;
      }
      if (typeof info.net === 'string' && info.net.trim()) {
        addNetPin(info.net, `${des}.${pinNum}`);
      }
    }
  }

  if (parseErrors.length > 0) {
    summary.parsed = false;
    summary.parseError = parseErrors.join('; ');
    summary.parseErrors = parseErrors;
    summary.preview = text.slice(0, 2000);
    return summary;
  }

  const netNames = Object.keys(netMap).sort();
  if (netNames.length > 0) {
    const sortedNets = {};
    for (const k of netNames) {
      sortedNets[k] = netMap[k].sort();
    }
    summary.parsed = true;
    summary.nets = sortedNets;
  } else {
    summary.parsed = false;
    summary.parseError = 'No connected nets extracted from components.*.pinInfoMap';
    summary.preview = text.slice(0, 2000);
  }
  return summary;
}

function buildExpectedNetsFromTasks(stubTasks, directWireTasks) {
  const expected = {};
  const pinToNet = {};
  const derivationErrors = [];

  const addPinRef = (netName, designator, pin, source) => {
    const cleanNet = typeof netName === 'string' ? netName.trim() : '';
    const cleanDes = typeof designator === 'string' ? designator.trim() : '';
    const rawPinNum = pin && pin.pinNumber;
    const cleanPinNum =
      typeof rawPinNum === 'string' || (typeof rawPinNum === 'number' && Number.isFinite(rawPinNum))
        ? String(rawPinNum).trim()
        : '';
    if (!cleanNet || !cleanDes || !cleanPinNum) {
      derivationErrors.push(
        `Invalid ${source} entry: net="${cleanNet}", designator="${cleanDes}", pinNumber="${cleanPinNum}"`
      );
      return;
    }
    const pinRef = `${cleanDes}.${cleanPinNum}`;
    if (pinToNet[pinRef] && pinToNet[pinRef] !== cleanNet) {
      derivationErrors.push(
        `Conflicting nets for ${pinRef}: "${pinToNet[pinRef]}" vs "${cleanNet}"`
      );
      return;
    }
    pinToNet[pinRef] = cleanNet;
    if (!expected[cleanNet]) expected[cleanNet] = [];
    if (!expected[cleanNet].includes(pinRef)) {
      expected[cleanNet].push(pinRef);
    }
  };

  for (const task of Array.isArray(stubTasks) ? stubTasks : []) {
    if (!task || typeof task !== 'object') {
      derivationErrors.push('Invalid stubTask entry: not an object');
      continue;
    }
    addPinRef(task.net, task.designator, task.pin, 'stubTask');
  }

  for (const task of Array.isArray(directWireTasks) ? directWireTasks : []) {
    if (!task || typeof task !== 'object') {
      derivationErrors.push('Invalid directWireTask entry: not an object');
      continue;
    }
    const endpoints = Array.isArray(task.endpoints) ? task.endpoints : [];
    if (endpoints.length < 2) {
      derivationErrors.push(
        `Invalid directWireTask for net "${task.net || ''}": fewer than 2 endpoints`
      );
      continue;
    }
    for (const ep of endpoints) {
      addPinRef(task.net, ep && ep.designator, ep && ep.pin, 'directWireTask');
    }
  }

  const sortedExpected = {};
  for (const netName of Object.keys(expected).sort()) {
    sortedExpected[netName] = expected[netName].sort();
  }
  return { expectedNets: sortedExpected, derivationErrors };
}

function verifyNetlistSummary(summary, expectedNets, derivationErrors) {
  const safeExpected = expectedNets && typeof expectedNets === 'object' ? expectedNets : {};
  const derivErrs = Array.isArray(derivationErrors) ? derivationErrors : [];
  const expectedNames = Object.keys(safeExpected).sort();

  if (!summary || !summary.parsed || !summary.nets || typeof summary.nets !== 'object') {
    return {
      ok: false,
      reason: 'netlist_not_parsed',
      parseError: summary && summary.parseError ? summary.parseError : 'netlist_not_parsed',
      derivationErrors: derivErrs,
      expected: safeExpected,
      actual: {},
      expectedNets: safeExpected,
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
    (n) => !Object.prototype.hasOwnProperty.call(safeExpected, n)
  );

  const allNetNames = Array.from(new Set([...expectedNames, ...actualNames])).sort();
  const perNet = {};
  let allNetsMatch = true;
  for (const netName of allNetNames) {
    const expected = Array.isArray(safeExpected[netName])
      ? Array.from(new Set(safeExpected[netName].map((s) => String(s).trim()))).sort()
      : [];
    const actual = Array.isArray(actualNets[netName])
      ? Array.from(new Set(actualNets[netName].map((s) => String(s).trim()))).sort()
      : [];
    const missingMembers = expected.filter((m) => !actual.includes(m));
    const extraMembers = actual.filter((m) => !expected.includes(m));
    const exactMatch =
      Object.prototype.hasOwnProperty.call(safeExpected, netName) &&
      Object.prototype.hasOwnProperty.call(actualNets, netName) &&
      missingMembers.length === 0 &&
      extraMembers.length === 0;
    if (!exactMatch) allNetsMatch = false;
    perNet[netName] = {
      exactMatch,
      expected,
      actual,
      missingMembers,
      extraMembers,
    };
  }

  let ok = missingNets.length === 0 && extraNets.length === 0 && allNetsMatch;
  let reason = null;
  if (derivErrs.length > 0) {
    ok = false;
    reason = 'expected_netlist_derivation_failed';
  } else if (expectedNames.length === 0) {
    ok = false;
    reason = 'expected_netlist_empty';
  } else if (!ok) {
    reason = 'netlist_mismatch';
  }

  return {
    ok,
    reason,
    derivationErrors: derivErrs,
    expected: safeExpected,
    actual: actualNets,
    expectedNets: safeExpected,
    actualNetNames: actualNames,
    missingNets,
    extraNets,
    perNet,
  };
}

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

  // [案例2 缺陷2：L3] 加入 C97885（Murata GRM188R60G106ME47D，10µF 4V X5R 0603）供 C1 使用；C2 仍用 C15850
  const uniqueLcscIds = ['C492401', 'C97885', 'C15850', 'C2891839', 'C21190', 'C2286'];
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
  // [案例2] 项目名与描述同步为案例 2（确定性阻断）
  const PROJECT_NAME = 'case2_pwr_led_defect';
  const PROJECT_DESC =
    'BoardProof case 2 - 5V to 3.3V indicator board (deterministic defect case, Apache-2.0)';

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
  // Step 3: Place 6 Components, Read Pin Geometries, Wire & Place Net Flags
  // =========================================================================
  const BASE_Y = 550; // 修正：A4 图页在 x 0..1170, y 0..825（y 向上，标题栏在右下角）（执行器改动）
  const SPACING = 300; // 修正：压缩版图以落入 A4 图框（执行器改动）
  const STUB_LEN = 60;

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

  // Batch 1: Place J1, C1, U1, C2, D1 first so we can inspect D1's pin orientation before placing R1
  await placeComponent('J1', 'C492401', 150, BASE_Y, 0);
  // [案例2 缺陷2：L3] C1 改用立创 C97885（4V 额定电压，低于 5V 供电）；C2 仍为 C15850
  await placeComponent('C1', 'C97885', 400, BASE_Y, 0);
  await placeComponent('U1', 'C2891839', 700, BASE_Y, 0);
  await placeComponent('C2', 'C15850', 1000, BASE_Y, 0);
  await placeComponent('D1', 'C2286', 500, BASE_Y - 300, 0);

  // Wait for Source API writes to take effect before reading geometry
  await sleep(1500);

  for (const des of ['J1', 'C1', 'U1', 'C2', 'D1']) {
    await readComponentGeometry(des);
  }

  // Determine D1 polarity (Anode A / Cathode K) strictly by pinName without guessing
  let dAnode = null;
  let dCathode = null;
  {
    const dPins = (compMeta.D1 && compMeta.D1.rawPins) || [];
    const classified = dPins.map((p) => ({ pin: p, role: classifyLedPinName(p.pinName) }));
    const aMatches = classified.filter((c) => c.role === 'A').map((c) => c.pin);
    const kMatches = classified.filter((c) => c.role === 'K').map((c) => c.pin);

    let dPolarityNote = null;
    if (aMatches.length === 1 && kMatches.length === 1) {
      dAnode = aMatches[0];
      dCathode = kMatches[0];
      dPolarityNote = 'matched_both_pinName';
    } else if (dPins.length === 2 && aMatches.length === 1 && kMatches.length === 0) {
      dAnode = aMatches[0];
      dCathode = dPins.find((p) => p !== dAnode) || null;
      dPolarityNote = 'matched_A_inferred_K';
    } else if (dPins.length === 2 && kMatches.length === 1 && aMatches.length === 0) {
      dCathode = kMatches[0];
      dAnode = dPins.find((p) => p !== dCathode) || null;
      dPolarityNote = 'matched_K_inferred_A';
    } else {
      dPolarityNote = 'unrecognized_polarity';
      addError('matchPins:D1', 'Cannot determine LED D1 anode/cathode polarity from pinName', {
        pins: result.components.D1 ? result.components.D1.pins : [],
      });
    }

    if (result.components.D1) {
      result.components.D1.pinMapping = {
        polarityNote: dPolarityNote,
        anode: dAnode ? { pinNumber: dAnode.pinNumber, pinName: dAnode.pinName } : null,
        cathode: dCathode ? { pinNumber: dCathode.pinNumber, pinName: dCathode.pinName } : null,
      };
    }
    addStep('matchPins:D1', {
      polarityNote: dPolarityNote,
      anode: dAnode ? { pinNumber: dAnode.pinNumber, pinName: dAnode.pinName, x: dAnode.x, y: dAnode.y } : null,
      cathode: dCathode ? { pinNumber: dCathode.pinNumber, pinName: dCathode.pinName, x: dCathode.x, y: dCathode.y } : null,
    });
  }

  // Choose R1 position so R1 and D1 align collinearly with D1's anode facing R1 (spacing >= 500 >= 300)
  let r1X = 800; // 2300 (between C2 at 1800 and D1 at 2800)
  let r1Y = BASE_Y;
  let r1PlacementReason = 'default_left_of_D1';
  if (
    dAnode &&
    dCathode &&
    isFiniteCoord(dAnode.x, dAnode.y) &&
    isFiniteCoord(dCathode.x, dCathode.y)
  ) {
    const dx = dAnode.x - dCathode.x;
    const dy = dAnode.y - dCathode.y;
    const d1AnchorX = 500; // 2800
    if (Math.abs(dx) >= Math.abs(dy)) {
      r1Y = dAnode.y;
      if (dx <= 0) {
        r1X = d1AnchorX - SPACING; // 2300 (anode on left of D1)
        r1PlacementReason = 'D1_horizontal_anode_left';
      } else {
        r1X = d1AnchorX + SPACING; // 3300 (anode on right of D1)
        r1PlacementReason = 'D1_horizontal_anode_right';
      }
    } else {
      r1X = dAnode.x;
      if (dy >= 0) {
        r1Y = BASE_Y + SPACING; // 1300 (anode on +y side of D1)
        r1PlacementReason = 'D1_vertical_anode_plusY';
      } else {
        r1Y = BASE_Y - SPACING; // 300 (anode on -y side of D1)
        r1PlacementReason = 'D1_vertical_anode_minusY';
      }
    }
  }
  addStep('planR1Position', { r1X, r1Y, reason: r1PlacementReason });

  await placeComponent('R1', 'C21190', r1X, r1Y, 0);
  await sleep(1500);
  await readComponentGeometry('R1');

  // Collect all placed pins for global collision checking
  const allPins = [];
  for (const des of ['J1', 'C1', 'U1', 'C2', 'R1', 'D1']) {
    const meta = compMeta[des];
    if (!meta || !Array.isArray(meta.rawPins)) continue;
    for (const p of meta.rawPins) {
      if (isFiniteCoord(p.x, p.y)) {
        allPins.push({ designator: des, pin: p });
      }
    }
  }

  // Build stub-wire tasks (5V / 3V3 / GND) and direct LED_A task
  const stubTasks = [];

  // J1: pin 1 -> 5V, pin 2 -> GND
  {
    const pins = (compMeta.J1 && compMeta.J1.rawPins) || [];
    const p1 = pins.find((p) => String(p.pinNumber).trim() === '1');
    const p2 = pins.find((p) => String(p.pinNumber).trim() === '2');
    if (p1 && p2) {
      stubTasks.push({ designator: 'J1', pin: p1, net: '5V' });
      stubTasks.push({ designator: 'J1', pin: p2, net: 'GND' });
      result.components.J1.pinMapping = {
        '5V': { pinNumber: p1.pinNumber, pinName: p1.pinName },
        GND: { pinNumber: p2.pinNumber, pinName: p2.pinName },
      };
      addStep('matchPins:J1', { ok: true, mapping: result.components.J1.pinMapping });
    } else {
      addError('matchPins:J1', 'Could not match J1 pinNumber 1 and 2', {
        pins: result.components.J1 ? result.components.J1.pins : [],
      });
    }
  }

  // C1 (+ -> 5V, - -> GND) and C2 (+ -> 3V3, - -> GND)
  for (const [des, posNet] of [
    ['C1', '5V'],
    ['C2', '3V3'],
  ]) {
    const pins = (compMeta[des] && compMeta[des].rawPins) || [];
    const classified = pins.map((p) => ({ pin: p, role: classifyCapPinName(p.pinName) }));
    const posMatches = classified.filter((c) => c.role === '+').map((c) => c.pin);
    const negMatches = classified.filter((c) => c.role === '-').map((c) => c.pin);

    let posPin = null;
    let negPin = null;
    let polaritySource = null;

    if (posMatches.length === 1 && negMatches.length === 1) {
      posPin = posMatches[0];
      negPin = negMatches[0];
      polaritySource = 'pinName';
    } else if (pins.length === 2 && posMatches.length === 1 && negMatches.length === 0) {
      posPin = posMatches[0];
      negPin = pins.find((p) => p !== posPin) || null;
      polaritySource = 'pinName_pos_inferred_neg';
    } else if (pins.length === 2 && negMatches.length === 1 && posMatches.length === 0) {
      negPin = negMatches[0];
      posPin = pins.find((p) => p !== negPin) || null;
      polaritySource = 'pinName_neg_inferred_pos';
    } else {
      // Per spec: if capacitor polarity cannot be determined from pinName, use pin 1 as +
      posPin = pins.find((p) => String(p.pinNumber).trim() === '1') || null;
      negPin = pins.find((p) => String(p.pinNumber).trim() === '2') || null;
      polaritySource = 'default_pin1_plus';
    }

    if (posPin && negPin) {
      stubTasks.push({ designator: des, pin: posPin, net: posNet });
      stubTasks.push({ designator: des, pin: negPin, net: 'GND' });
      result.components[des].pinMapping = {
        polaritySource,
        [posNet]: { pinNumber: posPin.pinNumber, pinName: posPin.pinName },
        GND: { pinNumber: negPin.pinNumber, pinName: negPin.pinName },
      };
      addStep(`matchPins:${des}`, { ok: true, mapping: result.components[des].pinMapping });
    } else {
      addError(`matchPins:${des}`, `Could not match ${des} pins`, {
        pins: result.components[des] ? result.components[des].pins : [],
      });
    }
  }

  // U1 (AMS1117-3.3): strictly match by pinName (VIN -> 5V, VOUT -> 3V3, GND -> GND)
  {
    const pins = (compMeta.U1 && compMeta.U1.rawPins) || [];
    const vinPins = [];
    const voutPins = [];
    const gndPins = [];
    const unknownPins = [];

    for (const p of pins) {
      const role = classifyU1PinName(p.pinName);
      if (role === 'VIN') vinPins.push(p);
      else if (role === 'VOUT') voutPins.push(p);
      else if (role === 'GND') gndPins.push(p);
      else unknownPins.push(p);
    }

    if (vinPins.length === 0 || voutPins.length === 0 || gndPins.length === 0) {
      addError(
        'matchPins:U1',
        'Failed to match VIN/VOUT/GND on U1 by pinName; skipping U1 wiring',
        {
          allPins: result.components.U1 ? result.components.U1.pins : [],
          matched: {
            VIN: vinPins.map((p) => ({ pinNumber: p.pinNumber, pinName: p.pinName })),
            VOUT: voutPins.map((p) => ({ pinNumber: p.pinNumber, pinName: p.pinName })),
            GND: gndPins.map((p) => ({ pinNumber: p.pinNumber, pinName: p.pinName })),
            unknown: unknownPins.map((p) => ({ pinNumber: p.pinNumber, pinName: p.pinName })),
          },
        }
      );
      if (result.components.U1) {
        result.components.U1.pinMapping = { ok: false, skipped: true };
      }
      addStep('matchPins:U1', { ok: false, skipped: true });
    } else {
      if (unknownPins.length > 0) {
        addError('matchPins:U1', 'U1 has unrecognized extra pin(s); left unwired', {
          unknownPins: unknownPins.map((p) => ({ pinNumber: p.pinNumber, pinName: p.pinName })),
          allPins: result.components.U1 ? result.components.U1.pins : [],
        });
      }
      for (const p of vinPins) stubTasks.push({ designator: 'U1', pin: p, net: '5V' });
      for (const p of voutPins) stubTasks.push({ designator: 'U1', pin: p, net: '3V3' });
      // [案例2 缺陷3：L2] U1 地脚（ADJ/GND）接到 LED_A 网络而非 GND（非 GND 网络标识按 Power 类型处理）
      for (const p of gndPins) stubTasks.push({ designator: 'U1', pin: p, net: 'LED_A' });
      result.components.U1.pinMapping = {
        ok: true,
        '5V': vinPins.map((p) => ({ pinNumber: p.pinNumber, pinName: p.pinName })),
        '3V3': voutPins.map((p) => ({ pinNumber: p.pinNumber, pinName: p.pinName })),
        // [案例2 缺陷3：L2] pinMapping 同步记录 U1 地脚接到 LED_A
        LED_A: gndPins.map((p) => ({ pinNumber: p.pinNumber, pinName: p.pinName })),
        unmatched: unknownPins.map((p) => ({ pinNumber: p.pinNumber, pinName: p.pinName })),
      };
      addStep('matchPins:U1', { ok: true, mapping: result.components.U1.pinMapping });
    }
  }

  // R1: match pinNumber 1 & 2; pin closer to D1 anode -> LED_A, other -> 3V3
  let rLedPin = null;
  let r3v3Pin = null;
  {
    const pins = (compMeta.R1 && compMeta.R1.rawPins) || [];
    const p1 = pins.find((p) => String(p.pinNumber).trim() === '1');
    const p2 = pins.find((p) => String(p.pinNumber).trim() === '2');
    if (p1 && p2) {
      if (dAnode && isFiniteCoord(dAnode.x, dAnode.y) && isFiniteCoord(p1.x, p1.y) && isFiniteCoord(p2.x, p2.y)) {
        const d1 = Math.abs(p1.x - dAnode.x) + Math.abs(p1.y - dAnode.y);
        const d2 = Math.abs(p2.x - dAnode.x) + Math.abs(p2.y - dAnode.y);
        if (d1 <= d2) {
          rLedPin = p1;
          r3v3Pin = p2;
        } else {
          rLedPin = p2;
          r3v3Pin = p1;
        }
      } else {
        r3v3Pin = p1;
        rLedPin = p2;
      }
      stubTasks.push({ designator: 'R1', pin: r3v3Pin, net: '3V3' });
      result.components.R1.pinMapping = {
        '3V3': { pinNumber: r3v3Pin.pinNumber, pinName: r3v3Pin.pinName },
        LED_A: { pinNumber: rLedPin.pinNumber, pinName: rLedPin.pinName },
      };
      addStep('matchPins:R1', { ok: true, mapping: result.components.R1.pinMapping });
    } else {
      addError('matchPins:R1', 'Could not match R1 pinNumber 1 and 2', {
        pins: result.components.R1 ? result.components.R1.pins : [],
      });
    }
  }

  // D1 cathode -> GND (only if D1 polarity was determined)
  if (dCathode) {
    stubTasks.push({ designator: 'D1', pin: dCathode, net: 'GND' });
  }

  // Execute stub wires + net flags for 5V / 3V3 / GND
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
      STUB_LEN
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

    // Add net flag at exact end of stub wire (rotation = 0)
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

  // Direct wire tasks (shared between direct wire drawing and design-intent netlist derivation)
  const directWireTasks = [
    {
      net: 'LED_A',
      endpoints: [
        { designator: 'R1', pin: rLedPin },
        { designator: 'D1', pin: dAnode },
      ],
    },
  ];

  // Draw direct orthogonal wire for LED_A between R1 and D1 anode
  const ledATask = directWireTasks[0];
  const ledAFrom = ledATask.endpoints[0];
  const ledATo = ledATask.endpoints[1];
  if (
    ledAFrom.pin &&
    ledATo.pin &&
    isFiniteCoord(ledAFrom.pin.x, ledAFrom.pin.y) &&
    isFiniteCoord(ledATo.pin.x, ledATo.pin.y)
  ) {
    const routed = routeLedAWire(
      ledAFrom.pin,
      r3v3Pin,
      ledATo.pin,
      dCathode,
      allPins,
      existingStubSegments,
      STUB_LEN
    );
    const fromLabel = `${ledAFrom.designator}.${ledAFrom.pin.pinNumber} -> ${ledATo.designator}.${ledATo.pin.pinNumber}(${ledATo.pin.pinName || ''})`;
    if (!routed) {
      addError('routeLedA', `Failed to build valid orthogonal wire for ${fromLabel}`, {
        rLedPin: [ledAFrom.pin.x, ledAFrom.pin.y],
        dAnode: [ledATo.pin.x, ledATo.pin.y],
      });
    } else {
      addStep('routeLedA', {
        from: fromLabel,
        line: routed.line,
        bends: routed.bends,
        pinHits: routed.pinHits,
        bodyHits: routed.bodyHits,
        stubHits: routed.stubHits,
      });
      if (routed.pinHits > 0) {
        addError('routeLedA', 'LED_A wire still crosses another pin', routed);
      }
      try {
        const wireRes = await eda.sch_SourcePrimitiveWire.add({
          projectId,
          schematicName,
          pageName,
          line: routed.line,
          net: ledATask.net,
        });
        result.wires.push({
          net: ledATask.net,
          from: fromLabel,
          line: routed.line,
          result: wireRes,
        });
        if (!wireRes || !wireRes.ok) {
          addError('addWire:LED_A', 'LED_A wire add failed', { line: routed.line, wireRes });
        }
      } catch (e) {
        const eo = errToObj(e);
        result.wires.push({
          net: ledATask.net,
          from: fromLabel,
          line: routed.line,
          result: { ok: false, error: eo },
        });
        addError('addWire:LED_A', 'LED_A wire add exception', eo);
      }
    }
  } else {
    addError('routeLedA', 'Skipped LED_A direct wire due to missing R1 pin or D1 anode', {
      hasRLedPin: Boolean(ledAFrom.pin),
      hasDAnode: Boolean(ledATo.pin),
    });
  }

  // =========================================================================
  // Step 4: Wait 1.5s, Verify NetFlags, Open Page, Consistent, DRC, Netlist, BOM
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

  // [案例2 缺陷1b：L1 BOM] 打开原理图并同步一致后清空 R1 的立创编号（Supplier Part 置空），其余属性不动，并保存文档
  try {
    const r1SourceId = result.components.R1 ? result.components.R1.primitiveId : null;
    let r1Target = null;
    let matchedVia = null;

    if (eda.sch_PrimitiveComponent && typeof eda.sch_PrimitiveComponent.getAll === 'function') {
      const findR1Res = await retryAsync(
        async () => {
          const comps = await eda.sch_PrimitiveComponent.getAll();
          if (!Array.isArray(comps)) return null;
          const byId = r1SourceId
            ? comps.find((c) => {
                if (!c) return false;
                const pid =
                  typeof c.getState_PrimitiveId === 'function'
                    ? c.getState_PrimitiveId()
                    : c.primitiveId;
                return pid === r1SourceId;
              })
            : null;
          if (byId) return byId;
          return (
            comps.find((c) => {
              if (!c) return false;
              const des =
                typeof c.getState_Designator === 'function'
                  ? c.getState_Designator()
                  : c.designator;
              return String(des || '').trim() === 'R1';
            }) || null
          );
        },
        { maxAttempts: 10, delayMs: 500, isValid: (v) => Boolean(v) }
      );
      if (findR1Res.ok && findR1Res.value) {
        const found = findR1Res.value;
        const foundId =
          typeof found.getState_PrimitiveId === 'function'
            ? found.getState_PrimitiveId()
            : found.primitiveId;
        r1Target = foundId || found;
        matchedVia = foundId ? 'getAll_primitiveId' : 'getAll_object';
      }
    }

    if (!r1Target && r1SourceId) {
      r1Target = r1SourceId;
      matchedVia = 'sourcePrimitiveId';
    }

    if (!r1Target) {
      addStep('clearR1SupplierId', { ok: false, reason: 'R1 primitiveId/object not found' });
      addError('clearR1SupplierId', 'Cannot clear R1 supplierId: R1 not found');
    } else {
      // [案例2 缺陷1b：L1 BOM] 实测 supplierId: null / '' 不生效（读回仍为 C21190），改用 otherProperty 覆盖 Supplier Part
      const modRes = await eda.sch_PrimitiveComponent.modify(r1Target, {
        otherProperty: { 'Supplier Part': '' },
      });
      const afterSupplierId =
        modRes && typeof modRes === 'object'
          ? typeof modRes.getState_SupplierId === 'function'
            ? modRes.getState_SupplierId()
            : modRes.supplierId
          : undefined;
      // [案例2 缺陷1b：L1 BOM] 读回必须为空，否则视为缺陷未施加
      const modOk = Boolean(modRes) && (afterSupplierId === '' || afterSupplierId === null);
      addStep('clearR1SupplierId', {
        ok: modOk,
        matchedVia,
        r1SourceId,
        r1TargetId: typeof r1Target === 'string' ? r1Target : null,
        afterSupplierId: afterSupplierId === undefined ? null : afterSupplierId,
      });
      if (!modOk) {
        addError('clearR1SupplierId', 'R1 Supplier Part not cleared (modify returned falsy or read-back not empty)', {
          matchedVia,
          r1SourceId,
        });
      } else if (eda.sch_Document && typeof eda.sch_Document.save === 'function') {
        const saved = await eda.sch_Document.save();
        addStep('saveSchematicAfterClearR1SupplierId', { ok: Boolean(saved), saved });
        if (!saved) {
          addError(
            'saveSchematicAfterClearR1SupplierId',
            'eda.sch_Document.save() returned falsy after clearing R1 supplierId',
            { saved }
          );
        }
      }
    }
  } catch (e) {
    const eo = errToObj(e);
    addStep('clearR1SupplierId', { ok: false, error: eo });
    addError('clearR1SupplierId', 'Exception clearing R1 supplierId', eo);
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

  // Export Netlist (JLCEDA JSON) and strictly verify against runtime-derived design-intent netlist
  // [案例2] 由 stubTasks 与 directWireTasks 推导的设计意图网表反映本脚本实际画出的带缺陷连接
  // （含缺陷 3：U1 ADJ/GND 并入 LED_A 而非 GND；缺陷 1b/2 不改变连接关系）
  const { expectedNets, derivationErrors } = buildExpectedNetsFromTasks(stubTasks, directWireTasks);
  try {
    // [案例2] 导出网表名同步为 case2
    const netlistFile = await eda.sch_ManufactureData.getNetlistFile('case2', 'JLCEDA');
    if (netlistFile) {
      const netlistText = await netlistFile.text();
      result.netlistSummary = parseNetlistSummary(netlistFile.name, netlistFile.size, netlistText);
      const netlistVerification = verifyNetlistSummary(
        result.netlistSummary,
        expectedNets,
        derivationErrors
      );
      result.netlistSummary.verification = netlistVerification;

      addStep('getNetlistFile', {
        ok: true,
        name: netlistFile.name,
        size: netlistFile.size,
        parsed: result.netlistSummary.parsed,
        netCount: result.netlistSummary.nets ? Object.keys(result.netlistSummary.nets).length : 0,
        parseError: result.netlistSummary.parseError || undefined,
      });
      addStep('verifyNetlist', netlistVerification);
      if (!result.netlistSummary.parsed) {
        addError(
          'verifyNetlist',
          `Failed to parse exported netlist: ${result.netlistSummary.parseError || 'unknown reason'}`,
          netlistVerification
        );
      } else if (!netlistVerification.ok) {
        addError(
          'verifyNetlist',
          'Exported netlist does not strictly match derived design-intent nets and pin member sets',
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
    // [案例2] 导出 BOM 名同步为 case2_bom
    const bomFile = await eda.sch_ManufactureData.getBomFile('case2_bom', 'csv');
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
