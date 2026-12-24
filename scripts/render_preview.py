#!/usr/bin/env python3
"""Shared local renderer for single, mixed and independently surveyed plans."""
from __future__ import annotations

import argparse
from collections import Counter
from functools import lru_cache
import json
import math
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

if __package__:
    from .bluetooth import MAX_SPACING, MIN_SPACING
else:
    from bluetooth import MAX_SPACING, MIN_SPACING

ZONE_COLORS = {
    "装置及泵棚": "#ff332b", "泄压罐区": "#ff941c",
    "台阶预留": "#ffe300", "室内预留": "#04b8ed",
}
BLUE, GREEN, SWITCH = "#0050d2", "#009600", "#992289"
INK, PANEL = "#141e2d", "#f8fafc"


@lru_cache(None)
def font(size):
    for file in (os.getenv("BEACON_FONT"), "msyh.ttc", "simhei.ttf",
                 "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                 "/System/Library/Fonts/PingFang.ttc", "NotoSansCJKsc-Regular.otf"):
        if file:
            try:
                return ImageFont.truetype(file, size)
            except OSError:
                pass
    raise ValueError("找不到中文字体，请将 BEACON_FONT 指向本机中文字体文件")


def summary(plans):
    types = [plan["信标类型"] for plan in plans]
    points = [p for plan in plans for p in plan["参考图点位"]]
    switches = sum(bool(p.get("换层候选")) for p in points)
    groups = Counter(str(p["所属区域"]) for p in points if "所属区域" in p)
    categories = Counter(p["类别"] for p in points if "类别" in p)
    left = ["项目名称：" + plans[0].get("项目名称", "定位信标布点初排"),
            "信标类型：" + ("蓝牙（BL）" if types == ["BL"] else " / ".join(types))]
    middle = [f"信标总数：{len(points)} 个"]
    right = ["各区域点位数量"]
    if "BL" in types:
        left.extend(["布点方式：宽路双侧、窄路交错", "分层方式：道路归全景图，装置按层分图"])
        bl = plans[types.index("BL")]
        limit = bl.get("间距上限_毫米", MAX_SPACING * 1000) / 1000
        middle.append(f"蓝牙默认安装间距：{MIN_SPACING}–{MAX_SPACING} 米" if limit == MAX_SPACING
                      else f"蓝牙项目间距上限：{limit:g} 米")
        distances = bl.get("道路核查距离_米", [])
        if distances:
            if any(not math.isfinite(d) or d <= 0 for d in distances):
                raise ValueError("无效道路核查距离")
            middle.append(f"同路段核查：{len(distances)} 段，直线距离 {min(distances):.2f}–{max(distances):.2f} 米")
        middle.append(f"换层候选：{switches} 个，已计入总数" if switches else "换层候选：未标记")
    else:
        for field in ("部署颜色", "排除颜色"):
            left.append(field + "：" + ("、".join(plans[0].get(field, [])) or "无"))
    if groups and sum(groups.values()) == len(points):
        right.append("　".join(f"{k} {v} 个" for k, v in groups.items()))
    if categories and sum(categories.values()) == len(points):
        order = ["道路", "装置一层", "室内", "台阶"]
        categories = {k: categories[k] for k in dict.fromkeys([*order, *categories]) if k in categories}
        right.append("　".join(f"{k} {v}" for k, v in categories.items()))
    for plan in plans:
        kind = plan["信标类型"]
        if len(plans) > 1 or kind == "UWB":
            middle.append(f'{kind}：{len(plan["参考图点位"])} 个，连线 {len(plan.get("连线", []))} 条')
        if kind == "UWB" and "间距上限_毫米" in plan:
            middle.append(f'UWB 间距上限：{plan["间距上限_毫米"]/1000:g} 米')
        counts = plan.get("各区域信标数量", [])
        if counts and not groups:
            right.append(kind + "　" + "　".join(f"区域{i}={v}" for i, v in enumerate(counts, 1)))
        if "覆盖完整率_百分比" in plan:
            middle.append(f'{kind} 掩膜覆盖率：{plan["覆盖完整率_百分比"]:.1f}%')
    right.append(plans[0].get("复核说明", "安装条件、现场遮挡及楼层归属须复核。"))
    return left, middle, right


def wrap(draw, rows, body, width):
    for row in rows:
        line = ""
        for char in row:
            if line and draw.textlength(line + char, font=body) > width:
                yield line
                line = ""
            line += char
        yield line


def render(image, plans, preview, numbered=None):
    """All XY values are in original image pixels. Edge indices are one-based."""
    if numbered and Path(numbered).resolve() == Path(preview).resolve():
        raise ValueError("简洁版与编号版必须使用不同文件名")
    scale = max(1, 1515 / image.width)
    width = round(image.width * scale)
    height = round(image.height * scale)
    unit = width / 1515
    def size(n):
        return max(1, round(n * unit))

    body = font(size(15.8))
    scratch = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    cols = [list(wrap(scratch, rows, body, size(465))) for rows in summary(plans)]
    top = height + size(142)
    result = Image.new("RGB", (width, top + size(60 + 25 * max(4, *map(len, cols)))), "white")
    base = image.convert("RGBA")
    if scale != 1:
        base = base.resize((width, height), Image.Resampling.LANCZOS)
    result.paste(base, (0, 0), base)
    draw = ImageDraw.Draw(result)
    layers = []
    identifiers = set()
    for plan in plans:
        kind = plan["信标类型"]
        points = plan["参考图点位"]
        if not points or len(points) != plan.get("信标总数", len(points)):
            raise ValueError("参考图点位数量与统计不一致")
        coords = [(p["横坐标像素"] * scale, p["纵坐标像素"] * scale) for p in points]
        if any(not (0 <= x < width and 0 <= y < height) for x, y in coords):
            raise ValueError("点位落在底图之外，请检查坐标变换")
        for field in ("连线", "示意线"):
            for i, j in plan.get(field, []):
                if not (1 <= i <= len(points) and 1 <= j <= len(points)) or i == j:
                    raise ValueError("无效连线端点")
                draw.line([coords[i-1], coords[j-1]], fill=GREEN, width=size(1.15))
        for p, (x, y) in zip(points, coords):
            key = str(p.get("点号") or kind + str(p["编号"]))
            if key in identifiers:
                raise ValueError(f"重复点号 {key}")
            identifiers.add(key)
            layers.append((x, y, kind, p.get("换层候选", False), key))

    def symbol(x, y, kind, switch):
        r = size(5.4 if kind == "BL" else 7.4)
        if switch:
            d = r + size(2)
            draw.ellipse((x-d, y-d, x+d, y+d), "white", SWITCH, size(1.2))
        draw.ellipse((x-r, y-r, x+r, y+r), "white", BLUE, size(1.1))
        draw.text((x, y), kind, "#002896", font(size(6.2)), anchor="mm")

    for x, y, kind, switch, key in layers:
        symbol(x, y, kind, switch)
    # Use only a calibrated, uniform source scale. Do not infer it from the canvas.
    if "每米像素" in plans[0]:
        ppm = float(plans[0]["每米像素"]) * scale
        if not math.isfinite(ppm) or ppm <= 0:
            raise ValueError("每米像素必须是有限正数")
        target = size(175) / (4 * ppm)
        base_step = 10 ** math.floor(math.log10(target))
        step = max(v * base_step for v in (1, 2, 5) if v * base_step <= target)
        x, y = size(51), height + size(80)
        for i in range(5):
            u = x + i * step * ppm
            if i < 4:
                draw.rectangle((u, y, u+step*ppm, y+size(5)), "white" if i % 2 else INK, INK, size(.8))
            draw.text((u, y-size(6)), f"{i*step:g}", INK, font(size(10)), anchor="mb")
        draw.text((u+size(18), y-size(6)), "米", INK, font(size(10)), anchor="lb")
    # Keep both legends outside the plan. Risk drawings retain their own legend.
    legend = [("BL", "蓝牙信标"), ("UWB", "UWB 信标")]
    legend = [(k, v) for k, v in legend if any(p["信标类型"] == k for p in plans)]
    if any(row[3] for row in layers):
        legend.append(("BL", "换层候选"))
    for i, (kind, title) in enumerate(legend):
        y = height + size(26 + i * 29)
        symbol(size(1058), y, kind, title == "换层候选")
        draw.text((size(1076), y), title, INK, font(size(13)), anchor="lm")
    y = height + size(26 + len(legend)*29)
    draw.line((size(1049), y, size(1067), y), GREEN, size(1.6))
    draw.text((size(1076), y), "相邻点位示意线", INK, font(size(13)), anchor="lm")
    if plans[0].get("底图类型") == "布点分区":
        draw.text((size(1407), height + size(13)), "布点区域图例", INK, font(size(14)), anchor="mm")
        for i, (name, color) in enumerate(ZONE_COLORS.items()):
            y = height + size(25 + i * 21)
            draw.rectangle((size(1336), y, size(1478), y+size(21)), "white", "#111", size(1.4))
            draw.rectangle((size(1428), y, size(1478), y+size(21)), color, "#111", size(1.4))
            draw.text((size(1382), y + size(10)), name, INK, font(size(12.5)), anchor="mm")
        draw.text((size(1407), height+size(121)), "颜色仅表示布点分区", INK, font(size(11)), anchor="mm")
    draw.rectangle((0, top, width, result.height), fill=PANEL)
    draw.line((0, top, width, top), "#1e3c64", size(2))
    draw.text((size(16), top+size(22)), "定位信标部署信息总结", "#0f2d55", font(size(19)), anchor="lm")
    for i, (offset, rows) in enumerate(zip((16, 542, 1023), cols)):
        for j, row in enumerate(rows):
            color = "#c32118" if i == 2 and j == len(rows)-1 else INK
            draw.text((size(offset), top+size(55+25*j)), row, color, body, anchor="lm")
    result.save(preview)
    if numbered:
        occupied = Image.new("1", (width, height))
        boxes = ImageDraw.Draw(occupied)
        for x, y, kind, switch, key in layers:
            r = size((5.4 if kind == "BL" else 7.4) + (2 if switch else 0))
            boxes.rectangle((x-r, y-r, x+r, y+r), fill=1)
        for x, y, kind, switch, key in layers:
            label = font(size(5.5))
            stroke = size(.65)
            options = []
            for dx, dy in ((0, -10), (0, 10), (16, 0), (-16, 0), (10, -11), (-10, 11),
                           (10, 11), (-10, -11), (0, -14), (0, 14)):
                pos = x + dx*unit, y + dy*unit
                bounds = draw.textbbox(pos, key, font=label, anchor="mm", stroke_width=stroke)
                a, b, c, d = bounds
                if a < 0 or b < 0 or c >= width or d >= height:
                    continue
                hits = occupied.crop(bounds).histogram()[1]
                options.append((hits, pos, bounds))
                if not hits:
                    break
            if not options:
                raise ValueError(f"点号 {key} 超出图幅，请扩大底图留白")
            _, pos, bounds = min(options, key=lambda candidate: candidate[0])
            boxes.rectangle(bounds, fill=1)
            draw.text(pos, key, "#003b9e", label, anchor="mm", stroke_width=stroke, stroke_fill="white")
        result.save(numbered)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="使用统一图例从已核对的点位生成预览")
    parser.add_argument("--image", required=True)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--preview", required=True)
    parser.add_argument("--numbered")
    args = parser.parse_args()
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    plans = list(plan["分类型统计"].values()) if "分类型统计" in plan else [plan]
    with Image.open(args.image) as image:
        render(image, plans, args.preview, args.numbered)
