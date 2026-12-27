"""Beta scene-to-plan adapter. No CAD writes or network access."""

from copy import deepcopy
from hashlib import sha256
import json
import math
from itertools import pairwise

from PIL import Image, ImageDraw
from shapely import LineString, Point, Polygon
from shapely.ops import unary_union

if __package__:
    from .contracts import InputError, validate
    from .cad_inventory import open_drawing
    from .cad_survey import resolve
    from .scene_detect import cad_features, raster_features, floor_key
    from .image_plan import inspect_pages, convert
    from .image_features import pages
    from .render_preview import font, render
    from .road_conflicts import measured_road, road_conflicts, road_notes, survey_road
    from .joint_plan import batches as junction_batches, edge_review
    from .unit_draft import references
    from .plan_bluetooth import survey
    from .plan_uwb import plan
else:
    from contracts import InputError, validate
    from cad_inventory import open_drawing
    from cad_survey import resolve
    from scene_detect import cad_features, raster_features, floor_key
    from image_plan import inspect_pages, convert
    from image_features import pages
    from render_preview import font, render
    from road_conflicts import measured_road, road_conflicts, road_notes, survey_road
    from joint_plan import batches as junction_batches, edge_review
    from unit_draft import references
    from plan_bluetooth import survey
    from plan_uwb import plan


def cad_canvas(det, scene):
    pts = [
        p for rows in scene.values() for r in rows if not r["证据"].startswith("图层名称") for p in r["坐标"]
    ]
    for r in scene["道路"]:
        for x, y in r["坐标"]:
            dist = r["净宽"] / 2
            pts.extend([(x - dist, y - dist), (x + dist, y + dist)])
    if not pts:
        pts = [p for line in det.background for p in line] or [[0, 0], [1, 1]]
    xs, ys = zip(*pts)
    scale = min(1800 / max(1, max(xs) - min(xs)), 1240 / max(1, max(ys) - min(ys)))
    x0, y0 = 60 - min(xs) * scale, 60 + max(ys) * scale
    im = Image.new("RGB", (1920, 1360), "white")
    draw = ImageDraw.Draw(im)
    for line in det.background:
        draw.line([(x0 + x * scale, y0 - y * scale) for x, y in line], "#c0cad4", width=1)
    return im, (x0, y0, scale)


def review(scene, settings, token):
    if settings.get("核对码", token) != token:
        raise InputError("SCENE", "核对码", "图纸、标定、页码或识别内容已变化，请重新识图")
    if set(settings) & {"道路", "墙线", "建筑", "室内建筑", "实测净宽_米", "实测安装横距_米"} and not settings.get("核对码"):
        raise InputError("SCENE", "核对码", "按编号选取前请从本次识图结果复制核对码")
    keep = {}
    for kind in ("道路", "建筑", "墙线"):
        index = {r["编号"]: r for r in scene[kind]}
        keys = set(settings.get(kind, []))
        if kind == "建筑" and "室内建筑" in settings:
            keys.add(settings["室内建筑"])
        if not keys.issubset(index):
            raise ValueError(kind + "编号不在本页候选中")
        keep[kind] = [
            r
            for k, r in index.items()
            if k in keys or (r["等级"] == "较强" and (kind != "道路" or kind not in settings))
        ]
    if set(settings.get("实测净宽_米", {})) - {r["编号"] for r in keep["道路"]}:
        raise ValueError("实测净宽必须绑定本次采用的道路")
    if set(settings.get("实测安装横距_米", {})) - {r["编号"] for r in keep["道路"]}:
        raise ValueError("实测安装横距必须绑定本次采用的道路")
    return keep


def road_plan(keep, scene, settings, sheet, issues, joints=None):
    blocks = [(r["编号"], Polygon(r["坐标"])) for r in keep["建筑"]]
    blocks.extend((r["编号"], LineString(r["坐标"])) for r in keep["墙线"])
    widths = settings.get("实测净宽_米", {})
    edges = settings.get("实测安装横距_米", {})
    rows = [measured_road(r, widths, edges) for r in keep["道路"]]
    scale = None
    if sheet and sheet["比例"]["可信度"] != "已知尺寸":
        scale = (sheet["比例"]["每米像素"], *sheet["比例"]["每米像素参考范围"])
    withheld = road_conflicts(rows, scene["路口"], blocks, uncertainty=scale, measured=widths)
    joined = set()
    if joints is not None and settings.get("路口联合初排"):
        blockers = {**scene, "建筑": [{**r, "等级": "较强"} for r in keep["建筑"]]}
        try:
            rejected = edge_review(rows, widths)
            withheld.update(rejected)
            active = [r for r in rows if r["编号"] not in rejected]
            joints.extend(junction_batches(active, blockers, measured=widths, uncertainty=scale))
        except (RuntimeError, OSError, ImportError):
            issues.append("路口组件不可用，本次仅尝试独立路段。")
        for joint in joints:
            joined.update(joint["roads"])
            name = "、".join(joint["roads"])
            issues.extend(f"{name} {s}" for s in joint["notes"])
    issues.extend(reason for key, reason in withheld.items() if key not in joined)
    for r in rows:
        if r["编号"] not in withheld and r["编号"] not in joined:
            yield survey_road(r)


def junction_source(joints, rows, widths):
    """Use ordinary BL point and junction records so corner validation still runs."""
    by_key = {r["编号"]: widths.get(r["编号"], r["净宽"]) for r in rows}
    sites, nodes = [], []
    for i, joint in enumerate(joints, 1):
        name = f"JX{i:03d}"
        ids = [f"{name}-{n}" for n in range(1, len(joint["points"]) + 1)]
        corners = joint["corners"]
        for n, xy in enumerate(joint["points"]):
            sites.append({"点号": ids[n], "坐标_米": xy, "类别": "路口" if n in corners else "道路"})
        nodes.append({
            "名称": name,
            "宽度_米": max(by_key[k] for k in joint["roads"]),
            "点号": [ids[n] for n in corners],
            "拐角_米": joint["anchors"],
        })
    return {"点位": sites, "路口": nodes}


def indoor_plan(keep, settings, floor, issues):
    """Sample an inset perimeter. Reject links crossing walls. No invented stair roles."""
    if not floor or not settings.get("装置"):
        raise ValueError("室内初排须明确装置和楼层")
    asset = settings["装置"]
    building = next(r for r in keep["建筑"] if r["编号"] == settings["室内建筑"])
    shape = Polygon(building["坐标"])
    if not shape.is_valid:
        raise ValueError("室内轮廓无效")
    inset = shape.buffer(-0.3, join_style="mitre")
    if inset.is_empty or inset.geom_type != "Polygon" or inset.interiors:
        raise ValueError("轮廓过窄或分裂，请分房间处理")
    walls = unary_union([LineString(r["坐标"]) for r in keep["墙线"]])
    ring = inset.exterior
    count = math.ceil(ring.length / 10)
    if count < 3 or ring.length / count < 8 or count > 500:
        raise ValueError("内侧周长无法按 8–10 米均分，请分区复核")

    # Vary the starting phase to find a perimeter with fewer obstructed spans.
    def trial(phase):
        pts = [ring.interpolate((i + phase) * ring.length / count) for i in range(count)]
        gaps = []
        for i, (a, b) in enumerate(pairwise(pts + [pts[0]])):
            link = LineString([a, b])
            if link.intersects(walls) or not shape.covers(link) or link.length < 8 - 1e-6:
                gaps.append(i)
        return pts, gaps

    pts, gaps = min((trial(j / 16) for j in range(16)), key=lambda v: len(v[1]))
    invalid = set(gaps) | {(i + 1) % count for i in gaps}
    if gaps:
        issues.append(f"内侧有 {len(gaps)} 段穿墙、越界或转角距离不足，已撤下相邻点，需补测")
    sites = [
        {"点号": f"I{i + 1:03d}", "坐标_米": [p.x, p.y], "装置": asset, "楼层": floor, "类别": "室内"}
        for i, p in enumerate(pts)
        if i not in invalid
    ]
    if not sites:
        raise ValueError("室内边线没有可用点段，请核实墙线和可安装面")
    issues.append("室内仅沿轮廓内退 0.3 米试排，复核房间内部覆盖、安装面、楼梯上下口及中部换层")
    return {"装置楼层": [{"装置": asset, "楼层": floor}], "点位": sites}


def uwb_plan(opts, keep, floor, sheet, doc, frame, issues):
    source = deepcopy(opts.get("规划"))
    if not source:
        raise ValueError("UWB 内测需提供规划、模式、区域及实测候选站")
    for zone in source.get("区域", []):
        if floor and isinstance(zone, dict):
            zone.setdefault("楼层", floor)
    if sheet:
        source = convert(source, sheet, "UWB")
    else:
        validate("UWB", source)
        if any(k in source for k in ("空间", "每图单位米", "底图标定", "比例复核依据")):
            raise ValueError("只在顶层声明场景标定")

        def uses_handles(obj):
            if isinstance(obj, dict):
                return any(k.endswith("句柄") or uses_handles(v) for k, v in obj.items())
            return isinstance(obj, list) and any(uses_handles(v) for v in obj)

        if uses_handles(source):
            source = resolve(doc, {**frame, **source})
    levels = {z["楼层"] for z in source["区域"]}
    if len(levels) != 1 or floor and floor_key(next(iter(levels))) != floor_key(floor):
        raise ValueError("区域与识别楼层不符，单图只支持一个楼层")
    level = next(iter(levels))
    lines = [r["坐标"] for r in keep["墙线"]]
    # A footprint blocks rays at its exterior. The interior remains usable.
    lines.extend(r["坐标"] + [r["坐标"][0]] for r in keep["建筑"])
    if lines:
        source.setdefault("楼层障碍", {}).setdefault(level, []).extend({"墙线_米": l} for l in lines)
        issues.append(f"新增 {len(lines)} 条墙线或建筑外边界，试算按全高遮挡，门窗、材质及实际高度待测")
    return source, level


def scene_workflow(path, opts, task, page, dpi, media=None, *, cad_opener=None):
    if task == "自动":
        task = "识图"
    if task not in ("BL", "UWB", "识图"):
        raise InputError("TASK", "--task", "内测只支持识图、BL、UWB，混合部署请分区运行")
    opts = deepcopy(opts)
    settings = opts.pop("场景", {})
    validate("场景", settings)
    if settings.get("图单位草稿") and (task != "BL" or settings.get("室内建筑")):
        raise ValueError("图单位草稿仅用于蓝牙道路参考")
    if "规划" in opts and task != "UWB":
        raise ValueError("内测仅 UWB 接受规划字段，蓝牙按场景编号选择范围")
    if task != "BL" and set(settings) & {"室内建筑", "装置", "实测净宽_米", "实测安装横距_米", "路口联合初排"}:
        raise ValueError("室内建筑、装置、净宽及安装横距仅用于蓝牙初排")
    if (
        ("室内建筑" in settings) != ("装置" in settings)
        or "室内建筑" in settings
        and set(settings) & {"道路", "实测净宽_米", "实测安装横距_米", "路口联合初排"}
    ):
        raise ValueError("室内建筑和装置需成对提供，室内外须分图")
    sheet = doc = im = None
    frame = {}
    issues = []
    cad = path.suffix.lower() in (".dwg", ".dxf")
    if cad:
        if page is not None or dpi is not None:
            raise ValueError("CAD 请用空间选图")
        frame = {k: v for k, v in opts.items() if k != "规划"}
        validate("图面", frame)
        doc, warnings = (open_drawing if cad_opener is None else cad_opener)(path)
        issues += warnings
        space = frame.setdefault("空间", "Model")
        unit = frame.get("每图单位米")
        declared = {1: 0.0254, 2: 0.3048, 4: 0.001, 5: 0.01, 6: 1}.get(doc.units)
        if (
            space.lower() == "model"
            and unit
            and declared
            and abs(unit - declared) > 1e-10
            and not frame.get("比例复核依据", "").strip()
        ):
            raise ValueError("图头单位与换算值冲突，请提供比例复核依据")
        det = cad_features(doc, space, unit)
        if not unit:
            issues.append("缺少每图单位米，当前仅按图单位显示候选")
        info = {**frame, "图头单位代码": doc.units}
    elif path.suffix.lower() in (".png", ".jpg", ".jpeg", ".pdf"):
        validate("图片", opts)
        if "页码" in opts:
            if page is not None and opts["页码"] != page:
                raise ValueError("配置页码不符")
            page = opts["页码"]
        dpi = 144 if dpi is None else dpi
        if path.suffix.lower() == ".pdf" and page is None:
            import pypdfium2

            with pypdfium2.PdfDocument(path) as pdf:
                if len(pdf) > 1:
                    raise InputError("PAGE", "--page", "内测请显式选择一页，避免楼层串页")
        sheets, total = inspect_pages(path, page, dpi, opts)
        sheet = sheets[0]
        _, _, im, words = next(pages(path, page, dpi))
        cal = sheet["比例"]
        unit = cal["每米像素"] if cal["允许初排"] else None
        issues.append(cal["说明"])
        det = raster_features(im, words, unit, opts.get("OCR", True), cal["证据"])
        reg = (0, im.height - 1, unit or 1)
        info = {"页面": sheets, "总页数": total, "渲染DPI": dpi}
    else:
        raise ValueError("内测需要 CAD、图片或 PDF 原图")
    scene = det.finish()
    if cad:
        im, reg = cad_canvas(det, scene)
    if media is not None:
        media.update(image=im, transform=reg)
        if cad and media.get("include_cad"):
            media["cad_doc"] = doc
    if not any(scene.values()):
        issues.append("当前空间无可用候选，请核实图层、布局和比例")
    if det.notes:
        issues.extend(f"{k} {v} 处" for k, v in det.notes.items())
    issues.append("内测结果须核对比例、区域、楼层、未识别障碍和现场安装条件")
    digest = sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1048576), b""):
            digest.update(block)
    digest.update(json.dumps([info, scene], sort_keys=True, allow_nan=False).encode())
    token = digest.hexdigest()[:20]
    keep = review(scene, settings, token)
    names = {floor_key(r["楼层"]): r["楼层"] for r in scene["楼层"]}
    floor = settings.get("楼层") or (next(iter(names.values())) if len(names) == 1 else None)
    if len(names) > 1:
        issues.append("发现多个楼层，请按楼层拆图")
    if any(len(keep[k]) < len(scene[k]) for k in ("墙线", "建筑")):
        issues.append("部分墙线或建筑尚未辨认，未纳入遮挡检查，须对照识图结果")
    if floor and task == "BL" and "室内建筑" not in settings:
        issues.append("已识别楼层文字，道路仍按全景初排，需确认部署范围")
    if settings.get("楼层") and names and floor_key(floor) not in names:
        raise ValueError("指定楼层与图面冲突")
    summary = {k: len(v) for k, v in scene.items()}
    meta = {
        **info,
        "内测": True,
        "场景": scene,
        "核对码": token,
        "候选统计": summary,
        "坐标单位": "米" if unit else ("图单位" if cad else "像素"),
        "底图变换": {"原点像素": list(reg[:2]), "每单位像素": reg[2]},
        "本层": floor,
        "采用编号": {k: [r["编号"] for r in v] for k, v in keep.items()},
    }
    if task == "识图":
        counts = "、".join(k + str(n) for k, n in summary.items())
        return {
            **meta,
            "任务": task,
            "状态": "待核",
            "数量": None,
            "待核": issues,
            "答复": f"识图｜内测待核｜候选 {counts}。"
            + ("请核对编号与范围。" if unit else "缺少可靠比例，暂不布点。"),
        }
    if not unit and settings.get("实测安装横距_米"):
        raise ValueError("使用实测安装横距前请先确认图纸比例")
    if not unit and settings.get("图单位草稿"):
        refs, notes = references(keep["道路"][:200], scene)
        return {
            **meta, "任务": task, "状态": "待核", "数量": None, "自动计量": False,
            "图单位草稿": refs, "待核": issues + notes,
            "答复": f"图单位草稿｜路缘参考 {len(refs)} 处。请标定后重新初排，暂不计量。",
        }
    if not unit:
        raise InputError(
            "SCALE", "标定", sheet["比例"]["说明"] if sheet else "缺少可靠比例，请先识图并提供实测标定"
        )
    if len(names) > 1:
        raise ValueError("多个楼层不能共用布点，请分图")
    if task == "UWB" and "道路" in settings:
        raise ValueError("UWB 请用规划区域选址，不能用道路编号替代")
    if any("超过上限" in k for k in det.notes):
        raise ValueError("识别结果不完整，请分图处理")
    reference = {"原点像素": list(reg[:2]), "每米像素": reg[2]}
    if task == "BL":
        joints = []
        if settings.get("室内建筑"):
            source = indoor_plan(keep, settings, floor, issues)
            reference.update(地图=settings["装置"], 楼层=floor)
            meta["采用编号"]["道路"] = []
        else:
            if floor and floor_key(floor) not in ("1", "0"):
                raise ValueError("楼层平面不能自动作为全景道路图")
            roads = list(road_plan(keep, scene, settings, sheet, issues, joints))
            if not roads and not joints:
                raise InputError(
                    "SCENE",
                    "道路",
                    "未得到可用道路。"
                    + ("；".join(issues[-3:]) if keep["道路"] else "请核实候选编号与道路范围"),
                )
            source = {"道路": roads} if roads else {}
            meta["采用编号"]["道路"] = [r["名称"] for r in roads]
            if joints:
                source.update(junction_source(joints, keep["道路"], settings.get("实测净宽_米", {})))
                meta["路口草稿"] = joints
                meta["采用编号"]["道路"].extend(k for j in joints for k in j["roads"])
            reference.update(地图="全景")
        validate("BL", source)
        source["底图标定"] = [reference]
        result = survey(source, roads_first=bool(joints))
        if joints:
            for view in result["分图预览"]:
                indices = {p["点号"]: p["编号"] for p in view["参考图点位"]}
                for i, joint in enumerate(joints, 1):
                    for run in joint["runs"]:
                        ids = [indices[f"JX{i:03d}-{n + 1}"] for n in run]
                        view["道路测距线"].extend([a, b] for a, b in zip(ids, ids[1:]))
                view["示意线"] = view["道路测距线"]
        count = result["初排点数"] or None
    else:
        source, level = uwb_plan(opts, keep, floor, sheet, doc, frame, issues)
        meta.update(本层=level)
        meta["采用编号"]["道路"] = []
        source["底图标定"] = [{**reference, "楼层": level}]
        result = plan(source)
        count = result["基站总数"]
    for view in result["分图预览"]:
        view.update(图片初排=True, 复核说明="场景内测初排，识别范围、遮挡及安装条件待实测。")
        if sheet and any(
            not (0 <= p["横坐标像素"] < im.width and 0 <= p["纵坐标像素"] < im.height)
            for p in view["参考图点位"]
        ):
            raise ValueError("点位位于底图之外，请检查标定")
    issues.extend(result["待核"])
    if task == "BL" and "室内建筑" not in settings:
        widths = settings.get("实测净宽_米", {})
        edges = settings.get("实测安装横距_米", {})
        for row in keep["道路"]:
            if result["道路"].get(row["编号"], {}).get("点号列"):
                issues.extend(road_notes(measured_road(row, widths, edges), widths))
    msg = f"初排 {count} 个" if count else "无可用点列"
    if task == "BL" and "室内建筑" not in settings:
        usable = sum(bool(rec["点号列"]) for rec in result["道路"].values())
        msg += f"，已排 {usable} 段，共识别 {len(scene['道路'])} 段候选"
        if joints:
            msg += f"，另出 {len(joints)} 处路口草稿，含 {sum(len(j['arms']) for j in joints)} 条支臂，暂不计量"
    if task == "UWB":
        msg = f"{result['操作']} {count} 台"
    return {
        **result,
        **meta,
        "解析输入": source,
        "任务": task,
        "状态": "待核",
        "数量": count,
        "待核": issues,
        "答复": f"{task}｜场景内测待核｜{msg}。现场条件与识别范围待核。"
        + (sheet["比例"]["说明"] if sheet else ""),
    }


def export_scene(media, r, base, proof, ids):
    image = media["image"]
    if base:
        image.save(base)
    if not proof:
        return
    if "图单位草稿" in r:
        x0, y0, scale = media["transform"]
        preview = image.convert("RGB")
        draw = ImageDraw.Draw(preview)
        for ref in r["图单位草稿"]:
            a, b = ref["坐标"]
            x, y = x0 + scale * a, y0 - scale * b
            draw.ellipse((x - 5, y - 5, x + 5, y + 5), fill="#bc530a", outline="white")
            if ids:
                draw.text((x + 6, y), ref["点号"], fill="#782f00", font=font(13))
        draw.rectangle((0, 0, 275, 28), fill="white")
        draw.text((6, 4), "图单位草稿 · 未标定 · 不计量", fill="#782f00", font=font(16))
        preview.save(proof)
        return
    if r["任务"] != "识图":
        if not r["数量"] or not r["分图预览"]:
            raise ValueError("无可用点列，暂不出图")
        render(image, r["分图预览"], proof, ids)
        return
    if ids:
        raise ValueError("识图预览已经包含对象编号")
    x0, y0, scale = media["transform"]
    colors = {
        "建筑": "#3262ae",
        "道路": "#007458",
        "墙线": "#b53b34",
        "楼层": "#6145ae",
        "楼梯": "#983c85",
        "路口": "#a25002",
    }
    size = min(36, max(14, image.width // 85))
    canvas = Image.new("RGB", (max(size * 52, image.width), image.height + size * 6), "#eff4f9")
    canvas.paste(image)
    draw = ImageDraw.Draw(canvas)
    occupied = []
    for i, (name, color) in enumerate(colors.items()):
        draw.text(
            (size * (1 + 8 * i), image.height + size),
            name + " " + str(r["候选统计"][name]),
            fill=color,
            font=font(size),
        )
        for row in r["场景"][name]:
            if row["证据"].startswith("图层名称"):
                continue
            pts = [(x0 + x * scale, y0 - y * scale) for x, y in row["坐标"]]
            if name == "建筑":
                pts.append(pts[0])
            if len(pts) > 1:
                draw.line(pts, fill=color, width=max(2, size // 6))
            x, y = pts[0] if name != "道路" else LineString(pts).interpolate(0.5, normalized=True).coords[0]
            draw.ellipse((x - 4, y - 4, x + 4, y + 4), fill=color)
            label = row["编号"] + ("?" if row["等级"] != "较强" else "") + row.get("楼层", "")
            width = draw.textlength(label, font=font(size)) + 12
            if name in ("楼层", "楼梯"):
                x += size * 3.5
            xx = max(0, min(x + 5, image.width - width))
            for dy in (-3.5, 2, -5, 4) if name in ("楼层", "楼梯") else (-1.6, 0.3, -3.2, 2, -5, 4):
                yy = y + dy * size
                if yy < 0 or yy + size * 1.5 > image.height:
                    continue
                if any(
                    xx + width > l and xx < t and yy + size * 1.5 > u and yy < b for l, u, t, b in occupied
                ):
                    continue
                rect = (xx, yy, xx + width, yy + size * 1.5)
                draw.rounded_rectangle(rect, radius=4, fill=color)
                draw.text((xx + 6, yy + 0.72 * size), label, fill="white", font=font(size), anchor="lm")
                occupied.append(rect)
                break
    draw.text(
        (size, image.height + size * 3.4),
        "内测识图   ·   ? 需辨认   ·   单位 " + r["坐标单位"] + "   ·   密集区编号见 JSON",
        font=font(size),
        fill="#253955",
    )
    canvas.save(proof)
