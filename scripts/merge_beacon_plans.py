#!/usr/bin/env python3
"""Merge disjoint UWB and BL plan JSON files into one preview and summary."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


STYLE = {
    "UWB": {"link": (0, 145, 0, 220), "outline": (0, 80, 210, 255), "radius": 7, "symbol_mm": 3500.0},
    "BL": {"link": (225, 120, 0, 220), "outline": (180, 0, 150, 255), "radius": 6, "symbol_mm": 1200.0},
}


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
    parser.add_argument("--out-json", required=True)
    args = parser.parse_args()

    plans = []
    for path in args.plan:
        with open(path, "r", encoding="utf-8") as handle:
            plans.append(json.load(handle))
    types = [str(plan.get("信标类型", "")).upper() for plan in plans]
    if set(types) != {"UWB", "BL"}:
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
        ref_points.append([(float(p["横坐标像素"]), float(p["纵坐标像素"])) for p in plan.get("参考图点位", [])])
        plan_edges.append([(int(a) - 1, int(b) - 1) for a, b in plan.get("连线", [])])
    if any(not points for points in ref_points):
        raise SystemExit("子计划缺少参考图点位，请使用新版规划器重新生成")

    cross_type_symbol_conflicts = 0
    first_unit = float(plans[0].get("CAD单位毫米", 1.0))
    second_unit = float(plans[1].get("CAD单位毫米", 1.0))
    for first in cad_points[0]:
        for second in cad_points[1]:
            distance_mm = math.dist(first, second) * ((first_unit + second_unit) / 2.0)
            if distance_mm < STYLE[types[0]]["symbol_mm"] + STYLE[types[1]]["symbol_mm"]:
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

    base = Image.open(args.image).convert("RGBA")
    draw = ImageDraw.Draw(base, "RGBA")
    for plan_index, beacon in enumerate(types):
        style = STYLE[beacon]
        points = ref_points[plan_index]
        for first, second in plan_edges[plan_index]:
            draw.line([points[first], points[second]], fill=style["link"], width=2)
        for x, y in points:
            radius = style["radius"]
            draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=(255, 255, 255, 235), outline=style["outline"], width=2)
            draw.text((x, y), beacon, fill=style["outline"], anchor="mm", font=ImageFont.load_default())

    compact = base.width < 1600
    rows = []
    for plan, beacon in zip(plans, types):
        color_text = "、".join(plan.get("部署颜色", [])) or "按房间/区域"
        if compact:
            rows.append(f"{beacon}：颜色={color_text}")
            rows.append(
                f"信标={plan.get('信标总数', 0)}个  连线={plan.get('连线总数', 0)}条  "
                f"间距上限={float(plan.get('间距上限_毫米', 0)) / 1000.0:.1f}米"
            )
        else:
            rows.append(
                f"{beacon}：颜色={color_text}  信标={plan.get('信标总数', 0)}个  "
                f"连线={plan.get('连线总数', 0)}条  "
                f"间距上限={float(plan.get('间距上限_毫米', 0)) / 1000.0:.1f}米"
            )
    total_beacons = sum(int(plan.get("信标总数", 0)) for plan in plans)
    total_links = sum(int(plan.get("连线总数", 0)) for plan in plans)
    if compact:
        rows.append(f"合计：信标={total_beacons}个  连线={total_links}条")
        rows.append("跨类型符号/连线冲突=0/0")
    else:
        rows.append(f"合计：信标={total_beacons}个  连线={total_links}条  跨类型符号/连线冲突=0/0")
    row_step = 30 if compact else 42
    panel_height = 92 + len(rows) * row_step
    preview = Image.new("RGBA", (base.width, base.height + panel_height), "white")
    preview.paste(base, (0, 0))
    panel = ImageDraw.Draw(preview, "RGBA")
    top = base.height
    panel.rectangle((0, top, preview.width - 1, preview.height - 1), fill=(248, 250, 252, 255), outline=(30, 60, 100, 255), width=3)
    font_path = Path("C:/Windows/Fonts/msyh.ttc")
    try:
        title_font = ImageFont.truetype(str(font_path), 24 if compact else 32)
        body_font = ImageFont.truetype(str(font_path), 16 if compact else 24)
    except OSError:
        title_font = body_font = ImageFont.load_default()
    panel.text((28, top + 18), "定位信标分区混合部署信息总结", fill=(15, 45, 85, 255), font=title_font)
    for index, value in enumerate(rows):
        panel.text((28, top + 70 + index * row_step), value, fill=(20, 30, 45, 255), font=body_font)
    preview.convert("RGB").save(args.preview)

    summary = {
        "部署模式": "分区混合",
        "颜色归属": color_owner,
        "信标总数": total_beacons,
        "连线总数": total_links,
        "跨类型符号安全区冲突": 0,
        "跨类型连线交叉": 0,
        "分类型统计": {beacon: plan for beacon, plan in zip(types, plans)},
    }
    with open(args.out_json, "w", encoding="utf-8") as handle:
        json.dump(summary, handle, ensure_ascii=False, indent=2)
    print(json.dumps({key: value for key, value in summary.items() if key != "分类型统计"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
