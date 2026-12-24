"""Local image workflow. Pixels refer to the displayed raster, including EXIF correction."""

from copy import deepcopy
import math

import cv2
import numpy as np
from PIL import Image, ImageDraw

if __package__:
    from .contracts import validate, InputError
    from .image_features import pages, inspect, printed_scale
    from .scale_evidence import point, estimate, manual
    from .plan_reference_mask import color_mask
    from .render_preview import render, font
else:
    from contracts import validate, InputError
    from image_features import pages, inspect, printed_scale
    from scale_evidence import point, estimate, manual
    from plan_reference_mask import color_mask
    from render_preview import render, font


def regions(im):
    """Recognize continuous colour fills, never infer their deployment purpose."""
    zones = []
    factor = max(1, math.ceil(max(im.size) / 2600))
    view = im if factor == 1 else im.resize((max(1, im.width // factor), max(1, im.height // factor)))
    for color, name in zip(("blue", "red", "yellow", "orange"), ("蓝", "红", "黄", "橙")):
        mask = color_mask(view, {color}).astype(np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        contours, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        entries = []
        for i, c in enumerate(contours):
            if hierarchy[0, i, 3] >= 0 or cv2.contourArea(c) < max(200, mask.size * 0.00025):
                continue
            x, y, w, h = cv2.boundingRect(c)
            vertices = cv2.approxPolyDP(c, 1.5, True).reshape(-1, 2)
            if len(vertices) < 3:
                continue
            outline = [
                [round(a * im.width / view.width), round(b * im.height / view.height)] for a, b in vertices
            ]
            entries.append(
                (y, x, {"颜色": name, "轮廓_像素": outline, "含孔洞": bool(hierarchy[0, i, 2] >= 0)})
            )
        for j, (_, _, item) in enumerate(sorted(entries, key=lambda v: v[:2])[:100], 1):
            zones.append({"编号": name + str(j), **item})
    return zones


def inspect_pages(path, page, dpi, opts):
    output = []
    count = 0
    for n, count, im, words in pages(path, page, dpi):
        if count > 1 and page is None and any(opts.get(k) for k in ("参照物", "标定线", "规划")):
            raise InputError("PAGE", "--page", "多页 PDF 使用参照或布点时须选定一页")
        if "图幅_像素" in opts and tuple(opts["图幅_像素"]) != im.size:
            raise InputError("SCALE", "图幅_像素", "图幅与配置不符，请检查页码、DPI 及缩放")
        extra = manual(opts, im.size)
        detected, hints = inspect(im, words, opts.get("OCR", True) and not opts.get("标定线"))
        calibration = estimate(extra + detected)
        printed = printed_scale(words, dpi)
        if printed and not opts.get("标定线"):
            ppm = calibration["每米像素"]
            if len(printed) > 1 or (ppm and abs(printed[0]["每米像素"] / ppm - 1) > 0.09):
                calibration.update(
                    允许初排=False, 可信度="不足", 说明="PDF 文字比例与参照冲突或多比例并存，请补充实长"
                )
            elif ppm and calibration.get("采纳数") == 1 and len(calibration["证据"]) == 1:
                calibration.update(允许初排=True, 可信度="中", 说明="PDF 比例经独立参照核对，仅供初排")
            elif not ppm and not calibration["证据"]:
                calibration.update(
                    每米像素=printed[0]["每米像素"],
                    米每像素=1 / printed[0]["每米像素"],
                    可信度="低",
                    说明="PDF 印刷比例未交叉验证，请补一条已知长度",
                )
        output.append(
            {
                "页码": n,
                "印刷比例": printed,
                "图幅_像素": list(im.size),
                "比例": calibration,
                "尺寸文字": hints,
                "色区": regions(im),
            }
        )
    if not output:
        raise ValueError("文件没有可用页面")
    return output, count


def convert(plan, sheet, task):
    """Transform a copy once. Heights and measured physical settings remain in metres."""
    scale = sheet["比例"]
    w, h = sheet["图幅_像素"]
    ppm = scale["每米像素"]
    origin = [0, h - 1]

    def xy(p):
        x, y = point(p, (w, h))
        return [x / ppm, (h - 1 - y) / ppm]

    def walk(a):
        if isinstance(a, list):
            return [walk(v) for v in a]
        if not isinstance(a, dict):
            return a
        result = {}
        for k, v in a.items():
            if k in {"空间", "每图单位米", "边线图层", "底图标定"} or k.endswith("句柄"):
                raise InputError("CAD", k, "图片请使用同页像素坐标，不得使用 CAD 句柄或另设底图标定")
            if k == "色区编号":
                match = next((z for z in sheet["色区"] if z["编号"] == v), None)
                if not match or match["含孔洞"]:
                    raise ValueError("色区不存在或内部有孔洞，请提供确认的边界和排除区")
                k, v = "轮廓_像素", match["轮廓_像素"]
            if k.endswith("_像素"):
                target = k[:-3] + "_米"
                if target in a or target in result:
                    raise ValueError("同一图元不能重复提供米制或像素坐标")
                if k in ("净宽_像素", "安装横距_像素", "宽度_像素"):
                    if type(v) not in (int, float) or not 0 < v <= math.hypot(w, h):
                        raise ValueError("像素宽度超出范围")
                    lo, hi = scale["每米像素参考范围"]
                    if scale["可信度"] != "已知尺寸" and k != "安装横距_像素" and v / hi < 10 <= v / lo:
                        raise InputError("SCALE", k, "估算区间跨越 10 米分界，请实测路宽或重新标定")
                    converted = v / ppm
                elif k == "坐标_像素":
                    converted = xy(v)
                    if "安装高度_米" in a:
                        converted.append(a["安装高度_米"])
                elif k == "孔洞_像素":
                    converted = [[xy(p) for p in ring] for ring in v]
                elif k == "检查点_像素":
                    if any(len(p) != 3 for p in v):
                        raise ValueError("检查点需提供像素 x、y 和米制高度")
                    converted = [[*xy(p[:2]), p[2]] for p in v]
                elif k in (
                    "轮廓_像素",
                    "路径_像素",
                    "中心线_像素",
                    "拐角_像素",
                    "墙线_像素",
                    "蓝牙边界_像素",
                    "UWB边界_像素",
                ):
                    converted = [xy(p) for p in v]
                else:
                    raise ValueError("未知像素字段 " + k)
                result[target] = converted
            elif k == "安装高度_米" and "坐标_像素" in a and "点号" in a:
                continue
            else:
                result[k] = walk(v)
        return result

    project = walk(plan)
    validate(task, project)
    reg = {"原点像素": origin, "每米像素": ppm}
    children = project["混合"] if task == "混合" else {task: project}
    if "BL" in children:
        bl = children["BL"]
        if bl.get("装置楼层"):
            raise ValueError("图片道路初排限全景图，分层装置请使用实测模板")
        bl["底图标定"] = [{**reg, "地图": "全景"}]
    if "UWB" in children:
        uwb = children["UWB"]
        floors = {z["楼层"] for z in uwb["区域"]}
        if len(floors) != 1:
            raise ValueError("图片规划每页仅支持一个楼层")
        uwb["底图标定"] = [{**reg, "楼层": next(iter(floors))}]
    return project


def image_workflow(path, opts, task, page, dpi):
    validate("图片", opts)
    if "页码" in opts:
        if page is not None and page != opts["页码"]:
            raise InputError("PAGE", "页码", "配置与命令行页码不符")
        page = opts["页码"]
    planning = opts.get("规划")
    if task == "自动":
        if planning is None:
            task = "识图"
        elif "混合" in planning:
            task = "混合"
        elif "区域" in planning:
            task = "UWB"
        else:
            task = "BL"
    if task == "清点":
        raise ValueError("图片不支持按 CAD 块清点，请提供含原始符号的 DWG 或 DXF")
    if (task == "识图") != (planning is None):
        raise InputError("TASK", "规划", "识图无需规划字段，初排需提供对应任务的规划配置")
    sheets, total = inspect_pages(path, page, dpi, opts)
    report = {"总页数": total, "页面": sheets, "渲染DPI": dpi if path.suffix.lower() == ".pdf" else None}
    issues = [f"第 {s['页码']} 页 {s['比例']['说明']}" for s in sheets]
    sheet = sheets[0]
    scale = sheet["比例"]
    if task == "识图":
        text = f"已逐页分析 {len(sheets)} 页，{sum(s['比例']['允许初排'] for s in sheets)} 页有可用比例。"
        if len(sheets) == 1:
            text = (
                (
                    f"第 {sheet['页码']} 页每米 {scale['每米像素']:.3f} 像素，可信度为{scale['可信度']}。"
                    if scale["每米像素"]
                    else ""
                )
                + scale["说明"]
                + "。"
            )
        return {
            **report,
            "任务": task,
            "状态": "待核",
            "数量": None,
            "答复": "识图｜待核｜" + text,
            "待核": issues,
        }
    if not scale["允许初排"]:
        raise InputError("SCALE", "标定线", scale["说明"])
    data = convert(planning, sheet, task)
    if __package__:
        from .run import calculate
        from .mixed import mixed
    else:
        from run import calculate
        from mixed import mixed
    r = mixed(data, None, []) if task == "混合" else calculate(task, data)
    parts = r["分项结果"] if task == "混合" else {task: r}
    for child in parts.values():
        if "分图预览" in child:
            for view in child["分图预览"]:
                for p in view["参考图点位"]:
                    point((p["横坐标像素"], p["纵坐标像素"]), sheet["图幅_像素"])
                view["图片初排"] = True
                view["复核说明"] = scale["说明"] + "。现场条件待核。"
        if child is not r:
            child["状态"] = "待核"
            child["待核"].extend(issues)
    r["状态"] = "待核"
    r["待核"] = issues + r["待核"]
    r["比例估算"] = scale["可信度"] != "已知尺寸"
    r["解析输入"] = data
    r.update(report)
    msg = (
        f"蓝牙 {r['分项数量']['BL'] or '待核'}，UWB {r['分项数量']['UWB']}"
        if task == "混合"
        else (f"初排 {r['数量']} 个" if r["数量"] else "未形成可用点列")
    )
    if task == "UWB":
        msg = f"{r['操作']} {r['数量']} 台"
    r["答复"] = f"{task}｜待核｜{msg}。{scale['说明']}。现场条件待核。"
    return r


def export_views(path, result, base, preview, numbered):
    if len(result["页面"]) != 1:
        raise ValueError("导出图片时请用 --page 指定一页")
    sheet = result["页面"][0]
    _, _, im, _ = next(pages(path, sheet["页码"], result["渲染DPI"] or 144))
    if base:
        im.save(base)
    if not preview:
        return
    if result["任务"] != "识图":
        parts = result.get("分项结果", {"单图": result})
        views = [r["分图预览"][0] for r in parts.values() if r["分图预览"]]
        if len(views) != len(parts):
            raise ValueError("有分区无可用点列，先不出图")
        render(im, views, preview, numbered)
        return
    if numbered:
        raise ValueError("识图只生成证据预览，点号图需运行规划")
    size = max(13, min(42, im.width // 70))
    width = max(im.width, size * 48)
    canvas = Image.new("RGB", (width, im.height + size * 5), "white")
    canvas.paste(im)
    draw = ImageDraw.Draw(canvas)
    # Keep the original printed dimensions legible for manual verification.
    occupied = [hint["文字框_像素"] for hint in sheet["尺寸文字"]]

    def tag(x, y, text, color, bottom=None):
        f = font(size)
        span = draw.textlength(text, font=f) + 16
        x = min(max(3, x), width - span - 4)
        for yy in (
            y - size * 2,
            y - size * 4,
            y - size * 6,
            (bottom or y) + size * 2,
            (bottom or y) + size * 4,
        ):
            if yy < 0 or yy + size * 1.6 >= im.height:
                continue
            if all(x + span < l or x > r or yy + size * 1.6 < t or yy > b for l, t, r, b in occupied):
                break
        yy = max(0, min(yy, im.height - size * 1.6))
        rect = (x, yy, x + span, yy + size * 1.6)
        occupied.append(rect)
        draw.rounded_rectangle(rect, radius=4, fill=color)
        draw.text((x + 8, yy + size * 0.77), text, font=f, fill="white", anchor="lm")

    for z in sheet["色区"]:
        pts = [tuple(p) for p in z["轮廓_像素"]]
        draw.line(pts + [pts[0]], "#354a96", width=2)
        tag(*pts[0], z["编号"] + "  ·  色区候选", "#354a96")
    for i, r in enumerate(sheet["比例"]["证据"], 1):
        if r.get("判定", "").startswith("同处"):
            continue
        color = "#01785f" if r.get("判定") in ("采用", "交叉验证") else "#c43f28"
        pts = [tuple(p) for p in r["端点_像素"]]
        draw.line(pts, color, width=3)
        bounds = r.get("外框_像素", pts)
        tag(
            min(x for x, y in bounds),
            min(y for x, y in bounds),
            f"#{i:02d}   {r['类别']}   {r['每米像素']:.2f} px/m",
            color,
            max(y for x, y in bounds),
        )
    scale = sheet["比例"]
    ppm = scale["每米像素"]
    summary = f"第 {sheet['页码']} 页    " + (f"每米 {ppm:.2f} 像素" if ppm else "未能标定")
    draw.rectangle((0, im.height, width, canvas.height), fill="#eef4fa")
    draw.text(
        (size, im.height + size * 1.35),
        summary + "    /    可信度  " + scale["可信度"],
        font=font(round(1.22 * size)),
        fill="#153557",
        anchor="lm",
    )
    draw.text((size, im.height + size * 3.45), scale["说明"], font=font(size), fill="#914122", anchor="lm")
    canvas.save(preview)
