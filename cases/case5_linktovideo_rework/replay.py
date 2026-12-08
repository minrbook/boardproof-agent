"""Replay two DC connectivity checks against pinned Link to Video revisions."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from urllib.request import urlopen

import yaml

from boardproof import l2


UPSTREAM = "https://raw.githubusercontent.com/danielboston38/linktovideo"
PCB = "nes_power_video.kicad_pcb"
IPC = "pcbway_production/2026-07-16-23-35-56/nes_power_video.kicad_pcb_netlist.ipc"
REVISIONS = {
    "as_fabbed_v1": ("1c1a4264ed8fc74af54c3953adcc5ca975e6ca33",
                    "b17f92a6a31a62fa621f4e0776a244f3ff7362ee5463c411cb08ba1991305e1a"),
    "fix_parent": ("73425bb92955097f6c44035bc6aff1dc8ee308b2",
                   "2782ac3e36b2fda477a46eb32633f9c38007251c977f5d4297890bef2096e55d"),
    "fixed_source": ("185a5bbf74819cdd13ca8c086fb1af1fb74eacd9",
                     "ce9bd66c47ddd398f686f6eee967d4e5d709b10ad06c58202b8e11cc3d92c1d4"),
}
IPC_SHA256 = "475008cd8fa69207d9a1d2fea53bb787fa90f118d96f4bd0b65b6f97ffb7e3ae"
PADS = ("J4.3", "Q1.1", "R1.1", "R1.2", "C1.1", "C2.1")
PROBES = {"emitter": ("Q1.1", 0.77, 4), "bulk_cap": ("C1.1", 1.0, 2)}


def source_bytes(commit, path, digest, checkout):
    if checkout is None:
        with urlopen(f"{UPSTREAM}/{commit}/{path}", timeout=30) as response:
            data = response.read()
    else:
        data = subprocess.check_output(["git", "-C", str(checkout), "show", f"{commit}:{path}"])
    if sha256(data).hexdigest() != digest:
        raise ValueError(f"上游文件 SHA-256 不符：{commit}:{path}")
    return data


def parse_pcb(data):
    """Read the balanced S-expressions of the three pinned KiCad 10 sources."""
    stack = [[]]
    for token in re.findall(r'"(?:[^"\\]|\\.)*"|[()]|[^\s()"]+', data.decode("utf-8")):
        if token == "(":
            stack.append([])
        elif token == ")":
            node = stack.pop()
            stack[-1].append(node)
        else:
            stack[-1].append(token.removeprefix('"').removesuffix('"'))
    if len(stack) != 1 or len(stack[0]) != 1 or stack[0][0][0] != "kicad_pcb":
        raise ValueError("无效的 KiCad PCB 文件")
    return stack[0][0]


def children(node, kind):
    return [item for item in node if isinstance(item, list) and item and item[0] == kind]


def extract(data):
    nets = {}
    r1_value = None
    for footprint in children(parse_pcb(data), "footprint"):
        properties = {item[1]: item[2] for item in children(footprint, "property")}
        ref = properties.get("Reference")
        if ref == "R1":
            r1_value = properties["Value"]
        for pad in children(footprint, "pad"):
            terminal = f"{ref}.{pad[1]}"
            if terminal not in PADS:
                continue
            (net,) = children(pad, "net")
            if len(net) != 2 or not net[1] or terminal in nets:
                raise ValueError(f"焊盘缺少唯一网络：{terminal}")
            if terminal == "Q1.1" and children(pad, "pinfunction") != [["pinfunction", "E_1"]]:
                raise ValueError("Q1.1 与预期发射极引脚定义不符")
            nets[terminal] = net[1]
    if set(nets) != set(PADS) or not r1_value or nets["Q1.1"] != nets["C2.1"]:
        raise ValueError("未取得完整的故障支路焊盘与 R1 属性")
    return nets, r1_value


def check_fab_ipc(data, nets):
    pins = {}
    for line in data.decode("ascii").splitlines():
        if line.startswith("317"):
            terminal = f"{line[20:26].strip()}.{line[27:32].strip()}"
            if terminal in nets:
                pins[terminal] = line[3:17].strip()
    if pins != {terminal: net.upper() for terminal, net in nets.items()}:
        raise ValueError(f"V1 源文件和 PCBWay 制造 IPC 焊盘网络不一致：{pins}")


def resistor(ref, value, left, right):
    return {"props": {"Designator": ref, "Value": value},
            "pinInfoMap": {"1": {"number": "1", "net": left},
                           "2": {"number": "2", "net": right}}}


def make_probe(nets, r1_value, terminal):
    # The virtual 1 V source stays separate from PCB nets even when the probe is on the rail.
    physical_nets = sorted(set(nets.values()))
    names = {net: f"PCB_{index}" for index, net in enumerate(physical_nets, 1)}
    names[nets[terminal]] = "PROBE"
    components = {
        "R1": resistor("R1", r1_value, names[nets["R1.1"]], names[nets["R1.2"]]),
        "R90": resistor("R90", "1", "TEST_SOURCE", names[nets["J4.3"]]),
        "R91": resistor("R91", "1k", "PROBE", "GND"),
    }
    return json.dumps({"version": "2.0.0", "components": components}, indent=2) + "\n"


def write_specs(out):
    for name, (_, nominal, tolerance) in PROBES.items():
        spec = {"schema_version": 1, "l2": {
            "supply": {"net": "TEST_SOURCE", "ground_net": "GND", "vin_points_v": [1.0]},
            "tran": {"step_s": 1e-6, "stop_s": 1e-3},
            "ngspice_timeout_s": 60,
            "models": {},
            "assertions": [{"id": name, "net": "PROBE", "nominal_v": nominal,
                            "tolerance_pct": tolerance, "source": "本案例直流虚拟探针验收范围"}],
        }}
        (out / f"{name}.yaml").write_text(yaml.safe_dump(spec, allow_unicode=True), encoding="utf-8")


def run(out, checkout):
    out.mkdir(parents=True)
    write_specs(out)
    checks = {}
    expected = {"as_fabbed_v1": ("FAIL", "FAIL"), "fix_parent": ("FAIL", "PASS"),
                "fixed_source": ("PASS", "PASS")}
    for name, (commit, digest) in REVISIONS.items():
        nets, r1_value = extract(source_bytes(commit, PCB, digest, checkout))
        if name == "as_fabbed_v1":
            check_fab_ipc(source_bytes(commit, IPC, IPC_SHA256, checkout), nets)
        revision_dir = out / name
        revision_dir.mkdir()
        summary = {"commit": commit, "pcb_sha256": digest, "pad_nets": nets,
                   "r1_value": r1_value, "probes": {}}
        for probe, (terminal, _, _) in PROBES.items():
            netlist = make_probe(nets, r1_value, terminal)
            (revision_dir / f"{probe}.enet").write_text(netlist, encoding="utf-8")
            result = l2.run(netlist, out / f"{probe}.yaml")
            if result.status not in {"FAIL", "PASS"}:
                raise RuntimeError((name, probe, result.status, result.reasons))
            (revision_dir / f"{probe}.spice.inc").write_text(result.details["netlist"], encoding="utf-8")
            summary["probes"][probe] = {
                "status": result.status,
                "spec_sha256": result.details["spec_sha256"],
                "ngspice_version": result.details["ngspice_version"],
                **result.details["points"][0]["assertions"][0],
            }
        checks[name] = summary
    report = {"upstream_ipc_sha256": IPC_SHA256, "revisions": checks}
    (out / "comparison.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("源版本 | Q1 发射极虚拟探针 | C1 正极虚拟探针")
    for name, summary in checks.items():
        probes = summary["probes"]
        if tuple(p["status"] for p in probes.values()) != expected[name]:
            raise ValueError(f"{name} 的故障签名与上游修复记录不一致")
        formatted = " | ".join(f"{p['op_v']:.6f} V ({p['status']})" for p in probes.values())
        print(f"{name} | {formatted}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="全新的输出目录")
    parser.add_argument("--upstream", type=Path, help="已有 Link to Video Git 克隆，无需在线拉取")
    args = parser.parse_args()
    run(args.out, args.upstream)
