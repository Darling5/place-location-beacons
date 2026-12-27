"""Local UWB geometry. Coordinates are metres in one floor's coordinate frame."""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon

MODES = ("TOF", "TDOA", "VTDOA")
FACES = ("非金属面", "金属支架", "细管道", "金属柱", "金属墙")
EPS = 1e-9


def number(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError(f"需要有限数值，收到 {v!r}")
    return float(v)


def xyz(p, n=3):
    if not isinstance(p, (list, tuple)) or len(p) != n:
        raise ValueError(f"需要 {n} 个坐标分量")
    return tuple(number(v) for v in p)


def dimension(value):
    if type(value) is not int or value not in (0, 1, 2):
        raise ValueError("定位维度只能是整数 0、1、2")
    return value


def check_mode(mode, channel):
    if mode not in MODES:
        raise ValueError("定位模式需指定 TOF、TDOA 或 VTDOA")
    if mode != "VTDOA" and channel is not None:
        raise ValueError("仅 VTDOA 使用分级同步信道字段")
    if mode == "VTDOA" and channel not in ("Ch2", "Ch9"):
        raise ValueError("VTDOA 需要指定 Ch2 或 Ch9")


def polygon(ring, holes=()):
    shape = Polygon([xyz(p, 2) for p in ring], [[xyz(p, 2) for p in hole] for hole in holes])
    if not shape.is_valid or shape.is_empty or shape.area <= 0:
        raise ValueError("无效多边形，请检查自交、孔洞和面积")
    return shape


def barriers(items):
    result = []
    for item in items:
        base = number(item.get("底高_米", 0))
        top = number(item["顶高_米"]) if "顶高_米" in item else math.inf
        if top <= base:
            raise ValueError("遮挡物高度范围无效")
        if "墙线_米" in item:
            shape = LineString([xyz(p, 2) for p in item["墙线_米"]])
            if not shape.is_valid or not shape.length:
                raise ValueError("无效墙线")
        else:
            shape = polygon(item["轮廓_米"])
        shapely.prepare(shape)
        result.append((shape, base, top))
    return result


def visible(p, q, objects, limit):
    if math.dist(p, q) > limit + EPS:
        return False
    # Intersect only the part of the ray within each obstacle's vertical extent.
    if p[2] > q[2]:
        p, q = q, p
    dz = q[2] - p[2]
    for shape, base, top in objects:
        if p[2] > top or q[2] < base:
            continue
        lo = max(0, (base - p[2]) / dz) if dz else 0
        hi = min(1, (top - p[2]) / dz) if dz else 1
        a, b = [tuple(p[k] + s * (q[k] - p[k]) for k in range(2)) for s in (lo, hi)]
        if shape.intersects(Point(a) if a == b else LineString([a, b])):
            return False
    return True


def _clipped_rays(low, high, base, top):
    """Project the portion inside a closed height interval, as in visible()."""
    dz = high[:, 2] - low[:, 2]
    lo = np.divide(base - low[:, 2], dz, out=np.zeros_like(dz), where=dz != 0)
    hi = np.divide(top - low[:, 2], dz, out=np.ones_like(dz), where=dz != 0)
    start = low[:, :2]
    delta = high[:, :2] - start
    # Retain the scalar interpolation even at t=1 (roundoff can affect a touch).
    a = start + np.maximum(0, lo)[:, None] * delta
    b = start + np.minimum(1, hi)[:, None] * delta
    point = (a == b).all(axis=1)
    rays = np.empty(len(low), dtype=object)
    if point.any():
        rays[point] = shapely.points(a[point])
    if not point.all():
        rays[~point] = shapely.linestrings(np.stack((a[~point], b[~point]), axis=1))
    return rays


def _visible_batch(pairs, by_height, limit, *, rays=None):
    # Use math.dist even in batches to preserve the cutoff at exactly limit + EPS.
    clear = np.fromiter((math.dist(p, q) <= limit + EPS for p, q in pairs), bool, len(pairs))
    if not by_height or not clear.any():
        return clear
    if rays is None:
        rays = np.asarray(pairs, dtype=float)
    reverse = rays[:, 0, 2] > rays[:, 1, 2]
    if reverse.any():
        rays = rays.copy()
        rays[reverse] = rays[reverse, ::-1]
    low, high = rays[:, 0], rays[:, 1]
    for (base, top), shapes in by_height.items():
        active = np.flatnonzero(clear & (low[:, 2] <= top) & (high[:, 2] >= base))
        if not active.size:
            continue
        segments = _clipped_rays(low[active], high[active], base, top)
        blocked = np.zeros(active.size, dtype=bool)
        for shape in shapes:
            shapely.intersects(shape, segments, out=blocked, where=~blocked)
            if blocked.all():
                break
        clear[active[blocked]] = False
        if not clear.any():
            break
    return clear


def _verified_batch(pairs, by_height, limit, compact, report, kernel):
    """Only use the compact batch on exact agreement. Otherwise replay the old batch."""
    packet, groups = compact
    rays = np.asarray(pairs, dtype="<f8")
    try:
        reference = _visible_batch(pairs, groups, limit, rays=rays)
    except (shapely.errors.ShapelyError, TypeError, ValueError):
        reference = _visible_batch(pairs, by_height, limit)
    before = report["回退批次"]
    verified = kernel.checked(rays, packet, limit, reference, report)
    if report["回退批次"] != before:
        return _visible_batch(pairs, by_height, limit)
    return verified


def visibility_groups(probes, positions, objects, limit, *, batch_size=4096, report=None):
    """Yield station indices for each probe, bounding temporary storage by ray count."""
    if batch_size < 1:
        raise ValueError("射线批量必须为正")
    if report is not None:
        report.update({"视线数": 0, "一致数": 0, "差异数": 0, "回退批次": 0, "回退原因": []})
    if not positions:
        for _ in probes:
            yield ()
        return
    by_height = {}
    for shape, base, top in objects:
        by_height.setdefault((base, top), []).append(shape)
    compact = None
    if report is not None:
        if __package__:
            from . import uwb_kernel
        else:
            import uwb_kernel
        try:
            compact = uwb_kernel.compact(by_height)
        except (shapely.errors.ShapelyError, TypeError, ValueError):
            compact = None
        packet = compact[0] if compact else uwb_kernel.packet(by_height)
    # Flatten lazily so even a single probe with many candidates can span batches.
    pairs = ((p, q) for p in probes for q in positions)
    group = []
    index = 0
    while batch := list(itertools.islice(pairs, batch_size)):
        # Compact packets have one edge per wall, four header words and two XY pairs.
        # Known native overflows go directly to the old path instead of replaying twice.
        if compact and len(batch) <= 4096 and len(batch) * (len(packet) // 64) <= 1_048_576:
            reference = _verified_batch(batch, by_height, limit, compact, report, uwb_kernel)
        else:
            reference = _visible_batch(batch, by_height, limit)
            if report is not None:
                reference = uwb_kernel.checked(batch, packet, limit, reference, report)
        for clear in reference:
            if clear:
                group.append(index)
            index += 1
            if index == len(positions):
                yield tuple(group)
                group = []
                index = 0


def samples(zone):
    """Explicit 3D probes plus sampled lines and polygons, including all boundaries."""
    step = number(zone.get("采样步长_米", 1))
    if step <= 0:
        raise ValueError("采样步长需大于零")
    points = dict.fromkeys(xyz(p) for p in zone.get("检查点_米", []))

    def add_line(coords, z):
        for a, b in zip(coords, coords[1:]):
            n = max(1, math.ceil(math.dist(a, b) / step))
            if n > 1000000:
                raise ValueError("单段采样过多，请分区处理")
            for i in range(n + 1):
                points[(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n, z)] = None

    if "路径_米" in zone:
        path = [xyz(p, 2) for p in zone["路径_米"]]
        if len(path) < 2:
            raise ValueError("路径需要至少两点")
        add_line(path, number(zone["卡片高度_米"]))
    if "轮廓_米" in zone:
        area = polygon(zone["轮廓_米"], zone.get("孔洞_米", []))
        z = number(zone["卡片高度_米"])
        for line in [area.exterior, *area.interiors]:
            add_line(list(line.coords), z)
        l, b, r, t = area.bounds
        nx, ny = math.ceil((r - l) / step), math.ceil((t - b) / step)
        if nx * ny > 1000000:
            raise ValueError("采样过多，请拆分定位区域")
        shapely.prepare(area)
        xs = l + (np.arange(nx) + 0.5) * (r - l) / nx
        for y in b + (np.arange(ny) + 0.5) * (t - b) / ny:
            for x in xs[shapely.contains_xy(area, xs, y)]:
                points[float(x), float(y), z] = None
        points[(*area.representative_point().coords[0], z)] = None
    if not points:
        raise ValueError("区域没有检查点、有效路径或部署轮廓")
    return list(points)


@dataclass(frozen=True)
class Anchor:
    key: str
    pos: tuple
    rank: int
    required: bool
    source: bool
    review: tuple
    level: int | None
    parent: str | None


def installation(item, mode, required):
    """Report missing data separately from a known noncompliant mounting option."""
    p = xyz(item["坐标_米"])
    z = p[2]
    face = item.get("安装面")
    notes = []
    if z <= 0:
        raise ValueError("安装高度必须为正")
    if face is not None and face not in FACES:
        raise ValueError("未知安装面")
    if face is None:
        notes.append("缺安装面资料")
    if face in ("金属柱", "金属墙"):
        required_arm = 0.7 if face == "金属墙" else 0.3
        if "外伸_米" not in item:
            notes.append("缺支架外伸记录")
        elif number(item["外伸_米"]) < required_arm:
            raise ValueError("金属安装面支架外伸不足")
    if item.get("露天") and ("顶高_米" in item or item.get("金属顶")):
        raise ValueError("露天与顶面资料冲突")
    if "顶高_米" in item:
        metal = item.get("金属顶")
        if type(metal) is not bool:
            notes.append("顶面材质待核")
        gap = number(item["顶高_米"]) - z
        if gap + EPS < (0.5 if metal is not True else 1.0):
            raise ValueError("顶部净距不足")
        if metal is None and gap < 1:
            notes.append("若为金属顶，净距不足1米")
    elif item.get("露天") is not True:
        notes.append("缺顶部净距资料")
    if "设备高度_米" not in item:
        notes.append("缺设备高度资料")
    else:
        height = number(item["设备高度_米"])
        if height < 0:
            raise ValueError("设备高度无效")
        if z <= height:
            if mode == "TOF" and item.get("到顶例外说明"):
                notes.append("设备到顶，需复核降高、加站或调整维度")
            else:
                raise ValueError("未高于设备")
    if not 2 <= z <= 3:
        notes.append("超出默认安装高度2–3米，需现场确认")
    rank = {None: 4, "非金属面": 0, "金属支架": 1, "细管道": 1, "金属柱": 2, "金属墙": 3}[face]
    level = item.get("同步层级")
    parent = item.get("上级点号")
    if level is not None and (type(level) is not int or not 0 <= level <= 7):
        raise ValueError("同步层级需为 0 至 7 的整数")
    if parent is not None and (not isinstance(parent, str) or not parent.strip()):
        raise ValueError("上级点号需为非空字符串")
    if mode != "VTDOA" and (level is not None or parent is not None):
        raise ValueError("仅 VTDOA 支持同步层级和上级点号")
    source = item.get("源同步基站") is True or level == 0
    if source and (parent is not None or level not in (None, 0) or item.get("源同步基站") is False):
        raise ValueError("源站标记、上级点号和同步层级冲突")
    return Anchor(item["点号"], p, rank, required, source, tuple(notes), level, parent)


@lru_cache(maxsize=65536)
def triangle(a, b, c):
    # Horizontal geometry. For a triangle, longest side / corresponding
    # altitude is the aspect ratio of a minimum-area bounding rectangle.
    a, b, c = a[:2], b[:2], c[:2]
    double_area = abs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1]))
    if double_area <= EPS:
        return None
    u, v, w = sorted((math.dist(a, b), math.dist(a, c), math.dist(b, c)))
    angle = math.degrees(math.acos(max(-1, min(1, (u * u + v * v - w * w) / (2 * u * v)))))
    return double_area / 2, angle, w * w / double_area


def witness(ids, stations, mode, dim):
    """Try every visible triple. Never reject a set because its first triple is poor."""
    if len(ids) < dim + 1:
        return None
    if dim < 2:
        return {"基站": [stations[i].key for i in ids[: dim + 1]]}
    best = None
    for triple in itertools.combinations(ids, 3):
        metric = triangle(*(stations[i].pos for i in triple))
        if metric is None:
            continue
        area, angle, aspect = metric
        if angle > 150 + EPS if mode == "TOF" else aspect > 5 + EPS:
            continue
        score = (area, -angle) if mode == "TOF" else (-aspect, area)
        if not best or score > best[0]:
            best = (
                score,
                {
                    "基站": [stations[i].key for i in triple],
                    "面积_平米": area,
                    "最大角_度": angle,
                    "长宽比": aspect,
                },
            )
    return best and best[1]
