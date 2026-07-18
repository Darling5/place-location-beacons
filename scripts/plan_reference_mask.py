#!/usr/bin/env python3
"""Plan a beacon grid from a color-coded reference image and a PDF-to-DWG registration."""

from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont


def color_mask(image: Image.Image, selected_colors: set[str]) -> np.ndarray:
    rgb = np.asarray(image.convert("RGB"))
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    red = (r > 190) & (g < 75) & (b < 75)
    orange = (r > 180) & (g >= 65) & (g < 180) & (b < 100)
    yellow = (r > 205) & (g > 180) & (b < 120)
    # Include both saturated blue and the lighter cyan fills used by the
    # reference drawing.  Integer promotion avoids uint8 overflow here.
    rf = r.astype(np.float32)
    gf = g.astype(np.float32)
    bf = b.astype(np.float32)
    blue = (bf > 115) & (gf > 70) & (bf > rf * 1.08) & (gf > rf * 0.85)
    masks = {"red": red, "orange": orange, "yellow": yellow, "blue": blue}
    mask = np.zeros_like(red)
    for name in selected_colors:
        mask |= masks[name]
    # Remove the risk legend; it describes colors but is not a deployment area.
    h, w = mask.shape
    mask[int(h * 0.84) :, int(w * 0.79) :] = False
    return mask


def coarse_mask(mask: np.ndarray, factor: int, expand: int) -> np.ndarray:
    h, w = mask.shape
    ph = (-h) % factor
    pw = (-w) % factor
    padded = np.pad(mask, ((0, ph), (0, pw)), constant_values=False)
    reduced = padded.reshape(padded.shape[0] // factor, factor, padded.shape[1] // factor, factor).max(axis=(1, 3))
    image = Image.fromarray((reduced * 255).astype(np.uint8), mode="L")
    radius = max(1, int(round(expand / factor)))
    size = radius * 2 + 1
    image = image.filter(ImageFilter.MaxFilter(size=size))
    # Close narrow gaps from labels and linework while keeping separate process areas distinct.
    image = image.filter(ImageFilter.MaxFilter(size=5)).filter(ImageFilter.MinFilter(size=5))
    return np.asarray(image) > 0


def components(mask: np.ndarray, min_area: int = 4):
    h, w = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    result = []
    for y, x in np.argwhere(mask):
        if seen[y, x]:
            continue
        queue = deque([(int(x), int(y))])
        seen[y, x] = True
        pts = []
        while queue:
            cx, cy = queue.popleft()
            pts.append((cx, cy))
            for nx in range(max(0, cx - 1), min(w, cx + 2)):
                for ny in range(max(0, cy - 1), min(h, cy + 2)):
                    if not seen[ny, nx] and mask[ny, nx]:
                        seen[ny, nx] = True
                        queue.append((nx, ny))
        if len(pts) >= min_area:
            result.append(pts)
    return result


def semantic_region_envelope(mask: np.ndarray, factor: int, group_expand: int) -> np.ndarray:
    """Convert nearby colour blocks into filled room/area envelopes."""
    grouped = coarse_mask(mask, factor, expand=group_expand)
    result = np.zeros_like(mask, dtype=bool)
    for component in components(grouped, min_area=4):
        xs = [point[0] for point in component]
        ys = [point[1] for point in component]
        left = max(0, min(xs) * factor)
        right = min(mask.shape[1], (max(xs) + 1) * factor)
        top = max(0, min(ys) * factor)
        bottom = min(mask.shape[0], (max(ys) + 1) * factor)
        result[top:bottom, left:right] = True
    return result


def filled_region_mask(mask: np.ndarray, size: int = 5) -> np.ndarray:
    """Remove thin coloured CAD linework while retaining filled risk regions."""
    image = Image.fromarray((mask * 255).astype(np.uint8), mode="L")
    image = image.filter(ImageFilter.MinFilter(size)).filter(ImageFilter.MaxFilter(size))
    return np.asarray(image) > 0


def segment_inside(mask: np.ndarray, a, b, threshold: float = 0.95) -> bool:
    distance = math.dist(a, b)
    steps = max(3, int(math.ceil(distance * 1.5)))
    inside = 0
    h, w = mask.shape
    for i in range(steps + 1):
        t = i / steps
        x = int(round(a[0] * (1 - t) + b[0] * t))
        y = int(round(a[1] * (1 - t) + b[1] * t))
        if 0 <= x < w and 0 <= y < h and mask[y, x]:
            inside += 1
    return inside / (steps + 1) >= threshold


def segment_hits_mask(mask: np.ndarray, a, b) -> bool:
    distance = math.dist(a, b)
    steps = max(3, int(math.ceil(distance * 2.0)))
    height, width = mask.shape
    for index in range(steps + 1):
        ratio = index / steps
        x = int(round(a[0] * (1 - ratio) + b[0] * ratio))
        y = int(round(a[1] * (1 - ratio) + b[1] * ratio))
        if 0 <= x < width and 0 <= y < height and mask[y, x]:
            return True
    return False


def axis_positions(low: float, high: float, target_distance: float):
    """Return boundary-inclusive coordinates whose gaps never exceed the target."""
    span = max(0.0, high - low)
    divisions = max(1, int(math.ceil(span / target_distance)))
    return [low + span * index / divisions for index in range(divisions + 1)]


def edge_fitted_positions(low: float, high: float, target_distance: float):
    """Keep interior gaps at the target and absorb only the remainder at one edge."""
    span = max(0.0, high - low)
    if span <= target_distance:
        return [low, high]
    full_gaps = int(math.floor(span / target_distance))
    remainder = span - full_gaps * target_distance
    values = [low]
    cursor = low
    if remainder > 1e-8:
        cursor += remainder
        values.append(cursor)
    for _ in range(full_gaps):
        cursor += target_distance
        values.append(min(cursor, high))
    values[-1] = high
    return values


def fallback_rectangle(component, max_distance):
    """Use an orthogonal four-node ring for a tiny region; never create a mini triangle."""
    xs = [p[0] for p in component]
    ys = [p[1] for p in component]
    cx, cy = sum(xs) / len(xs), sum(ys) / len(ys)
    width = min(max_distance, max(max(xs) - min(xs), max_distance * 0.50))
    height = min(max_distance, max(max(ys) - min(ys), max_distance * 0.50))
    left, right = cx - width / 2, cx + width / 2
    top, bottom = cy - height / 2, cy + height / 2
    return [(left, top), (right, top), (right, bottom), (left, bottom)], [
        (0, 1), (1, 2), (2, 3), (3, 0)
    ]


def plan_component(
    component,
    component_mask,
    max_distance,
    target_distance,
    excluded_mask=None,
    allowed_mask=None,
    factor=1,
):
    xs = [p[0] for p in component]
    ys = [p[1] for p in component]
    minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
    x_positions = edge_fitted_positions(minx, maxx, target_distance)
    y_positions = edge_fitted_positions(miny, maxy, target_distance)
    point_lookup = {}
    points = []
    edge_set = set()

    def add_point(point):
        key = (round(point[0], 8), round(point[1], 8))
        if key not in point_lookup:
            point_lookup[key] = len(points)
            points.append(point)
        return point_lookup[key]

    def intersects_component(x1, y1, x2, y2):
        ix1, ix2 = max(0, int(math.floor(x1))), min(component_mask.shape[1], int(math.ceil(x2)) + 1)
        iy1, iy2 = max(0, int(math.floor(y1))), min(component_mask.shape[0], int(math.ceil(y2)) + 1)
        return ix1 < ix2 and iy1 < iy2 and component_mask[iy1:iy2, ix1:ix2].any()

    def conflicts_with_exclusion(x1, y1, x2, y2):
        corners = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
        pdf_corners = [(x * factor + factor / 2, y * factor + factor / 2) for x, y in corners]
        sides = [(0, 1), (1, 2), (2, 3), (3, 0)]
        if allowed_mask is not None and (
            count_points_on_mask(allowed_mask, pdf_corners) != 4
            or any(not segment_inside(allowed_mask, pdf_corners[a], pdf_corners[b], threshold=0.90) for a, b in sides)
        ):
            return True
        if excluded_mask is not None and (
            count_points_on_mask(excluded_mask, pdf_corners)
            or any(segment_hits_mask(excluded_mask, pdf_corners[a], pdf_corners[b]) for a, b in sides)
        ):
            return True
        return False

    # Refine a blocked cell at most once.  Ordinary cells remain at the
    # nominal spacing; only the local avoidance boundary may become shorter.
    accepted_cells = []

    def collect_cell(x1, y1, x2, y2, depth=0):
        if not intersects_component(x1, y1, x2, y2):
            return
        if conflicts_with_exclusion(x1, y1, x2, y2):
            if depth >= 1:
                return
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            collect_cell(x1, y1, mx, my, depth + 1)
            collect_cell(mx, y1, x2, my, depth + 1)
            collect_cell(mx, my, x2, y2, depth + 1)
            collect_cell(x1, my, mx, y2, depth + 1)
            return
        accepted_cells.append((x1, y1, x2, y2))

    for y1, y2 in zip(y_positions, y_positions[1:]):
        for x1, x2 in zip(x_positions, x_positions[1:]):
            collect_cell(x1, y1, x2, y2)

    # Add all cell corners first, then split coarse sides at every refinement
    # junction. This avoids overlapping long edges and preserves degree 2-4.
    for x1, y1, x2, y2 in accepted_cells:
        for point in ((x1, y1), (x2, y1), (x2, y2), (x1, y2)):
            add_point(point)

    rounded_points = [(round(x, 8), round(y, 8)) for x, y in points]
    for x1, y1, x2, y2 in accepted_cells:
        for horizontal, fixed, low, high in (
            (True, round(y1, 8), round(x1, 8), round(x2, 8)),
            (True, round(y2, 8), round(x1, 8), round(x2, 8)),
            (False, round(x1, 8), round(y1, 8), round(y2, 8)),
            (False, round(x2, 8), round(y1, 8), round(y2, 8)),
        ):
            candidates = []
            for index, (x, y) in enumerate(rounded_points):
                moving, constant = (x, y) if horizontal else (y, x)
                if constant == fixed and low - 1e-8 <= moving <= high + 1e-8:
                    candidates.append((moving, index))
            candidates.sort()
            for (_, first), (_, second) in zip(candidates, candidates[1:]):
                edge_set.add((min(first, second), max(first, second)))

    if not points:
        candidate_points, candidate_edges = fallback_rectangle(component, max_distance)
        pdf_candidate = [(x * factor + factor / 2, y * factor + factor / 2) for x, y in candidate_points]
        if excluded_mask is not None and count_points_on_mask(excluded_mask, pdf_candidate):
            raise SystemExit("闭合单元格规划失败：小型区域与排除色块冲突")
        return candidate_points, candidate_edges
    return points, sorted(edge_set)


def validate_closed_perimeters(points, edges, component_ids):
    """Validate cell-union boundaries: every node belongs to at least one closed cell."""
    component_count = max(component_ids, default=-1) + 1
    degree = [0] * len(points)
    for first, second in edges:
        degree[first] += 1
        degree[second] += 1
    for component_id in range(component_count):
        indices = [index for index, value in enumerate(component_ids) if value == component_id]
        if any(degree[index] < 2 for index in indices):
            raise SystemExit(f"闭合包边校验失败：区域 {component_id + 1} 存在未闭合边界点")
    return component_count


def count_points_on_mask(mask: np.ndarray, points):
    height, width = mask.shape
    count = 0
    for x, y in points:
        ix, iy = int(round(x)), int(round(y))
        if 0 <= ix < width and 0 <= iy < height and mask[iy, ix]:
            count += 1
    return count


def validate_orthogonal_network(points, edges, tolerance: float = 1e-7):
    diagonal = sum(
        1
        for first, second in edges
        if abs(points[first][0] - points[second][0]) > tolerance
        and abs(points[first][1] - points[second][1]) > tolerance
    )
    crossings = 0
    for edge_index, (a, b) in enumerate(edges):
        ax, ay = points[a]
        bx, by = points[b]
        for c, d in edges[edge_index + 1 :]:
            if len({a, b, c, d}) < 4:
                continue
            cx, cy = points[c]
            dx, dy = points[d]
            first_horizontal = abs(ay - by) <= tolerance
            second_horizontal = abs(cy - dy) <= tolerance
            if first_horizontal == second_horizontal:
                continue
            if first_horizontal:
                hmin, hmax, hy = min(ax, bx), max(ax, bx), ay
                vx, vy1, vy2 = cx, min(cy, dy), max(cy, dy)
            else:
                hmin, hmax, hy = min(cx, dx), max(cx, dx), cy
                vx, vy1, vy2 = ax, min(ay, by), max(ay, by)
            if hmin + tolerance < vx < hmax - tolerance and vy1 + tolerance < hy < vy2 - tolerance:
                crossings += 1
    if diagonal or crossings:
        raise SystemExit(f"正交网格校验失败：斜向连线 {diagonal} 条，非节点交叉 {crossings} 处")
    return diagonal, crossings


def apply_registration(model, point):
    x, y = point
    return (
        model["cr"] * x + model["ci"] * y + model["tr"],
        model["ci"] * x - model["cr"] * y + model["ti"],
    )


def validate_full_coverage(mask: np.ndarray, points, scale: float, spacing_mm: float):
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return 100.0, 0.0
    if not points:
        raise SystemExit("覆盖完整性校验失败：部署区域内没有信标")
    min_distance_sq = np.full(len(xs), np.inf, dtype=np.float64)
    for px, py in points:
        distance_sq = (xs - px) ** 2 + (ys - py) ** 2
        min_distance_sq = np.minimum(min_distance_sq, distance_sq)
    distances_mm = np.sqrt(min_distance_sq) * scale
    coverage_limit_mm = spacing_mm / math.sqrt(2.0)
    covered = distances_mm <= coverage_limit_mm * 1.005
    coverage_percent = float(covered.mean() * 100.0)
    max_gap_mm = float(distances_mm.max())
    if not covered.all():
        worst_index = int(np.argmax(distances_mm))
        raise SystemExit(
            f"覆盖完整性校验失败：覆盖率 {coverage_percent:.3f}%，"
            f"最大覆盖间隙 {max_gap_mm:.1f}mm，限值 {coverage_limit_mm:.1f}mm。"
            f"最远点位于参考图坐标 ({int(xs[worst_index])},{int(ys[worst_index])})。"
            "请增加信标，不得缩小部署区域。"
        )
    return coverage_percent, max_gap_mm


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", required=True)
    parser.add_argument("--registration", required=True)
    parser.add_argument("--beacon", choices=("UWB", "BL"), required=True)
    parser.add_argument("--spacing-mm", type=float, required=True)
    parser.add_argument(
        "--cad-unit-mm",
        type=float,
        required=True,
        help="Millimetres represented by one CAD drawing unit (use 1000 for metre-based drawings)",
    )
    parser.add_argument(
        "--colors",
        default="red,orange,yellow,blue",
        help="Comma-separated deployment colors: red,orange,yellow,blue",
    )
    parser.add_argument("--out-lisp", required=True)
    parser.add_argument("--out-json", required=True)
    parser.add_argument("--preview", required=True)
    parser.add_argument("--factor", type=int, default=4)
    parser.add_argument(
        "--exclude-rect",
        action="append",
        default=[],
        help="Reference-image rectangle to ignore, formatted x1,y1,x2,y2; may be repeated",
    )
    parser.add_argument(
        "--filled-regions-only",
        action="store_true",
        help="Ignore thin coloured CAD linework and plan only from solid filled risk regions",
    )
    parser.add_argument(
        "--filled-open-size",
        type=int,
        default=5,
        help="Odd morphology size used by --filled-regions-only",
    )
    parser.add_argument(
        "--allow-mixed-project",
        action="store_true",
        help="Allow this type to coexist with a disjoint opposite-type plan in the same CAD file",
    )
    args = parser.parse_args()

    spacing_mm = args.spacing_mm
    selected_colors = {item.strip().lower() for item in args.colors.split(",") if item.strip()}
    allowed_colors = {"red", "orange", "yellow", "blue"}
    if not selected_colors or not selected_colors <= allowed_colors:
        raise SystemExit(f"部署颜色参数无效：{args.colors}")
    selected_color_order = [name for name in ("red", "orange", "yellow", "blue") if name in selected_colors]
    excluded_color_order = [name for name in ("red", "orange", "yellow", "blue") if name not in selected_colors]
    image = Image.open(args.image).convert("RGB")
    with open(args.registration, "r", encoding="utf-8") as fh:
        registration = json.load(fh)
    model = registration["model"]
    scale = registration["scale"]
    scale_mm = scale * args.cad_unit_mm
    max_spacing_pdf = spacing_mm / scale_mm
    # Keep ordinary interior intervals at the project maximum. Only edge
    # closure and exclusion avoidance may introduce shorter intervals.
    target_spacing_pdf = max_spacing_pdf

    base_mask = color_mask(image, selected_colors)
    excluded_mask = color_mask(image, set(excluded_color_order)) if excluded_color_order else np.zeros_like(base_mask)
    for value in args.exclude_rect:
        try:
            x1, y1, x2, y2 = (int(round(float(item))) for item in value.split(","))
        except (TypeError, ValueError):
            raise SystemExit(f"忽略矩形参数无效：{value}")
        x1, x2 = sorted((max(0, x1), min(base_mask.shape[1], x2)))
        y1, y2 = sorted((max(0, y1), min(base_mask.shape[0], y2)))
        base_mask[y1:y2, x1:x2] = False
        excluded_mask[y1:y2, x1:x2] = False
    if args.filled_regions_only:
        opening_size = max(3, args.filled_open_size | 1)
        base_mask = filled_region_mask(base_mask, opening_size)
        excluded_mask = filled_region_mask(excluded_mask, opening_size)
    exact_excluded_safety = excluded_mask.copy()
    excluded_safety_mask = exact_excluded_safety
    expanded = coarse_mask(base_mask, args.factor, expand=0)
    excluded_coarse = coarse_mask(excluded_safety_mask, args.factor, expand=0)
    expanded &= ~excluded_coarse
    comps = components(expanded, min_area=4)
    component_index = np.full(expanded.shape, -1, dtype=np.int32)
    for index, comp in enumerate(comps):
        for x, y in comp:
            component_index[y, x] = index

    pdf_points = []
    edges = []
    component_ids = []
    for comp_id, comp in enumerate(comps):
        mask = component_index == comp_id
        local_points, local_edges = plan_component(
            comp,
            mask,
            max_spacing_pdf / args.factor,
            target_spacing_pdf / args.factor,
            excluded_safety_mask,
            None,
            args.factor,
        )
        offset = len(pdf_points)
        pdf_points.extend([(x * args.factor + args.factor / 2, y * args.factor + args.factor / 2) for x, y in local_points])
        component_ids.extend([comp_id] * len(local_points))
        edges.extend([(offset + i, offset + j) for i, j in local_edges])

    coverage_added_beacons = 0
    diagonal_link_count, crossing_link_count = validate_orthogonal_network(pdf_points, edges)
    closed_perimeter_count = validate_closed_perimeters(pdf_points, edges, component_ids)
    excluded_point_count = count_points_on_mask(excluded_safety_mask, pdf_points)
    if excluded_point_count:
        raise SystemExit(f"排除颜色校验失败：有 {excluded_point_count} 个信标落在排除色块内")
    excluded_link_count = sum(
        1 for first, second in edges
        if segment_hits_mask(excluded_safety_mask, pdf_points[first], pdf_points[second])
    )
    if excluded_link_count:
        raise SystemExit(f"排除颜色校验失败：有 {excluded_link_count} 条连线穿越排除色块")

    dwg_points = [apply_registration(model, p) for p in pdf_points]
    distances = [math.dist(dwg_points[i], dwg_points[j]) * args.cad_unit_mm for i, j in edges]
    median_link_mm = float(np.median(distances)) if distances else 0.0
    near_limit_link_count = sum(1 for distance in distances if distance >= spacing_mm * 0.985)
    shortened_link_count = len(distances) - near_limit_link_count
    degree = [0] * len(dwg_points)
    for i, j in edges:
        degree[i] += 1
        degree[j] += 1

    if dwg_points and (min(degree) < 2 or max(degree) > 4):
        raise SystemExit(f"连接数校验失败：单点连接范围为 {min(degree)}..{max(degree)}")
    if distances and max(distances) > spacing_mm * 1.005:
        raise SystemExit(f"间距校验失败：{max(distances):.3f} > {spacing_mm:.3f}")
    coverage_percent, max_coverage_gap_mm = validate_full_coverage(
        base_mask, pdf_points, scale_mm, spacing_mm
    )

    component_counts = Counter(component_ids)
    region_counts = [component_counts[index] for index in range(len(comps))]
    midpoint = max(1, math.ceil(len(region_counts) / 2))
    region_summary_1 = " ".join(f"区域{index + 1}={value}" for index, value in enumerate(region_counts[:midpoint]))
    region_summary_2 = " ".join(
        f"区域{index + midpoint + 1}={value}" for index, value in enumerate(region_counts[midpoint:])
    )

    lisp_path = Path(args.out_lisp)
    lisp_path.parent.mkdir(parents=True, exist_ok=True)
    color_names_zh = {"red": "红色", "orange": "橙色", "yellow": "黄色", "blue": "蓝色"}
    included_colors_zh = "、".join(color_names_zh[name] for name in selected_color_order)
    excluded_colors_zh = "、".join(color_names_zh[name] for name in excluded_color_order) or "无"
    with lisp_path.open("w", encoding="utf-8") as fh:
        fh.write(f'(setq *ibl-beacon-type* "{args.beacon}")\n')
        fh.write(f"(setq *ibl-spacing* {spacing_mm:.6f})\n")
        fh.write(f"(setq *ibl-cad-unit-mm* {args.cad_unit_mm:.12f})\n")
        fh.write(f"(setq *ibl-allow-mixed* {'T' if args.allow_mixed_project else 'nil'})\n")
        fh.write(f'(setq *ibl-colors* "{included_colors_zh}")\n')
        fh.write(f'(setq *ibl-excluded-colors* "{excluded_colors_zh}")\n')
        fh.write(f"(setq *ibl-link-count* {len(edges)})\n")
        fh.write(f"(setq *ibl-max-link* {max(distances) if distances else 0:.6f})\n")
        fh.write(f"(setq *ibl-median-link* {median_link_mm:.6f})\n")
        fh.write(f"(setq *ibl-near-limit-link-count* {near_limit_link_count})\n")
        fh.write(f"(setq *ibl-shortened-link-count* {shortened_link_count})\n")
        fh.write(f"(setq *ibl-degree-min* {min(degree) if degree else 0})\n")
        fh.write(f"(setq *ibl-degree-max* {max(degree) if degree else 0})\n")
        fh.write(f"(setq *ibl-region-count* {len(comps)})\n")
        fh.write(f"(setq *ibl-coverage-percent* {coverage_percent:.6f})\n")
        fh.write(f"(setq *ibl-max-coverage-gap* {max_coverage_gap_mm:.6f})\n")
        fh.write(f"(setq *ibl-coverage-added* {coverage_added_beacons})\n")
        fh.write(f"(setq *ibl-diagonal-link-count* {diagonal_link_count})\n")
        fh.write(f"(setq *ibl-crossing-link-count* {crossing_link_count})\n")
        fh.write(f"(setq *ibl-closed-perimeter-count* {closed_perimeter_count})\n")
        fh.write(f"(setq *ibl-excluded-point-count* {excluded_point_count})\n")
        fh.write(f"(setq *ibl-excluded-link-count* {excluded_link_count})\n")
        fh.write(f'(setq *ibl-region-summary-1* "{region_summary_1}")\n')
        fh.write(f'(setq *ibl-region-summary-2* "{region_summary_2}")\n')
        fh.write("(setq *ibl-points* '(\n")
        for x, y in dwg_points:
            fh.write(f"  ({x:.6f} {y:.6f})\n")
        fh.write("))\n(setq *ibl-edges* '(\n")
        for i, j in edges:
            fh.write(f"  ({i} {j})\n")
        fh.write("))\n")

    payload = {
        "beacon_type": args.beacon,
        "allow_mixed_project": args.allow_mixed_project,
        "deployment_colors": selected_color_order,
        "count": len(dwg_points),
        "link_count": len(edges),
        "spacing_limit_mm": spacing_mm,
        "max_link_mm": max(distances) if distances else 0,
        "median_link_mm": median_link_mm,
        "near_limit_link_count": near_limit_link_count,
        "shortened_link_count": shortened_link_count,
        "degree_min": min(degree) if degree else 0,
        "degree_max": max(degree) if degree else 0,
        "deployment_components": len(comps),
        "component_counts": region_counts,
        "coverage_percent": coverage_percent,
        "max_coverage_gap_mm": max_coverage_gap_mm,
        "coverage_limit_mm": spacing_mm / math.sqrt(2.0),
        "coverage_added_beacons": coverage_added_beacons,
        "diagonal_link_count": diagonal_link_count,
        "crossing_link_count": crossing_link_count,
        "closed_perimeter_count": closed_perimeter_count,
        "excluded_point_count": excluded_point_count,
        "excluded_link_count": excluded_link_count,
        "points": [{"id": i + 1, "x": p[0], "y": p[1], "component": component_ids[i]} for i, p in enumerate(dwg_points)],
        "reference_points": [{"id": i + 1, "x": p[0], "y": p[1]} for i, p in enumerate(pdf_points)],
        "edges": [[i + 1, j + 1] for i, j in edges],
    }
    payload_zh = {
        "信标类型": args.beacon,
        "允许项目混合部署": args.allow_mixed_project,
        "CAD单位毫米": args.cad_unit_mm,
        "部署颜色": [color_names_zh[name] for name in selected_color_order],
        "排除颜色": [color_names_zh[name] for name in excluded_color_order],
        "信标总数": len(dwg_points),
        "连线总数": len(edges),
        "间距上限_毫米": spacing_mm,
        "实际最大连线_毫米": max(distances) if distances else 0,
        "连线中位间距_毫米": median_link_mm,
        "接近间距上限连线数量": near_limit_link_count,
        "边缘及避让缩短连线数量": shortened_link_count,
        "单点最少连接数": min(degree) if degree else 0,
        "单点最多连接数": max(degree) if degree else 0,
        "连续区域数量": len(comps),
        "各区域信标数量": region_counts,
        "覆盖完整率_百分比": coverage_percent,
        "最大覆盖间隙_毫米": max_coverage_gap_mm,
        "覆盖间隙限值_毫米": spacing_mm / math.sqrt(2.0),
        "规则加密补点数": coverage_added_beacons,
        "斜向连线数量": diagonal_link_count,
        "非节点交叉数量": crossing_link_count,
        "闭合包边区域数量": closed_perimeter_count,
        "排除色块内信标数量": excluded_point_count,
        "穿越排除色块连线数量": excluded_link_count,
        "点位": [
            {"编号": i + 1, "横坐标": p[0], "纵坐标": p[1], "所属区域": component_ids[i] + 1}
            for i, p in enumerate(dwg_points)
        ],
        "参考图点位": [
            {"编号": i + 1, "横坐标像素": p[0], "纵坐标像素": p[1]}
            for i, p in enumerate(pdf_points)
        ],
        "连线": [[i + 1, j + 1] for i, j in edges],
    }
    with open(args.out_json, "w", encoding="utf-8") as fh:
        json.dump(payload_zh, fh, ensure_ascii=False, indent=2)

    preview_map = image.copy().convert("RGBA")
    draw = ImageDraw.Draw(preview_map, "RGBA")
    for i, j in edges:
        draw.line([pdf_points[i], pdf_points[j]], fill=(0, 150, 0, 210), width=2)
    radius = 7 if args.beacon == "UWB" else 5
    for index, (x, y) in enumerate(pdf_points, 1):
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=(255, 255, 255, 235), outline=(0, 80, 210, 255), width=2)
        label = args.beacon if args.beacon == "UWB" else "BL"
        draw.text((x, y), label, fill=(0, 40, 150, 255), anchor="mm", font=ImageFont.load_default())
    compact_panel = preview_map.width < 1600
    title_size = 24 if compact_panel else 30
    body_size = 16 if compact_panel else 24
    row_height = 28 if compact_panel else 39
    region_lines = [
        " ".join(f"区域{index + 1}={value}" for index, value in enumerate(region_counts[start:start + 6], start))
        for start in range(0, len(region_counts), 6)
    ] or ["无"]
    panel_height = 106 + 4 * row_height + len(region_lines) * row_height + row_height + 18
    preview = Image.new("RGBA", (preview_map.width, preview_map.height + panel_height), "white")
    preview.paste(preview_map, (0, 0))
    panel = ImageDraw.Draw(preview, "RGBA")
    font_path = Path("C:/Windows/Fonts/msyh.ttc")
    try:
        title_font = ImageFont.truetype(str(font_path), title_size)
        body_font = ImageFont.truetype(str(font_path), body_size)
    except OSError:
        title_font = ImageFont.load_default()
        body_font = ImageFont.load_default()
    panel_top = preview_map.height
    panel.rectangle((0, panel_top, preview.width - 1, preview.height - 1), fill=(248, 250, 252, 255), outline=(30, 60, 100, 255), width=3)
    panel.text((28, panel_top + 18), "定位信标部署信息总结", fill=(15, 45, 85, 255), font=title_font)
    left_lines = [
        f"信标类型：{args.beacon}",
        "部署颜色：" + "、".join({"red": "红色", "orange": "橙色", "yellow": "黄色", "blue": "蓝色"}[name] for name in selected_color_order),
        "排除颜色：" + ("、".join({"red": "红色", "orange": "橙色", "yellow": "黄色", "blue": "蓝色"}[name] for name in excluded_color_order) or "无"),
        f"连续区域：{len(comps)}个    闭合包边：{closed_perimeter_count}个",
    ]
    right_lines = [
        f"信标总数：{len(dwg_points)}个",
        f"网格连线：{len(edges)}条",
        f"间距上限：{spacing_mm / 1000.0:.1f}米    最大/中位间距：{(max(distances) if distances else 0) / 1000.0:.1f}/{median_link_mm / 1000.0:.1f}米",
        f"单点连接数：{min(degree) if degree else 0}-{max(degree) if degree else 0}",
    ]
    details_top = panel_top + 62
    for row, value in enumerate(left_lines):
        panel.text((28, details_top + row * row_height), value, fill=(20, 30, 45, 255), font=body_font)
    for row, value in enumerate(right_lines):
        panel.text((preview.width // 2, details_top + row * row_height), value, fill=(20, 30, 45, 255), font=body_font)
    region_top = details_top + 4 * row_height + 8
    panel.text((28, region_top), "各区域点位数量", fill=(20, 30, 45, 255), font=body_font)
    for row, value in enumerate(region_lines, 1):
        panel.text((28, region_top + row * row_height), value, fill=(20, 30, 45, 255), font=body_font)
    audit_top = region_top + (len(region_lines) + 1) * row_height + 4
    panel.text((28, audit_top), f"覆盖完整率：{coverage_percent:.1f}%  蓝色区信标/穿越连线：{excluded_point_count}/{excluded_link_count}  斜向连线：{diagonal_link_count}条", fill=(180, 20, 20, 255), font=body_font)
    preview.convert("RGB").save(args.preview)
    print(json.dumps({
        "信标类型": args.beacon,
        "信标总数": len(dwg_points),
        "连线总数": len(edges),
        "间距上限_毫米": spacing_mm,
        "实际最大连线_毫米": max(distances) if distances else 0,
        "连线中位间距_毫米": median_link_mm,
        "接近间距上限连线数量": near_limit_link_count,
        "边缘及避让缩短连线数量": shortened_link_count,
        "单点连接数范围": [min(degree) if degree else 0, max(degree) if degree else 0],
        "连续区域数量": len(comps),
        "覆盖完整率_百分比": coverage_percent,
        "斜向连线数量": diagonal_link_count,
        "非节点交叉数量": crossing_link_count,
        "闭合包边区域数量": closed_perimeter_count,
        "排除色块内信标数量": excluded_point_count,
        "穿越排除色块连线数量": excluded_link_count,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
