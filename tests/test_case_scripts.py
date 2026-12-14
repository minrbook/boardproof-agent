import importlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
CASES_DIR = REPO_ROOT / "cases"
JSINLINE_PATH = CASES_DIR / "jsinline.py"
SHARED_NETLIST_JS = CASES_DIR / "_shared" / "netlist_check.js"
CASE_SCRIPTS = [
    CASES_DIR / "case1_pwr_led" / "scripts" / "01_create_schematic.js",
    CASES_DIR / "case2_pwr_led_defect" / "scripts" / "01_create_schematic.js",
    CASES_DIR / "case3_relay_isolation" / "scripts" / "01_create_schematic.js",
]


def _load_jsinline_module():
    spec = importlib.util.spec_from_file_location("boardproof_cases_jsinline", JSINLINE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("script_path", CASE_SCRIPTS, ids=lambda p: p.parents[1].name)
def test_case_schematic_scripts_inline_shared_netlist_check(script_path: Path) -> None:
    jsinline = _load_jsinline_module()
    raw = script_path.read_text(encoding="utf-8")
    assert "// @include ../../_shared/netlist_check.js" in raw.splitlines()
    assert "function buildExpectedNets" not in raw

    inlined = jsinline.load_script(script_path)
    assert "@include" not in inlined
    assert inlined.count("function buildExpectedNetsFromTasks(") == 1
    assert inlined.count("function parseNetlistSummary(") == 1
    assert inlined.count("function verifyNetlistSummary(") == 1


def test_jsinline_rejects_path_escape(tmp_path: Path) -> None:
    jsinline = _load_jsinline_module()
    root = tmp_path / "cases"
    sub = root / "case_x" / "scripts"
    sub.mkdir(parents=True)
    outside = tmp_path / "secret.js"
    outside.write_text("const x = 1;\n", encoding="utf-8")
    entry = sub / "entry.js"
    entry.write_text("// @include ../../../secret.js\n", encoding="utf-8")

    with pytest.raises(ValueError):
        jsinline.load_script(entry, root=root)


def test_jsinline_rejects_missing_include(tmp_path: Path) -> None:
    jsinline = _load_jsinline_module()
    root = tmp_path / "cases"
    sub = root / "case_x" / "scripts"
    sub.mkdir(parents=True)
    entry = sub / "entry.js"
    entry.write_text("// @include ../../_shared/does_not_exist.js\n", encoding="utf-8")

    with pytest.raises(FileNotFoundError):
        jsinline.load_script(entry, root=root)


def test_jsinline_rejects_circular_include(tmp_path: Path) -> None:
    jsinline = _load_jsinline_module()
    root = tmp_path / "cases"
    root.mkdir()
    file_a = root / "a.js"
    file_b = root / "b.js"
    file_a.write_text("// @include b.js\n", encoding="utf-8")
    file_b.write_text("// @include a.js\n", encoding="utf-8")

    with pytest.raises(ValueError):
        jsinline.load_script(file_a, root=root)


def test_netlist_check_behavior_with_node() -> None:
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("node executable not found in PATH")

    shared_src = SHARED_NETLIST_JS.read_text(encoding="utf-8")
    harness = r"""
function errToObj(err) {
  if (!err) return { message: String(err) };
  if (typeof err === 'string') return { message: err };
  return { name: err.name || 'Error', message: err.message || String(err) };
}

const sampleEnet = {
  components: {
    comp1: {
      props: { Designator: 'J1' },
      pinInfoMap: {
        p1: { number: '1', net: '5V' },
        p2: { number: '2', net: 'GND' },
      },
    },
    comp2: {
      props: { Designator: 'R1' },
      pinInfoMap: {
        p1: { number: '1', net: '5V' },
        p2: { number: '2', net: 'LED_A' },
      },
    },
    comp3: {
      props: { Designator: 'D1' },
      pinInfoMap: {
        p1: { number: '1', net: 'LED_A' },
        p2: { number: '2', net: 'GND' },
      },
    },
  },
};

const stubTasks = [
  { designator: 'J1', pin: { pinNumber: '1' }, net: '5V' },
  { designator: 'J1', pin: { pinNumber: '2' }, net: 'GND' },
  { designator: 'R1', pin: { pinNumber: '1' }, net: '5V' },
  { designator: 'R1', pin: { pinNumber: '2' }, net: 'LED_A' },
  { designator: 'D1', pin: { pinNumber: '1' }, net: 'LED_A' },
  { designator: 'D1', pin: { pinNumber: '2' }, net: 'GND' },
];

const validText = JSON.stringify(sampleEnet);
const validSummary = parseNetlistSummary('sample.enet', validText.length, validText);
const derived = buildExpectedNetsFromTasks(stubTasks, []);
const okRes = verifyNetlistSummary(validSummary, derived.expectedNets, derived.derivationErrors);

const mutatedEnet = JSON.parse(validText);
mutatedEnet.components.comp3.pinInfoMap.p2.net = '5V';
const mutatedText = JSON.stringify(mutatedEnet);
const mutatedSummary = parseNetlistSummary('mutated.enet', mutatedText.length, mutatedText);
const mismatchRes = verifyNetlistSummary(mutatedSummary, derived.expectedNets, derived.derivationErrors);

const emptyDerived = buildExpectedNetsFromTasks([], []);
const emptyRes = verifyNetlistSummary(validSummary, emptyDerived.expectedNets, emptyDerived.derivationErrors);

const invalidDerived = buildExpectedNetsFromTasks([{ designator: 'R1', pin: {}, net: '5V' }], []);
const invalidRes = verifyNetlistSummary(validSummary, invalidDerived.expectedNets, invalidDerived.derivationErrors);

const badSummary = parseNetlistSummary('bad.enet', 8, 'not-json');
const unparsedRes = verifyNetlistSummary(badSummary, derived.expectedNets, derived.derivationErrors);

console.log(JSON.stringify({ okRes, mismatchRes, emptyRes, invalidRes, unparsedRes }));
"""
    proc = subprocess.run(
        [node_bin, "-e", shared_src + "\n" + harness],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=True,
    )
    data = json.loads(proc.stdout)

    assert data["okRes"]["ok"] is True
    assert data["okRes"]["reason"] is None

    assert data["mismatchRes"]["ok"] is False
    assert data["mismatchRes"]["reason"] == "netlist_mismatch"

    assert data["emptyRes"]["ok"] is False
    assert data["emptyRes"]["reason"] == "expected_netlist_empty"

    assert data["invalidRes"]["ok"] is False
    assert data["invalidRes"]["reason"] == "expected_netlist_derivation_failed"

    assert data["unparsedRes"]["ok"] is False
    assert data["unparsedRes"]["reason"] == "netlist_not_parsed"


def _valid_schematic_value() -> dict:
    return {
        "errors": [],
        "netlistSummary": {
            "parsed": True,
            "verification": {
                "ok": True,
                "reason": None,
                "derivationErrors": [],
                "expectedNets": {"5V": ["J1.1", "R1.1"], "GND": ["J1.2", "D1.2"]},
                "missingNets": [],
                "extraNets": [],
            },
        },
    }


def test_require_netlist_self_check_accepts_valid_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(CASES_DIR))
    rebuild_mod = importlib.import_module("rebuild")

    rebuild_mod.require_netlist_self_check(_valid_schematic_value())

    without_reason = _valid_schematic_value()
    del without_reason["netlistSummary"]["verification"]["reason"]
    rebuild_mod.require_netlist_self_check(without_reason)


@pytest.mark.parametrize(
    ("case_name", "mutator"),
    [
        ("missing_netlist_summary", lambda v: v.pop("netlistSummary")),
        ("parsed_false", lambda v: v["netlistSummary"].__setitem__("parsed", False)),
        ("missing_verification", lambda v: v["netlistSummary"].pop("verification")),
        ("ok_false", lambda v: v["netlistSummary"]["verification"].__setitem__("ok", False)),
        ("reason_non_empty", lambda v: v["netlistSummary"]["verification"].__setitem__("reason", "netlist_mismatch")),
        (
            "derivation_errors_non_empty",
            lambda v: v["netlistSummary"]["verification"].__setitem__("derivationErrors", ["missing pin"]),
        ),
        ("expected_nets_empty", lambda v: v["netlistSummary"]["verification"].__setitem__("expectedNets", {})),
        ("missing_nets_non_empty", lambda v: v["netlistSummary"]["verification"].__setitem__("missingNets", ["GND"])),
        ("extra_nets_non_empty", lambda v: v["netlistSummary"]["verification"].__setitem__("extraNets", ["N1"])),
    ],
    ids=lambda x: x if isinstance(x, str) else None,
)
def test_require_netlist_self_check_rejects_invalid_value(
    monkeypatch: pytest.MonkeyPatch, case_name: str, mutator
) -> None:
    monkeypatch.syspath_prepend(str(CASES_DIR))
    rebuild_mod = importlib.import_module("rebuild")

    value = _valid_schematic_value()
    mutator(value)
    with pytest.raises(RuntimeError):
        rebuild_mod.require_netlist_self_check(value)
