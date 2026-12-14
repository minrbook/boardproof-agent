// 共享网表解析、期望网表推导与严格比对函数。
// 本文件在构建时内联到各案例的 01_create_schematic.js 脚本中。
// 依赖宿主脚本已定义的 errToObj(err) 辅助函数。
// 约束：目标脚本以单文件顶层执行，本文件不得使用 import / require / export。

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
