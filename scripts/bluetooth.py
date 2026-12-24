"""Bluetooth layout helpers. Geometry in metres, mounting height in centimetres."""
from __future__ import annotations

import math

MIN_SPACING = 8
MAX_SPACING = 10
WIDE_ROAD = 10


def wide(width):
    if not math.isfinite(width) or width <= 0:
        raise ValueError("需要实测的正路宽（米）")
    return width >= WIDE_ROAD


def junction_counts(width):
    """Allowed numbers of distinct corner sites, including reused road points."""
    return (4,) if wide(width) else (1, 2)


def road_runs(start, end, width, maximum=MAX_SPACING):
    """Straight centreline segment. Return ordered runs on actual road edges.

    Measure along each side for wide roads, diagonally between alternate sides
    otherwise. Endpoints are included. Short closure intervals need review.
    Split at bends, junctions and width changes before calling this helper.
    """
    length = math.dist(start, end)
    if not math.isfinite(length) or length <= 0 or not math.isfinite(maximum) or maximum <= 0:
        raise ValueError("路段长度和最大间距必须为有限正数")
    both = wide(width)
    if not both and width >= maximum:
        raise ValueError("交错点的横向距离已达到间距上限，需复核路宽与安装边线")
    step = maximum if both else math.sqrt((maximum - width) * (maximum + width))
    count = math.ceil(length / step)
    dx, dy = (end[0] - start[0]) / length, (end[1] - start[1]) / length

    def point(i, side):
        along = length * i / count
        offset = side * width / 2
        return (start[0] + dx * along - dy * offset, start[1] + dy * along + dx * offset)

    if both:
        return [[point(i, side) for i in range(count + 1)] for side in (1, -1)]
    return [[point(i, (-1) ** i) for i in range(count + 1)]]


def mounting_rank(face_up, height_cm, *, equipment=False, inward=False):
    """Rank feasible options from 1 (preferred) to 4. Reject unsafe options."""
    if not math.isfinite(height_cm) or height_cm < 0 or height_cm > (20 if face_up else 5):
        raise ValueError("安装高度超出允许范围")
    if not face_up and equipment and not inward:
        raise ValueError("装置区侧装必须朝内，禁止朝道路")
    return (1 if face_up else 3) + int(height_cm > 0)
