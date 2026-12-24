#!/usr/bin/env python3
"""Merge disjoint UWB and BL plan JSON files into one preview and summary."""

from __future__ import annotations

import argparse
import json
import math

from PIL import Image

if __package__:
    from .outputs import staging
    from .render_preview import render
else:
    from outputs import staging
    from render_preview import render

SYMBOL_MM = {"UWB": 3500.0, "BL": 1200.0}


def orientation(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def segments_cross(a, b, c, d, epsilon=1e-9):
    o1, o2 = orientation(a, b, c), orientation(a, b, d)
    o3, o4 = orientation(c, d, a), orientation(c, d, b)
    return o1 * o2 < -epsilon and o3 * o4 < -epsilon


def main() -> int:
    parser = argparse.ArgumentParser(description="合并UWB与蓝牙分区部署结果")
    parser.add_argument("--image", required=True)
    parser.add_argument("--plan", action="append", required=True)
    parser.add_argument("--preview", required=True)
    parser.add_argument("--numbered")
    parser.add_argument("--out-json", required=True)
    args = parser.parse_args()

    plans = []
    for path in args.plan:
        with open(path, "r", encoding="utf-8") as handle:
            plans.append(json.load(handle))
    types = [str(plan.get("信标类型", "")).upper() for plan in plans]
    if len(types) != 2 or set(types) != {"UWB", "BL"}:
        raise SystemExit("混合部署必须恰好包含UWB和BL两种计划")
    if any(plan.get("允许项目混合部署") is not True for plan in plans):
        raise SystemExit("所有子计划必须使用--allow-mixed-project生成")

    color_owner = {}
    for plan, beacon in zip(plans, types):
        for color in plan.get("部署颜色", []):
            previous = color_owner.get(color)
            if previous and previous != beacon:
                raise SystemExit(f"颜色“{color}”同时分配给{previous}和{beacon}")
            color_owner[color] = beacon

    cad_points = []
    ref_points = []
    plan_edges = []
    for plan in plans:
        cad_points.append([(float(p["横坐标"]), float(p["纵坐标"])) for p in plan.get("点位", [])])
        ref_points.append(
            [(float(p["横坐标像素"]), float(p["纵坐标像素"])) for p in plan.get("参考图点位", [])]
        )
        plan_edges.append([(int(a) - 1, int(b) - 1) for a, b in plan.get("连线", [])])
    if any(not ref or len(ref) != len(cad) for cad, ref in zip(cad_points, ref_points)):
        raise SystemExit("子计划缺少参考图点位，请使用新版规划器重新生成")

    cross_type_symbol_conflicts = 0
    first_unit = float(plans[0].get("CAD单位毫米", 1.0))
    second_unit = float(plans[1].get("CAD单位毫米", 1.0))
    if not 0 < first_unit == second_unit or not math.isfinite(first_unit):
        raise SystemExit("子计划 CAD 单位不一致，请统一坐标系")
    if plans[0].get("配准模型") != plans[1].get("配准模型"):
        raise SystemExit("子计划配准模型不一致")
    if any(p.get("每米像素") != plans[0].get("每米像素") for p in plans):
        raise SystemExit("子计划底图比例不一致")
    for first in cad_points[0]:
        for second in cad_points[1]:
            distance_mm = math.dist(first, second) * first_unit
            if distance_mm < SYMBOL_MM[types[0]] + SYMBOL_MM[types[1]]:
                cross_type_symbol_conflicts += 1
    cross_type_link_conflicts = 0
    for a, b in plan_edges[0]:
        for c, d in plan_edges[1]:
            if segments_cross(cad_points[0][a], cad_points[0][b], cad_points[1][c], cad_points[1][d]):
                cross_type_link_conflicts += 1
    if cross_type_symbol_conflicts or cross_type_link_conflicts:
        raise SystemExit(
            f"跨类型冲突：符号安全区{cross_type_symbol_conflicts}处，连线交叉{cross_type_link_conflicts}处"
        )

    total_beacons = sum(len(points) for points in ref_points)
    total_links = sum(len(edges) for edges in plan_edges)

    summary = {
        "部署模式": "分区混合",
        "颜色归属": color_owner,
        "信标总数": total_beacons,
        "连线总数": total_links,
        "跨类型符号安全区冲突": 0,
        "跨类型连线交叉": 0,
        "分类型统计": {beacon: plan for beacon, plan in zip(types, plans)},
    }
    with staging([args.preview, args.numbered, args.out_json], [args.image, *args.plan]) as (
        clean,
        ids,
        path,
    ):
        with Image.open(args.image) as image:
            render(image, plans, clean, ids)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(summary, handle, ensure_ascii=False, indent=2)
    print(
        json.dumps({key: value for key, value in summary.items() if key != "分类型统计"}, ensure_ascii=False)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
