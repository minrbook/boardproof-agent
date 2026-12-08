"""Verify the paired evidence packs and print the measured ECO comparison."""

import argparse
import json
from pathlib import Path

from boardproof.l8 import verify_pack


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def netlist_signature(pack):
    components = read_json(pack / "artifacts/netlist.enet")["components"]
    return {
        c["props"]["Designator"]: (
            c["props"]["Supplier Part"], c["props"]["Footprint"],
            sorted((pin["number"], pin.get("net")) for pin in c["pinInfoMap"].values()),
        )
        for c in components.values()
    }


def inspect(pack):
    issues = verify_pack(pack)
    require(not issues, f"{pack} 校验失败：{issues}")
    data = read_json(pack / "trust_evidence_pack.json")
    layers = data["layers"]
    official = layers["L1"]["summary"]
    require(layers["L1"]["status"] == "PASS" and official["schematic_pages"] == 1
            and official["schematic_violations"] == 0 and official["schematic_warnings"] == 0
            and official["pcb_count"] == 1 and official["pcb_failed"] == 0,
            f"{pack} 没有通过官方 ERC/DRC 和 BOM 门禁")
    require(data["project"]["unchanged"] and layers["L6"]["status"] == "PASS",
            f"{pack} 原工程指纹或变异自证异常")
    require(layers["L2"]["spec_sha256"], f"{pack} 缺验收规格指纹")
    return data


def compare(before_dir, after_dir, eco_path):
    before, after = inspect(before_dir), inspect(after_dir)
    a, b = before["layers"], after["layers"]
    require(a["L2"]["spec_sha256"] == b["L2"]["spec_sha256"]
            and before["profile"]["sha256"] == after["profile"]["sha256"],
            "前后验收规格或 profile 不一致")
    require(a["L2"]["ngspice_version"] == b["L2"]["ngspice_version"]
            and a["L1"]["summary"]["lceda_pro_version"] == b["L1"]["summary"]["lceda_pro_version"],
            "前后使用的 EDA 或 ngspice 版本不一致")
    require(before["verdict"] == "BLOCKED" and after["verdict"] == "CONDITIONAL"
            and a["L3"]["status"] == "FAIL" and b["L3"]["status"] == "WARN"
            and any("D1 结温未检" in item for item in after["conditionals"]),
            "前后裁决、绝对额定超限或修复后结温待查项与案例预期不同")

    parts_before = netlist_signature(before_dir)
    parts_after = netlist_signature(after_dir)
    part, footprint, pins = parts_before["R1"]
    require(part == "C23004", f"R1 变更前料号异常：{part}")
    parts_before["R1"] = ("C21190", footprint, pins)
    require(parts_before == parts_after, "重开工程导出的网表存在料号、封装或连线的额外变化")

    eco = read_json(eco_path)
    require(eco["old"]["part"] == "C23004" and eco["replacement"]["part"] == "C21190"
            and all(eco[key] is True for key in ("pinConnectivityUnchanged", "footprintUnchanged",
                                                 "placementsUnchanged", "tracksUnchanged")),
            "ECO 的料号、连线、封装、摆位或走线核验失败")

    rows = []
    for left, right in zip(a["L2"]["points"], b["L2"]["points"], strict=True):
        require(left["vin_v"] == right["vin_v"], "前后输入工况不一致")
        x = {item["id"]: item for item in left["assertions"]}
        y = {item["id"]: item for item in right["assertions"]}
        require(x["V_3V3"]["pass"] and y["V_3V3"]["pass"] and not x["I_D1"]["pass"]
                and x["I_D1"]["op_a"] > x["I_D1"]["high_a"] and y["I_D1"]["pass"],
                "3V3 电压或 D1 电流前后对照与案例预期不同")
        rows.append((left["vin_v"], x["V_3V3"]["op_v"], y["V_3V3"]["op_v"],
                     x["I_D1"]["op_a"] * 1000, y["I_D1"]["op_a"] * 1000))
    require([row[0] for row in rows] == [4.75, 5.0, 5.25], "缺少指定的三个工况")

    print("对照通过。两包 SHA-256 校验通过，前后 ERC/DRC 均通过。")
    print(f"验收规格 SHA-256：{a['L2']['spec_sha256']}")
    print(f"PCB 摆位 {eco['placementCount']} 个，走线 {eco['trackCount']} 段，原样保留。")
    print("Vin (V) | 3V3 前/后 (V) | D1 电流前/后 (mA)")
    for vin, v_before, v_after, i_before, i_after in rows:
        print(f"{vin:.2f} | {v_before:.3f} / {v_after:.3f} | {i_before:.3f} / {i_after:.3f}")
    print("BLOCKED → CONDITIONAL。修复后仍需人工确认 D1 结温。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("eco", type=Path)
    args = parser.parse_args()
    compare(args.before, args.after, args.eco)


if __name__ == "__main__":
    main()
