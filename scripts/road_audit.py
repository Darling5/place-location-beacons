"""Independent straight-road checks on the final, possibly shared, point IDs.

These are geometric checks only. They cannot confirm mounting or a floor change.
No call to the generator or its status, predicted pitch or candidate count.
"""

import math

if __package__:
    from .bluetooth import MAX_SPACING, MIN_SPACING, WIDE_ROAD
else:
    from bluetooth import MAX_SPACING, MIN_SPACING, WIDE_ROAD

# survey addresses are rounded to six decimal places in metres. Two endpoints
# can each be reused by address. Account for their combined rounding error.
EPS = 3e-6


def audit_runs(road, runs, sites, *, maximum=MAX_SPACING, minimum=None):
    """Check orientation, endpoints, lateral positions and distances from saved coordinates."""
    name = road["名称"]
    start, end = road["中心线_米"][0], road["中心线_米"][-1]
    length = math.dist(start, end)
    if not math.isfinite(length) or length <= 0:
        raise ValueError(f"{name} 中心线无效")
    dx, dy = (end[0] - start[0]) / length, (end[1] - start[1]) / length
    both = road["净宽_米"] >= WIDE_ROAD
    offset = road.get("安装横距_米")
    offset = (road["净宽_米"] if offset is None else offset) / 2
    lower = min(MIN_SPACING, maximum) if minimum is None else minimum
    if len(runs) != (2 if both else 1):
        raise ValueError(f"{name} 点列与道路净宽不符")
    occupied = set()
    first_sides = set()
    for ids in runs:
        if len(ids) < 2:
            raise ValueError(f"{name} 缺少起点或终点")
        previous = None
        last_side = {}
        for i, key in enumerate(ids):
            if key not in sites or key in occupied:
                raise ValueError(f"{name} {key} 点号缺失或重复")
            occupied.add(key)
            pos = sites[key]["坐标_米"]
            x, y = pos[0] - start[0], pos[1] - start[1]
            s, t = dx * x + dy * y, dx * y - dy * x
            if (
                not (math.isfinite(s) and math.isfinite(t))
                or abs(abs(t) - offset) > EPS
            ):
                raise ValueError(f"{name} {key} 不在安装边线上")
            if (i == 0 and abs(s) > EPS) or (
                i == len(ids) - 1 and abs(s - length) > EPS
            ):
                raise ValueError(f"{name} {key} 未覆盖端点")
            side = t > 0
            if previous is None:
                first_sides.add(side)
            else:
                last_key, last_pos, last_s, prev_side = previous
                if s <= last_s or (side == prev_side) != both:
                    raise ValueError(f"{name} {last_key} / {key} 沿路顺序或交错侧错误")
                distance = math.dist(last_pos, pos)
                if not lower - EPS <= distance <= maximum + EPS:
                    raise ValueError(
                        f"{name} {last_key} / {key} 间距 {distance:.4f} 米超限"
                    )
            if side in last_side:
                other, point = last_side[side]
                if math.dist(point, pos) < lower - EPS:
                    raise ValueError(f"{name} {other} / {key} 同侧过密")
            last_side[side] = (key, pos)
            previous = key, pos, s, side
    if both and len(first_sides) != 2:
        raise ValueError(f"{name} 双侧点列落在同一侧")
