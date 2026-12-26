"""Measured Bluetooth placement. Coordinates and distances in metres, heights in cm."""

from __future__ import annotations

import math
import warnings

MIN_SPACING = 8
MAX_SPACING = 10
WIDE_ROAD = 10


def wide(width):
    if not math.isfinite(width) or width <= 0:
        raise ValueError("需要实测的正路宽（米）")
    return width >= WIDE_ROAD


def junction_counts(width):
    return (4,) if wide(width) else (1, 2)


def xy(point):
    if len(point) != 2 or not all(math.isfinite(v) for v in point):
        raise ValueError("需要有限的平面坐标")
    return tuple(point)


def plan_road(centerline, width, maximum=MAX_SPACING, *, minimum=None, edge_distance=None, candidates=False):
    """One continuous straight road. Include intermediate CAD vertices, not junctions.

    The surveyed width selects the mode. The measured separation of two symmetric
    installation lines determines the offsets. Pending roads have no billable runs.
    """
    vertices = [xy(v) for v in centerline]
    if len(vertices) < 2 or not math.isfinite(maximum) or maximum <= 0:
        raise ValueError("路段需有起终点和有效间距上限")
    minimum = min(maximum, MIN_SPACING) if minimum is None else minimum
    if not 0 < minimum <= maximum:
        raise ValueError("间距下限无效")
    reverse = vertices[0] > vertices[-1]
    if reverse:
        vertices.reverse()
    start, end = vertices[0], vertices[-1]
    length = math.dist(start, end)
    if not math.isfinite(length) or length <= 0:
        raise ValueError("起终点不能相同")
    dx, dy = (end[0] - start[0]) / length, (end[1] - start[1]) / length
    last = 0
    for x, y in vertices[1:-1]:
        u, v = x - start[0], y - start[1]
        along = dx * u + dy * v
        if abs(dx * v - dy * u) > 1e-6 or not last < along < length:
            raise ValueError("折弯或折返需分段并标记路口")
        last = along
    both = wide(width)
    cross = width if edge_distance is None else edge_distance
    if not math.isfinite(cross) or cross <= 0:
        raise ValueError("安装边线横距无效")
    if not both and cross >= maximum:
        raise ValueError("交错横距达到间距上限，需复核安装边线")
    step = maximum if both else math.sqrt((maximum - cross) * (maximum + cross))
    count = max(1, math.ceil(length / step - 1e-12))
    pitch = length / count
    distance = pitch if both else math.hypot(cross, pitch)
    issues = []
    if distance < minimum - 1e-8:
        issues.append("固定端点无法满足间距下限，需复核收口或复用路口点")
    if not both and count >= 2 and pitch * 2 < minimum - 1e-8:
        issues.append("交错点同侧过密，请复核实际安装横距及宽度，禁止直接计量")
    runs = []
    if candidates or not issues:
        # A rejected road has no runs to allocate. Preserve the spacing reason
        # without aborting an otherwise independent group of roads.
        if count > 100000:
            raise ValueError("候选过多，请检查单位和边线横距")

        def point(i, side):
            along = length * i / count
            offset = side * cross / 2
            return (start[0] + dx * along - dy * offset, start[1] + dy * along + dx * offset)

        runs = [
            [point(i, side if both else (-1) ** i) for i in range(count + 1)]
            for side in ((1, -1) if both else (1,))
        ]
        if reverse:
            runs = [run[::-1] for run in reversed(runs)]
    return {
        "方式": "双侧" if both else "交错",
        "待核": issues,
        "点列": runs,
        "候选数": (count + 1) * (2 if both else 1),
        "前后距离_米": distance,
        "同侧间距_米": pitch if both else (2 * pitch if count >= 2 else None),
    }


def road_runs(start, end, width, maximum=MAX_SPACING):
    """Compatibility API for raw candidates only. Use plan_road for quantities."""
    result = plan_road([start, end], width, maximum, candidates=True)
    if result["待核"]:
        warnings.warn("；".join(result["待核"]), RuntimeWarning, stacklevel=2)
    return result["点列"]


def mounting_rank(face_up, height_cm, *, equipment=False, inward=False):
    if not all(isinstance(v, bool) for v in (face_up, equipment, inward)):
        raise ValueError("安装朝向必须是布尔值")
    if not math.isfinite(height_cm) or height_cm < 0 or height_cm > (20 if face_up else 5):
        raise ValueError("安装高度超出允许范围")
    if not face_up and equipment and not inward:
        raise ValueError("装置区侧装必须朝内，禁止朝道路")
    return (1 if face_up else 3) + int(height_cm > 0)


def road_measurements(plan):
    """Return verified distances, unverified input count, and discrepancy count."""
    refs = plan["参考图点位"]
    pairs = plan.get("道路测距线")
    if pairs is None:
        pairs = []
        for i, j in plan.get("示意线", []):
            if not (1 <= i <= len(refs) and 1 <= j <= len(refs)):
                raise ValueError("无效示意线端点")
            if refs[i - 1].get("类别") == refs[j - 1].get("类别") == "道路":
                pairs.append((i, j))
    entered = plan.get("道路核查距离_米", [])
    if any(not math.isfinite(v) or v <= 0 for v in entered):
        raise ValueError("无效道路核查距离")
    cad, ppm = plan.get("点位"), plan.get("每米像素")
    units = plan.get("CAD单位毫米")
    if cad and len(cad) != len(refs):
        raise ValueError("CAD与参考点数不同")
    if ppm is not None and (not math.isfinite(ppm) or ppm <= 0):
        raise ValueError("底图比例无效")
    measured, seen = [], set()
    for i, j in pairs:
        if not (1 <= i <= len(refs) and 1 <= j <= len(refs)) or i == j:
            raise ValueError("无效测距线")
        key = tuple(sorted((i, j)))
        if key in seen:
            raise ValueError("测距重复")
        seen.add(key)
        a, b = refs[i - 1], refs[j - 1]
        if any(a.get(k) != b.get(k) for k in ("地图", "楼层", "路段", "装置")):
            raise ValueError("测距不能跨图、跨层或跨路段")
        if cad and units is not None:

            def pos(k):
                p = cad[k - 1]
                if p.get("编号", k) != refs[k - 1].get("编号", k):
                    raise ValueError("CAD编号与参考图不符")
                return xy((p["横坐标"], p["纵坐标"]))

            d = math.dist(pos(i), pos(j)) * units / 1000
        elif ppm:
            d = math.hypot(a["横坐标像素"] - b["横坐标像素"], a["纵坐标像素"] - b["纵坐标像素"]) / ppm
        else:
            continue
        if not math.isfinite(d) or d <= 0:
            raise ValueError("无效测距或重复点位")
        measured.append(d)
    mismatch = sum(abs(x - y) > 0.005001 for x, y in zip(entered, measured))
    return measured, max(0, len(entered) - len(measured)), mismatch
