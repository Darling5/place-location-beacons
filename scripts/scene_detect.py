"""Local candidate extraction for the optional scene planner. The source is read-only."""

from collections import defaultdict, Counter
from itertools import pairwise
import math
import re

import cv2
import numpy as np
from shapely import LineString, Polygon, Point, STRtree
from shapely.ops import polygonize

if __package__:
    from .curb_candidates import candidates as curb_candidates
    from .image_features import ocr_words
else:
    from curb_candidates import candidates as curb_candidates
    from image_features import ocr_words


EXCLUDE = re.compile(
    r"详图|大样|剖面|断面|结构图|构造图|示意图|节点图|DETAIL|SECTION|图框|图签|图例|轴网|标注|尺寸|中线|中心|管道|管线|管廊|排水|给水|电缆|信标|消防栓|绿化|管网|雨水|污水|LEGEND|BEACON|PIPE|DIMENSION|FRAME|BORDER|CENTER|CABLE|DRAIN|^TK$|^GCD$|^GXYZ",
    re.I,
)
NAMES = {
    "楼梯": r"楼梯|梯间|STAIR",
    "墙线": r"墙|WALL|FENCE",
    "道路": r"道路|路沿|路缘|路边|车行道|街道|ROAD|STREET|CURB|KERB",
    "建筑": r"建筑|建构筑物|楼栋|厂房|仓库|办公室|办公楼|泵房|配电室|门卫室|控制室|BUILDING|BLDG|WAREHOUSE|OFFICE|WORKSHOP",
}
LEVEL = re.compile(
    r"(?:^|[\s_\-]|第)(地下[一二三四五六七八九十\d]+层|[一二三四五六七八九十\d]+层|B?\d{1,2}F|B\d{1,2})(?=$|平面|布置|[\s_\-])",
    re.I,
)


def floor_key(s):
    s = str(s).upper().replace("地下", "B").removesuffix("层").removesuffix("F")
    s = s.replace("十", "10") if s in {"十", "B十"} else s
    return s.translate(str.maketrans("一二三四五六七八九", "123456789"))


def category(name):
    if EXCLUDE.search(name) or re.search(
        r"管架|管沟|架空管|燃气管|输油管|桥架|电力线|PIPING|SEWER|CONDUIT|(?<![A-Z])DUCT", name, re.I
    ):
        return "排除"
    if re.search(NAMES["建筑"], name, re.I) and re.search(NAMES["道路"], name, re.I):
        return "建筑"
    return next((k for k, v in NAMES.items() if re.search(v, name, re.I)), "候选")


def pair_edges(lines, metric, *, provenance=False, discard_ties=False):
    """Require reciprocal nearest partners within one source layer. Clip to overlap."""
    if len(lines) < 2:
        return
    tree = STRtree([LineString(t[0]) for t in lines])
    winners = {}
    ties = set()
    for i, ((p, q), src) in enumerate(lines):
        length = math.dist(p, q)
        if length <= 0 or metric and length < 8:
            continue
        ux, uy = (q[0] - p[0]) / length, (q[1] - p[1]) / length
        nx, ny = -uy, ux
        reach = min(35, length * 0.65) if metric else length * 0.65
        middle = Point((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
        neighbors = tree.query(middle.buffer(reach).envelope)
        if len(neighbors) > 500:
            continue
        for j in neighbors:
            j = int(j)
            if i == j:
                continue
            (a, b), other = lines[j]
            if other == src and not src.startswith("像素") and not src.startswith("闭合"):
                continue

            def proj(x):
                return (x[0] - p[0]) * ux + (x[1] - p[1]) * uy, (x[0] - p[0]) * nx + (x[1] - p[1]) * ny

            (u, d), (v, e) = sorted((proj(a), proj(b)))
            lo, hi = max(0, u), min(length, v)
            overlap = hi - lo
            width = abs((d + e) / 2)
            if round(width, 7) <= 0 or width > reach or abs(d - e) > 0.035 * width + 1e-7:
                continue
            if overlap < max(width * 1.6, 0.60 * max(length, v - u)):
                continue
            if metric and (not 2.4 <= width <= 35 or overlap < 8):
                continue

            def at(s):
                return [p[0] + s * ux + nx * (d + e) / 4, p[1] + s * uy + ny * (d + e) / 4]

            score = (round(width, 6), -overlap, j)
            if discard_ties and i in winners:
                best = winners[i][0]
                if score[0] == best[0] and abs(score[1] - best[1]) <= 1e-6:
                    ties.add(i)
                elif score < best:
                    ties.discard(i)
            if i not in winners or score < winners[i][0]:
                winners[i] = (score, j, [at(lo), at(hi)], width)
    for i, (_, j, pts, width) in winners.items():
        if j > i and j in winners and winners[j][1] == i and i not in ties and j not in ties:
            result = (pts, width, [lines[i][1], lines[j][1]])
            if provenance:
                yield (*result, [list(p) for p in (*lines[i][0], *lines[j][0])])
            else:
                yield result


class Detector:
    def __init__(self, metric):
        self.metric = metric
        self.data = {k: [] for k in ("道路", "建筑", "墙线", "楼梯", "楼层", "路口")}
        self.notes = Counter()
        self.lines = defaultdict(list)
        self.mixed_edges = defaultdict(list)
        self.arcs = defaultdict(list)
        self.texts = []
        self.background = []
        self.seen = set()

    def add(self, kind, pts, src, strong, why, **kw):
        pts = [[round(float(x), 7), round(float(y), 7)] for x, y in pts]
        if not pts or not all(math.isfinite(v) for p in pts for v in p):
            raise ValueError("场景含非法坐标")
        key = kind, tuple(sorted(map(tuple, pts))), kw.get("楼层")
        if key in self.seen:
            return
        self.seen.add(key)
        arr = self.data[kind]
        if len(arr) >= 2000:
            self.notes[kind + "候选超过上限，请分图"] += 1
            return
        prefix = {"道路": "R", "墙线": "W", "建筑": "B", "楼梯": "S", "楼层": "F", "路口": "J"}[kind]
        arr.append(
            {
                "编号": f"{prefix}{len(arr) + 1:03d}",
                "坐标": pts,
                "来源": src,
                "证据": why,
                "等级": "较强" if strong else "待辨认",
                **kw,
            }
        )

    def label(self, s, xy, src, *, cad_layer=None):
        s = s.strip()
        if not s or len(s) > 60:
            return
        # Height tags are building attributes, never a reason to split a site map.
        # Keep actual plan titles and ambiguous floor tags as level evidence.
        if cad_layer is not None and LEVEL.search(s) and not re.search(
            r"平面|布置|楼层|PLAN|LAYOUT", s, re.I
        ) and (
            re.search(r"建筑高度|建筑层数|BUILDING[_ -]?HEIGHT", cad_layer, re.I)
            or re.search(r"(?:^|\s)H(?:檐口)?\s*[=＝]\s*\d+(?:\.\d+)?\s*(?:m|米)(?:$|\s)", s, re.I)
        ):
            self.notes["建筑高度注记，未作为楼层平面"] += 1
            return
        for match in LEVEL.finditer(s.upper()):
            self.add("楼层", [xy], src, True, "楼层文字", 楼层=match[1])
        if re.search(
            r"图|剖面|说明|索引|编号|做法|详见|规格|比例|设计|标准|尺寸|结构|DETAIL|SECTION|PLAN|NOTES",
            s,
            re.I,
        ):
            return
        kind = category(s)
        if kind == "楼梯":
            self.add(kind, [xy], src, True, "楼梯标注位置，非上下口")
        if kind in ("道路", "建筑") and len(s) <= 18:
            if kind == "道路" and not re.fullmatch(
                r"(?:[A-Z0-9一二三四五六七八九十东西南北主次支厂区号\-]*)?(?:道路|车行道|街道)|(?:ROAD|STREET)(?:\s*[A-Z0-9-]+)?",
                s,
                re.I,
            ):
                return
            self.texts.append((kind, Point(xy), src))

    def outline(self, pts, src, kind):
        if len(pts) < 3:
            return
        poly = Polygon(pts)
        if not poly.is_valid or poly.area <= 0 or not self.metric and kind != "建筑":
            return
        if self.metric and not 12 <= poly.area <= 100000:
            return
        if kind != "建筑" and (len(pts) > 32 or poly.area / poly.envelope.area < 0.38):
            return
        self.add(
            "建筑",
            pts,
            src,
            kind == "建筑",
            "建筑图层闭合边界" if kind == "建筑" else "闭合区域，可能是房间、设备或图框",
        )

    def _cad_roads(self, items, *, arcs=False):
        try:
            for pts, src, why, metadata in curb_candidates(items, arcs=arcs):
                pending = metadata.get("路缘待核")
                if pending:
                    self.notes[pending] += 1
                self.add("道路", pts, src, not pending, why, **metadata)
        except (ValueError, OverflowError):
            self.notes["路缘过密或坐标超限，需分区核验"] += 1
        except RuntimeError:
            self.notes["路缘组件不可用，断线、变宽、曲线需另核"] += 1
            if arcs:
                return
            # Legacy installation. Only exact, independent straight pairs
            # can keep their previous grade without variable-width checks.
            for pts, width, src, edges in pair_edges(items, True, provenance=True, discard_ties=True):
                a, b, c, d = edges
                delta = abs((b[0]-a[0]) * (c[1]-d[1]) - (b[1]-a[1]) * (c[0]-d[0]))
                if delta > 1e-7 * math.dist(a, b):
                    continue
                self.add(
                    "道路", pts, src, True, "道路图层与平行边线",
                    净宽=round(width, 7), 路缘_米=edges,
                )

    def finish(self):
        for (layer, kind), items in self.lines.items():
            if kind == "道路" and self.metric:
                self._cad_roads(items)
                continue
            if kind == "道路" or kind == "候选" and self.metric:
                for pts, width, src, edges in pair_edges(items, self.metric, provenance=True):
                    self.add(
                        "道路",
                        pts,
                        src,
                        kind == "道路",
                        "道路图层与平行边线" if kind == "道路" else "平行边线，仅作候选",
                        净宽=round(width, 7),
                        **{("路缘_米" if self.metric else "路缘_图单位"): edges},
                    )
            if kind in ("建筑", "墙线"):
                for poly in polygonize([LineString(seg) for seg, _ in items]):
                    if not poly.interiors:
                        self.outline(list(poly.exterior.coords)[:-1], [layer], kind)
        for name in ("建筑", "道路"):
            labels = [(pt, src) for k, pt, src in self.texts if k == name]
            if not labels:
                continue
            tree = STRtree([p for p, s in labels])
            for row in self.data[name]:
                if row.get("路缘待核"):
                    continue
                shape = (
                    Polygon(row["坐标"])
                    if name == "建筑"
                    else LineString(row["坐标"]).buffer(row["净宽"] * 0.48, cap_style="flat")
                )
                hits = tree.query(shape, predicate="contains")
                if len(hits):
                    row.update(等级="较强", 证据=row["证据"].split("，")[0] + "与内部标注")
                    row["来源"].append(labels[int(min(hits))][1])
        # Second pass preserves old IDs and does not promote a recovered pair via a text label.
        for key, extra in self.mixed_edges.items():
            if not extra:
                continue
            handles = {src for _, src in extra}
            for pts, width, sources in pair_edges(self.lines[key] + extra, True):
                if handles.intersection(sources):
                    self.add(
                        "道路", pts, sources, False, "含弧折线中的直段配对，需确认道路和净宽",
                        净宽=round(width, 7),
                    )
        for arcs in self.arcs.values():
            self._cad_roads(arcs, arcs=True)
        # A wall and a facade inside the same identified building are not a street.
        buildings = [Polygon(r["坐标"]) for r in self.data["建筑"] if r["等级"] == "较强"]
        if buildings:
            footprint = STRtree(buildings)

            def internal(r):
                return bool(len(footprint.query(LineString(r["坐标"]), predicate="within")))

            self.data["道路"] = [r for r in self.data["道路"] if not internal(r)]
            for r in self.data["墙线"]:
                if internal(r) and r["等级"] == "待辨认":
                    r.update(等级="较强", 证据="建筑内连续粗线，需复核门洞")
        roads = self.data["道路"]
        if roads:
            tree = STRtree([LineString(r["坐标"]) for r in roads])
            for i, a in enumerate(tree.geometries):
                for j in tree.query(a, predicate="intersects"):
                    if j <= i:
                        continue
                    cross = a.intersection(tree.geometries[j])
                    if cross.geom_type != "Point":
                        continue
                    ids = [roads[k]["编号"] for k in (i, j)]
                    tips = sum(
                        min(Point(roads[k]["坐标"][n]).distance(cross) for n in (0, -1)) <= roads[k]["净宽"] / 2
                        for k in (i, j)
                    )
                    self.add(
                        "路口",
                        [cross.coords[0]],
                        ids,
                        False,
                        ("十字", "丁字", "拐角")[tips] + "候选，需核实实际拐角",
                    )
        return self.data


def cad_features(doc, space, scale):
    d = Detector(bool(scale))
    unit = scale or 1
    if space not in doc.layouts:
        raise ValueError("CAD 空间不存在")
    layers = {l.dxf.name for l in doc.layers if l.is_off() or l.is_frozen()}
    count = 0
    checked_layers = set()

    def arc(e, layer, src):
        if tuple(e.dxf.extrusion) != (0, 0, 1):
            return
        center = e.dxf.center
        start = e.dxf.start_angle % 360
        sweep = (e.dxf.end_angle - start) % 360
        d.arcs[layer, round(center.z * unit, 6)].append(
            ([center.x * unit, center.y * unit, e.dxf.radius * unit, start, sweep], src)
        )

    def visit(e, parent="", path="", depth=0):
        nonlocal count
        count += 1
        if count > 250000:
            raise ValueError("图元过多，请分图处理")
        layer = e.dxf.layer if e.dxf.layer != "0" or not parent else parent
        src = path + str(e.dxf.handle or depth)
        if layer in layers or e.dxf.get("invisible", 0):
            return
        typ = e.dxftype()
        if category(layer) == "排除":
            return
        if not path and layer not in checked_layers:
            checked_layers.add(layer)
            for match in LEVEL.finditer(layer.upper()):
                d.add("楼层", [[0, 0]], [layer], True, "图层名称，无图面位置", 楼层=match[1])

        def xy(p):
            return [float(p.x) * unit, float(p.y) * unit]

        if typ == "INSERT":
            name = e.dxf.name
            if category(name) == "排除":
                return
            if category(name) == "楼梯":
                d.add("楼梯", [xy(e.dxf.insert)], [src], True, "楼梯块基点，需核实上下口")
            if depth >= 4 or e.mcount > 1:
                d.notes["深层块或阵列跳过"] += 1
                return
            if e.block() is None or e.block().block.is_xref:
                d.notes["外参或缺失块未展开"] += 1
                return
            for i, sub in enumerate(e.virtual_entities()):
                visit(sub, layer, src + f"/{i}.", depth + 1)
            return
        if typ in ("TEXT", "MTEXT"):
            d.label(e.plain_text(), xy(e.dxf.insert), [src], cad_layer=layer)
            return
        kind = category(layer)
        if typ == "ARC" and kind == "道路" and scale:
            arc(e, layer, src)
            d.notes["圆弧仅核对同心路缘，需分段确认"] += 1
            return
        if typ == "LINE":
            verts = [e.dxf.start, e.dxf.end]
            closed = False
        elif typ in ("LWPOLYLINE", "POLYLINE"):
            if (typ == "LWPOLYLINE" and e.has_arc and not e.is_closed and scale
                    and kind in ("道路", "候选")):
                # A bulge belongs to the segment starting at that vertex, in OCS.
                # Do not infer a curb from a chord, an inclined run or a closed symbol.
                verts = list(e.vertices_in_wcs())
                bulges = [v[0] for v in e.get_points("b")]
                if len({round(p.z, 6) for p in verts}) == 1:
                    if kind == "道路":
                        for part in e.virtual_entities():
                            if part.dxftype() == "ARC":
                                arc(part, layer, src)
                    for (a, b), bulge in zip(pairwise(verts), bulges):
                        if bulge != 0:
                            continue
                        p, q = xy(a), xy(b)
                        if math.dist(p, q) < 8:
                            continue
                        if len(d.background) < 50000:
                            d.background.append([p, q])
                        key = (layer, round(a.z * unit, 6)) if kind == "道路" else layer
                        d.mixed_edges[key, kind].append(([p, q], src))
                d.notes["含弧折线只复核直段，弧段未纳入"] += 1
                return
            if typ == "POLYLINE" and not e.is_2d_polyline or e.has_arc:
                d.notes["曲线或三维折线跳过"] += 1
                return
            verts = list(e.vertices_in_wcs() if typ == "LWPOLYLINE" else e.points_in_wcs())
            closed = e.is_closed
        else:
            if typ in ("ARC", "SPLINE", "HATCH"):
                d.notes["弧线、样条或填充未矢量化"] += 1
            return
        if len(verts) < 2 or len({round(p.z, 6) for p in verts}) > 1:
            return
        pts = list(map(xy, verts))
        if pts[0] == pts[-1]:
            closed = True
            pts.pop()
        if len(pts) < 2:
            return
        if len(d.background) < 50000:
            d.background.append(pts + pts[: int(closed)])
        if kind == "楼梯":
            d.add(kind, [LineString(pts).centroid.coords[0]], [src], False, "楼梯图层，需核实上下口")
            return
        if kind == "墙线":
            d.add(kind, pts + pts[: int(closed)], [src], True, "墙线图层")
        if closed and (kind == "建筑" or kind == "候选" and scale):
            d.outline(pts, [src, layer], kind)
        if kind == "候选" and (closed or not scale):
            return
        if kind == "道路" and scale:
            layer = (layer, round(verts[0].z * unit, 6))
        for p, q in pairwise(pts + pts[: int(closed)]):
            if p == q or scale and (
                kind == "候选" and math.dist(p, q) < 8 or kind == "道路" and math.dist(p, q) < 1
            ):
                continue
            d.lines[layer, kind].append(([p, q], ("闭合" if closed and kind == "道路" else "") + src))

    for e in doc.layouts.get(space):
        visit(e)
    return d


def raster_features(im, words, ppm, use_ocr, evidence=()):
    """Use the same local Cartesian frame as image_plan. Retain pixel provenance."""
    d = Detector(bool(ppm))
    scale = ppm or 1

    def xy(x, y):
        return [float(x) / scale, (im.height - 1 - float(y)) / scale]

    rgb = np.asarray(im)
    labels = list(words)
    if use_ocr:
        labels.extend(ocr_words(rgb))
    for text, (l, t, r, b), source in labels:
        d.label(text, xy((l + r) / 2, (t + b) / 2), [source, [round(n) for n in (l, t, r, b)]])
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    if gray.mean() < 120:
        gray = 255 - gray
    _, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    # Mask recognized labels before looking for long, uninterrupted strokes.
    for _, (l, t, r, b), _ in labels:
        ink[max(0, int(t)) : int(b) + 1, max(0, int(l)) : int(r) + 1] = 0
    # Exclude scale symbols (including containers) from road and building evidence.
    for item in evidence:
        if "外框_像素" in item:
            corners = np.rint(item["外框_像素"]).astype(np.int32)
            cv2.fillConvexPoly(ink, corners, 0)
            cv2.polylines(ink, [corners], True, 0, 3)
    minimum = max(37, round(2 * scale) | 1)
    for horizontal in (True, False):
        kernel = np.ones((1, minimum) if horizontal else (minimum, 1), np.uint8)
        cleaned = cv2.morphologyEx(ink, cv2.MORPH_OPEN, kernel)
        contours = cv2.findContours(cleaned, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
        for n, c in enumerate(contours):
            x, y, w, h = cv2.boundingRect(c)
            long, thin = (w, h) if horizontal else (h, w)
            if long < 8 * thin or thin > max(14, 0.65 * scale):
                continue
            src = f"像素{x},{y},{w},{h}"
            if horizontal:
                a, b = xy(x, y + (h - 1) / 2), xy(x + w - 1, y + (h - 1) / 2)
            else:
                a, b = xy(x + (w - 1) / 2, y), xy(x + (w - 1) / 2, y + h - 1)
            if not ppm or long / scale >= 8:
                d.lines["像素", "候选"].append(([a, b], src))
            if thin >= 4 and (not ppm or 0.10 <= thin / scale <= 0.6):
                d.add("墙线", [a, b], [src], False, "连续粗线，需排除路沿或设备")
    contours = cv2.findContours(ink, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
    for c in sorted(contours, key=cv2.contourArea, reverse=True)[:2000]:
        if cv2.contourArea(c) < 600:
            break
        x, y, w, h = cv2.boundingRect(c)
        if w * h > 0.90 * im.width * im.height or min(w, h) < 20:
            continue
        box = cv2.minAreaRect(c)
        a, b = box[1]
        if not a * b or cv2.contourArea(c) < 0.45 * a * b:
            continue
        pts = cv2.approxPolyDP(c, max(1.5, cv2.arcLength(c, True) * 0.004), True).reshape(-1, 2)
        src = f"像素{x},{y},{w},{h}"
        if len(pts) >= 4 and max(a, b) / min(a, b) < 4.5:
            d.outline([xy(*p) for p in pts], [src], "候选")
        if len(pts) == 4 and max(a, b) > 2.8 * min(a, b) and abs(box[2] % 90 - 45) < 42:
            corners = [xy(*p) for p in cv2.boxPoints(box)]
            for i in range(4):
                p, q = corners[i], corners[(i + 1) % 4]
                if math.dist(p, q) * scale > max(a, b) * 0.95:
                    d.lines["斜线", "候选"].append(([p, q], src + f"/{i}"))
    return d
