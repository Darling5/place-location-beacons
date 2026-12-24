"""Convert named CAD geometry to measured plan inputs. Never derive scale from extents."""

from copy import deepcopy

if __package__:
    from .uwb_geometry import number
else:
    from uwb_geometry import number


def vertices(e, closed=False):
    if e.dxftype() == "LINE" and not closed:
        pts = [e.dxf.start, e.dxf.end]
    elif e.dxftype() == "LWPOLYLINE" and e.closed == closed and not e.has_arc:
        pts = list(e.vertices_in_wcs())
    else:
        raise ValueError(f"{e.dxf.handle} 需要无弧段的闭合轮廓或开放直线")
    if len(pts) < (3 if closed else 2) or len({p.z for p in pts}) > 1:
        raise ValueError("图元缺顶点或不在同一水平面")
    return pts


def road_pair(edges, scale):
    if len(edges) != 2:
        raise ValueError("每条道路需要两条边线")
    a, b = [vertices(e) for e in edges]
    if a[0].z != b[0].z:
        raise ValueError("两侧边线高程不符")

    def endpoints(v):
        start, end = sorted((v[0], v[-1]))
        length = start.distance(end)
        if not length or any(
            abs((p - start).cross(end - start).magnitude / length) * scale > 1e-6 for p in v
        ):
            raise ValueError("道路边线有折弯或长度为零")
        if v[0] != start:
            v.reverse()
        if any(p.distance(start) >= q.distance(start) for p, q in zip(v, v[1:])):
            raise ValueError("边线折返或顶点重复")
        return start, end

    p, q = endpoints(a)
    u, v = endpoints(b)
    if (q - p).dot(v - u) < 0:
        u, v = v, u
    width = p.distance(u) * scale
    if (
        width <= 0
        or ((q - p) - (v - u)).magnitude * scale > 1e-6
        or abs((p - u).dot((q - p).normalize())) * scale > 1e-6
    ):
        raise ValueError("道路边线须平行、端部对齐且宽度为正")
    return {
        "中心线_米": [[t.x * scale, t.y * scale] for t in (p.lerp(u), q.lerp(v))],
        "净宽_米": round(width, 9),
    }


def resolve(doc, source):
    data = deepcopy(source)
    scale = number(data.pop("每图单位米", None))
    if scale <= 0:
        raise ValueError("每图单位米需为已确认的正数")
    space = data.pop("空间", None)
    if not space or space not in doc.layouts:
        raise ValueError("请明确一个有效的 CAD 空间，布局间不可混用坐标")
    layout = doc.layouts.get(space)
    declared = {1: 0.0254, 2: 0.3048, 4: 0.001, 5: 0.01, 6: 1}.get(doc.units)
    if (
        layout.is_modelspace
        and declared
        and abs(declared - scale) > 1e-10
        and not str(data.pop("比例复核依据", "") or "").strip()
    ):
        raise ValueError("图头单位与换算值冲突，需用已知尺寸核实并填写比例复核依据")
    by_handle = {e.dxf.handle: e for e in layout}
    imported = set()

    def get(k):
        if not isinstance(k, str) or k.upper() not in by_handle:
            raise ValueError(f"指定空间中找不到句柄 {k}")
        imported.add(k.upper())
        return by_handle[k.upper()]

    def line(k, closed=False):
        return [[v.x * scale, v.y * scale] for v in vertices(get(k), closed)]

    def substitute(obj, key, value):
        if key in obj:
            raise ValueError(f"导入图元与手填 {key} 冲突")
        obj[key] = value

    used = set()
    for road in data.get("道路", []):
        if "边线句柄" in road or "边线图层" in road:
            if "边线句柄" in road and "边线图层" in road:
                raise ValueError("边线句柄与图层只能指定一种")
            if "边线句柄" in road:
                keys = road.pop("边线句柄")
                if not isinstance(keys, list):
                    raise ValueError("边线句柄必须为列表")
                edges = [get(k) for k in keys]
            else:
                layer = road.pop("边线图层")
                edges = [
                    e
                    for e in by_handle.values()
                    if e.dxf.layer == layer and e.dxftype() in ("LINE", "LWPOLYLINE")
                ]
            for e in edges:
                if e.dxf.handle in used:
                    raise ValueError("重复使用道路边线")
                used.add(e.dxf.handle)
                imported.add(e.dxf.handle)
            for k, v in road_pair(edges, scale).items():
                substitute(road, k, v)
            road["来源句柄"] = [e.dxf.handle for e in edges]
        elif "中心线句柄" in road:
            handle = road.pop("中心线句柄")
            centerline = line(handle)
            if handle.upper() in used:
                raise ValueError("重复使用道路图元")
            used.add(handle.upper())
            substitute(road, "中心线_米", centerline)
    floors = set()
    for z in data.get("区域", []):
        if "轮廓句柄" in z or "路径句柄" in z or any("位置句柄" in a for a in z["候选基站"]):
            floors.add(z["楼层"])
        for k in ("轮廓", "路径"):
            if k + "句柄" in z:
                substitute(z, k + "_米", line(z.pop(k + "句柄"), k == "轮廓"))
        for a in z["候选基站"]:
            if "位置句柄" not in a:
                continue
            e = get(a.pop("位置句柄"))
            if e.dxftype() == "CIRCLE":
                v = e.ocs().to_wcs(e.dxf.center)
            elif e.dxftype() == "POINT":
                v = e.dxf.location
            else:
                raise ValueError("候选位置请指定 POINT 或 CIRCLE")
            substitute(a, "坐标_米", [v.x * scale, v.y * scale, number(a.pop("安装高度_米"))])
    for floor, obstacles in data.get("楼层障碍", {}).items():
        for o in obstacles:
            for k in ("轮廓", "墙线"):
                if k + "句柄" in o:
                    floors.add(floor)
                    substitute(o, k + "_米", line(o.pop(k + "句柄"), k == "轮廓"))
    if len(floors) > 1:
        raise ValueError("同一 CAD 空间仅绑定一个楼层，其他层请传分层实测坐标")
    if not imported:
        raise ValueError("尚未指定任何来源图元，纯实测 JSON 请直接作为输入")
    return data


def catalog(doc, warnings):
    """Small routing index. No layer, label or block is an instruction."""
    groups = {}
    for layout in doc.layouts:
        for e in layout:
            if e.dxftype() not in {"LWPOLYLINE", "LINE", "CIRCLE", "INSERT", "POINT", "ARC", "POLYLINE"}:
                continue
            key = layout.name, e.dxf.layer, e.dxftype()
            row = groups.setdefault(
                key, {"空间": key[0], "图层": key[1], "图元": key[2], "数量": 0, "句柄示例": []}
            )
            row["数量"] += 1
            if len(row["句柄示例"]) < 8:
                row["句柄示例"].append(e.dxf.handle)
    return {
        "任务": "识图",
        "状态": "待核",
        "数量": None,
        "图头单位代码": doc.units,
        "图层索引": [groups[k] for k in sorted(groups)],
        "待核": warnings + ["核对空间、图层归属和每图单位米"],
        "答复": "识图｜待核｜已列出各空间的图层及图元。请确认比例和目标图元，暂不报安装数量。",
    }
