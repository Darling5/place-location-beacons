"""Replay synthetic CAD cases. Never overwrite the inputs or their accepted results."""

import argparse
import json
from pathlib import Path
from xml.etree import ElementTree

if __package__:
    from .run import workflow
else:
    from run import workflow

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
CASES = {
    "01_inventory": "清点",
    "02_roads": "BL",
    "03_tof": "UWB",
    "04_tdoa": "UWB",
    "05_vtdoa": "UWB",
    "06_mixed": "混合",
}


def signature(result):
    """Portable acceptance fields. Omit file paths, hashes and repeated sample coordinates."""

    def bl(plan):
        return {
            "道路": {k: r["方式"] for k, r in plan["道路"].items()},
            "点位": {p["点号"]: p["坐标_米"] for p in plan["点位"]},
        }

    def uwb(plan):
        return [
            {
                "模式": z["定位模式"],
                "信道": z["信道"],
                "维度": z["定位维度"],
                "采样点数": z["采样点数"],
                "最少可视数": z["最少可视数"],
                "基站": {a["点号"]: a["坐标_米"] for a in z["基站"]},
                "层级": {a["点号"]: a["同步层级"] for a in z["基站"] if a["同步层级"] is not None},
                "链路": [[link["起点"], link["终点"]] for link in z["同步链路"]],
                "排除候选": z["排除候选"],
            }
            for z in plan["区域"]
        ]

    summary = {k: result[k] for k in ("任务", "状态", "数量", "答复")}
    summary["待核项数"] = len(result["待核"])
    kind = result["任务"]
    if kind == "清点":
        summary["统计"] = result["统计"]
        summary["明细"] = {r["句柄"]: [r["分类"], r["中心"]] for r in result["明细"]}
    elif kind == "混合":
        summary["分项数量"] = result["分项数量"]
        summary["BL"] = bl(result["分项结果"]["BL"])
        summary["UWB"] = uwb(result["分项结果"]["UWB"])
    else:
        summary[kind] = (bl if kind == "BL" else uwb)(result)
    return json.loads(json.dumps(summary, allow_nan=False))


def check(name):
    folder = EXAMPLES / name
    result = workflow(folder / "source.dxf", folder / "input.json", CASES[name])
    actual = signature(result)
    expected = json.loads((folder / "expected.json").read_text(encoding="utf-8"))
    if actual != expected:
        diff = sorted(k for k in set(actual) | set(expected) if actual.get(k) != expected.get(k))
        raise ValueError(f"{name} 标准结果不一致，检查 {diff}")
    root = ElementTree.parse(folder / "preview.svg").getroot()
    drawn = {
        e.get("data-id"): (float(e.get("data-x")), float(e.get("data-y")))
        for e in root.iter()
        if e.get("data-id")
    }
    points = dict(actual.get("BL", {}).get("点位", {}))
    points.update({k: pt[:2] for z in actual.get("UWB", []) for k, pt in z["基站"].items()})
    points.update({k: x[:2] for k, (label, x) in actual.get("明细", {}).items() if label == "保留"})
    if drawn != {k: tuple(p) for k, p in points.items()}:
        raise ValueError(f"{name} 预览点号或坐标不符")
    return actual["答复"]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("case", choices=CASES, nargs="?")
    arg = ap.parse_args().case
    for name in [arg] if arg else CASES:
        print(name, check(name))
