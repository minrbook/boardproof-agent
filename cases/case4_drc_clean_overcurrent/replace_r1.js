// Executed by eco.py in the CLI session opened on the new engineering copy.
async function openDocument(uuid) {
  const tab = await eda.dmt_EditorControl.openDocument(uuid);
  if (!tab || !(await eda.dmt_EditorControl.waitForDocumentReady(tab))) {
    throw new Error('文档未就绪');
  }
}

async function netlist() {
  if (!(await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 }))) {
    throw new Error('等待原理图网表刷新超时');
  }
  const file = await eda.sch_ManufactureData.getNetlistFile('case4', 'JLCEDA');
  const data = JSON.parse(await file.text());
  return Object.values(data.components).map(({ props, pinInfoMap }) => ({
    designator: props.Designator,
    part: props['Supplier Part'],
    model: props['Manufacturer Part'],
    footprint: props.Footprint,
    pins: Object.values(pinInfoMap).map(({ number, net }) => [number, net ?? '']).sort(),
  })).sort((a, b) => a.designator.localeCompare(b.designator));
}

async function pcbSnapshot() {
  const components = await eda.pcb_PrimitiveComponent.getAll();
  const lines = await eda.pcb_PrimitiveLine.getAll();
  const placements = components.map((c) => [c.getState_Designator(), c.getState_Layer(),
    c.getState_X(), c.getState_Y(), c.getState_Rotation()]).sort();
  const tracks = lines.map((l) => [l.getState_Net(), l.getState_Layer(),
    l.getState_StartX(), l.getState_StartY(), l.getState_EndX(), l.getState_EndY(),
    l.getState_LineWidth()]).sort();
  if (!placements.length || !tracks.length) throw new Error('PCB 摆位或走线采集为空');
  return { placements, tracks };
}

let schematics = [];
let pcbs = [];
for (let attempt = 0; attempt < 30; attempt += 1) {
  await eda.dmt_Project.waitForReady();
  schematics = await eda.dmt_Schematic.getAllSchematicsInfo();
  pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
  if (schematics?.length && pcbs?.length) break;
  await new Promise((resolve) => setTimeout(resolve, 500));
}
if (schematics.length !== 1 || schematics[0].page.length !== 1 || pcbs.length !== 1) {
  throw new Error('本修复仅适用于单页、单 PCB 的案例工程');
}
const [schematic] = schematics;
const [page] = schematic.page;
const [pcb] = pcbs;
await openDocument(pcb.uuid);
const geometryBefore = await pcbSnapshot();
await openDocument(page.uuid);
const project = await eda.dmt_Project.getCurrentProjectInfo();
const before = await netlist();
const old = before.find((item) => item.designator === 'R1');
if (old?.part !== options.oldPart) throw new Error(`R1 原料号不符：${old?.part}`);

const identity = { projectId: project.uuid, schematicName: schematic.name, pageName: page.name };
const component = await eda.sch_SourcePrimitiveComponent.get({ ...identity, designator: 'R1' });
if (!component.ok || !component.value.primitiveId) throw new Error(JSON.stringify(component));
const library = await eda.lib_LibrariesList.getSystemLibraryUuid();
const matches = await eda.lib_Device.getByLcscIds(options.newPart, library);
const device = Array.isArray(matches) ? matches[0] : matches;
if (!device?.name || !device?.libraryUuid) throw new Error(`系统库未找到 ${options.newPart}`);

const op = await eda.sch_SourcePrimitiveComponent.replace({ ...identity,
  primitiveId: component.value.primitiveId, libraryUuid: device.libraryUuid, name: device.name });
if (!op.ok) throw new Error(JSON.stringify(op));
const persisted = await eda.sch_SourceDocument.waitForPersistReady({ projectId: identity.projectId });
if (persisted === false || persisted?.ok === false) throw new Error(JSON.stringify(persisted));

const after = await netlist();
const replacement = after.find((item) => item.designator === 'R1');
const expected = before.map((item) => item.designator === 'R1' ? {
  ...item, part: options.newPart, model: replacement?.model,
} : item);
if (JSON.stringify(after) !== JSON.stringify(expected)) {
  throw new Error(`替换改动超出批准范围：${JSON.stringify({ old, replacement })}`);
}

await openDocument(pcb.uuid);
if (!(await eda.pcb_Document.importChanges(schematic.uuid, true))) throw new Error('PCB 同步失败');
const geometryAfter = await pcbSnapshot();
if (JSON.stringify(geometryAfter) !== JSON.stringify(geometryBefore)) throw new Error('PCB 摆位或走线变化');
if (!(await eda.pcb_Document.save())) throw new Error('PCB 保存失败');
return { old, replacement, pinConnectivityUnchanged: true, footprintUnchanged: true,
  placementsUnchanged: true, tracksUnchanged: true,
  placementCount: geometryAfter.placements.length, trackCount: geometryAfter.tracks.length };
