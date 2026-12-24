#!/usr/bin/env python3
"""Plan a beacon grid from a color-coded reference image and a PDF-to-DWG registration."""

from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from scipy import ndimage
from scipy.spatial import cKDTree

import numpy as np
from PIL import Image, ImageFilter

if __package__:
    from .outputs import staging
    from .bluetooth import MAX_SPACING
    from .render_preview import render
else:
    from outputs import staging
    from bluetooth import MAX_SPACING
    from render_preview import render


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
    blue |= (bf > 115) & (gf <= 70) & (rf < 75)
    orange &= ~red
    masks = {"red": red, "orange": orange, "yellow": yellow, "blue": blue}
    mask = np.zeros_like(red)
    for name in selected_colors:
        mask |= masks[name]
    return mask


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


def edge_fitted_positions(low, high, target_distance):
    # Avoid arbitrarily small residual intervals at the first edge.
    span = high - low
    if span <= 0:
        raise SystemExit("区域太窄，无法构成有效网格")
    divisions = max(1, math.ceil(span / target_distance))
    if divisions <= 2 or span % target_distance < target_distance * 0.8:
        return axis_positions(low, high, target_distance)
    return [low] + [high - i * target_distance for i in reversed(range(divisions))]


def plan_component(
    component,
    component_mask,
    target_distance,
    excluded_mask=None,
    allowed_mask=None,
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
        pdf_corners = corners
        sides = [(0, 1), (1, 2), (2, 3), (3, 0)]
        if allowed_mask is not None and (
            count_points_on_mask(allowed_mask, pdf_corners) != 4
            or any(
                not segment_inside(allowed_mask, pdf_corners[a], pdf_corners[b], threshold=1.0)
                for a, b in sides
            )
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
        raise SystemExit("没有可用闭合网格，请复核边界和排除区")
    return points, sorted(edge_set)


def validate_closed_perimeters(points, edges, component_ids):
    """Each region must be connected with no single articulation vertex.

    Edges come from planar, non-crossing rectangular cells. A biconnected
    plane graph has a simple outer boundary, unlike two rings meeting at a pin.
    """
    if not points or len(component_ids) != len(points):
        raise SystemExit("没有有效网格")
    graph = [set() for _ in points]
    for a, b in edges:
        if a == b or component_ids[a] != component_ids[b]:
            raise SystemExit("网格连线跨区域或自连")
        graph[a].add(b)
        graph[b].add(a)
    visited, low, roots = {}, {}, set()
    for start, region in enumerate(component_ids):
        if start in visited:
            continue
        if region in roots:
            raise SystemExit(f"区域 {region + 1} 网格断开")
        roots.add(region)
        visited[start] = low[start] = len(visited)
        stack = [(start, None, iter(graph[start]))]
        children = 0
        while stack:
            u, parent, neighbours = stack[-1]
            if len(graph[u]) < 2:
                raise SystemExit("网格边界未闭合")
            v = next(neighbours, None)
            if v is None:
                stack.pop()
                if parent is not None:
                    if parent != start and low[u] >= visited[parent]:
                        raise SystemExit("网格存在单点连接，外边界不连续")
                    low[parent] = min(low[parent], low[u])
            elif v not in visited:
                children += int(u == start)
                visited[v] = low[v] = len(visited)
                stack.append((v, u, iter(graph[v])))
            elif v != parent:
                low[u] = min(low[u], visited[v])
        if children != 1:
            raise SystemExit("网格存在单点连接，外边界不连续")
    return len(roots)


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
        raise SystemExit("目标掩膜为空，不能计算覆盖率")
    if not points:
        raise SystemExit("部署区域内没有信标")
    distances_mm = cKDTree(points).query(np.column_stack((xs, ys)))[0] * scale
    coverage_limit_mm = spacing_mm / math.sqrt(2.0)
    covered = distances_mm <= coverage_limit_mm + 1e-6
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
    parser.add_argument("--spacing-mm", type=float, help="蓝牙默认 10000，UWB 必填")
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
    parser.add_argument("--numbered")
    parser.add_argument("--factor", type=int, default=1, help="兼容旧参数，区域和边界始终按原始像素验收")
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
    if spacing_mm is None and args.beacon == "BL":
        spacing_mm = MAX_SPACING * 1000
    if spacing_mm is None or not math.isfinite(spacing_mm) or spacing_mm <= 0:
        parser.error("需要有效的 --spacing-mm")
    if not math.isfinite(args.cad_unit_mm) or args.cad_unit_mm <= 0:
        parser.error("需要有效的 --cad-unit-mm")
    selected_colors = {item.strip().lower() for item in args.colors.split(",") if item.strip()}
    allowed_colors = {"red", "orange", "yellow", "blue"}
    if not selected_colors or not selected_colors <= allowed_colors:
        raise SystemExit(f"部署颜色参数无效：{args.colors}")
    selected_color_order = [name for name in ("red", "orange", "yellow", "blue") if name in selected_colors]
    excluded_color_order = [
        name for name in ("red", "orange", "yellow", "blue") if name not in selected_colors
    ]
    image = Image.open(args.image).convert("RGB")
    with open(args.registration, "r", encoding="utf-8") as fh:
        registration = json.load(fh)
    model = registration["model"]
    scale = registration["scale"]
    if (
        not math.isfinite(scale)
        or scale <= 0
        or args.factor < 1
        or not math.isclose(math.hypot(model["cr"], model["ci"]), scale, rel_tol=1e-6)
        or not all(math.isfinite(model[k]) for k in ("tr", "ti"))
    ):
        parser.error("配准参数或采样系数无效")
    scale_mm = scale * args.cad_unit_mm
    max_spacing_pdf = spacing_mm / scale_mm
    if not math.isfinite(max_spacing_pdf) or max_spacing_pdf < 1:
        parser.error("参考图分辨率不足，请提高分辨率或检查单位")
    # Fit intervals to the exact extent of each component.
    target_spacing_pdf = max_spacing_pdf

    base_mask = color_mask(image, selected_colors)
    excluded_mask = (
        color_mask(image, set(excluded_color_order)) if excluded_color_order else np.zeros_like(base_mask)
    )
    original_count = int(base_mask.sum())
    for value in args.exclude_rect:
        try:
            x1, y1, x2, y2 = (int(round(float(item))) for item in value.split(","))
        except (TypeError, ValueError):
            raise SystemExit(f"忽略矩形参数无效：{value}")
        x1, x2 = sorted((x1, x2))
        y1, y2 = sorted((y1, y2))
        x1, x2 = max(0, x1), min(base_mask.shape[1], x2)
        y1, y2 = max(0, y1), min(base_mask.shape[0], y2)
        if x1 >= x2 or y1 >= y2:
            parser.error("排除矩形为空或超出图幅")
        base_mask[y1:y2, x1:x2] = False
        excluded_mask[y1:y2, x1:x2] = True
    after_rect = int(base_mask.sum())
    if args.filled_regions_only:
        base_mask = filled_region_mask(base_mask, max(3, args.filled_open_size | 1))
    if not base_mask.any():
        raise SystemExit("没有有效部署目标，请检查选色、图例和排除范围")
    radius_px = (1200 if args.beacon == "BL" else 3500) / scale_mm
    # The final mask lookup rounds to pixel centres. Allow for rounding in both axes.
    excluded_safety_mask = (
        ndimage.distance_transform_edt(~excluded_mask) <= radius_px + math.sqrt(2)
        if excluded_mask.any()
        else excluded_mask
    )
    labels, region_count = ndimage.label(base_mask)
    pdf_points, edges, component_ids = [], [], []
    max_coverage_gap_mm = 0.0
    for comp_id, box in enumerate(ndimage.find_objects(labels)):
        region = labels[box] == comp_id + 1
        blocked = excluded_safety_mask[box]
        allowed = region & ~blocked
        ys, xs = np.nonzero(allowed)
        if len(xs) < 4:
            raise SystemExit(f"区域 {comp_id + 1} 无足够安全位置，需人工复核")
        # Exact pixel extents avoid joining disconnected rooms across narrow gaps.
        bounds = [(int(xs.min()), int(ys.min())), (int(xs.max()), int(ys.max()))]
        local_points, local_edges = plan_component(bounds, allowed, target_spacing_pdf, blocked, allowed)
        _, gap = validate_full_coverage(region, local_points, scale_mm, spacing_mm)
        max_coverage_gap_mm = max(max_coverage_gap_mm, gap)
        offset = len(pdf_points)
        pdf_points.extend((x + box[1].start, y + box[0].start) for x, y in local_points)
        component_ids.extend([comp_id] * len(local_points))
        edges.extend((offset + i, offset + j) for i, j in local_edges)
    coverage_percent = 100.0
    coverage_added_beacons = 0
    diagonal_link_count, crossing_link_count = validate_orthogonal_network(pdf_points, edges)
    closed_perimeter_count = validate_closed_perimeters(pdf_points, edges, component_ids)
    excluded_point_count = count_points_on_mask(excluded_safety_mask, pdf_points)
    if excluded_point_count:
        raise SystemExit(f"排除颜色校验失败：有 {excluded_point_count} 个信标落在排除色块内")
    excluded_link_count = sum(
        1
        for first, second in edges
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
    if distances and max(distances) > spacing_mm + 1e-6:
        raise SystemExit(f"间距校验失败：{max(distances):.3f} > {spacing_mm:.3f}")
    component_counts = Counter(component_ids)
    region_counts = [component_counts[index] for index in range(region_count)]
    midpoint = max(1, math.ceil(len(region_counts) / 2))
    region_summary_1 = " ".join(
        f"区域{index + 1}={value}" for index, value in enumerate(region_counts[:midpoint])
    )
    region_summary_2 = " ".join(
        f"区域{index + midpoint + 1}={value}" for index, value in enumerate(region_counts[midpoint:])
    )

    color_names_zh = {"red": "红色", "orange": "橙色", "yellow": "黄色", "blue": "蓝色"}
    included_colors_zh = "、".join(color_names_zh[name] for name in selected_color_order)
    excluded_colors_zh = "、".join(color_names_zh[name] for name in excluded_color_order) or "无"
    outputs = [args.preview, args.numbered, args.out_json, args.out_lisp]
    with staging(outputs, [args.image, args.registration]) as (preview, numbered, json_path, lisp_path):
        with lisp_path.open("w", encoding="utf-8") as fh:
            fh.write("(setq *ibl-validated* nil)\n")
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
            fh.write(f"(setq *ibl-region-count* {region_count})\n")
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
            fh.write("))\n(setq *ibl-validated* T)\n")

        payload_zh = {
            "信标类型": args.beacon,
            "配准模型": model,
            "原始目标像素": original_count,
            "显式排除像素": original_count - after_rect,
            "细线过滤像素": after_rect - int(base_mask.sum()),
            "验收目标像素": int(base_mask.sum()),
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
            "连续区域数量": region_count,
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
            "每米像素": 1000 / scale_mm,
            "参考图点位": [
                {"编号": i + 1, "横坐标像素": p[0], "纵坐标像素": p[1]} for i, p in enumerate(pdf_points)
            ],
            "连线": [[i + 1, j + 1] for i, j in edges],
        }
        if args.beacon == "UWB":
            payload_zh["复核说明"] = "仅网格估算，尚未核验 UWB 可视数量、定位几何及同步。"
        with open(json_path, "w", encoding="utf-8") as fh:
            json.dump(payload_zh, fh, ensure_ascii=False, indent=2)

        render(image, [payload_zh], preview, numbered)
    print(
        json.dumps(
            {
                "信标类型": args.beacon,
                "信标总数": len(dwg_points),
                "连线总数": len(edges),
                "间距上限_毫米": spacing_mm,
                "实际最大连线_毫米": max(distances) if distances else 0,
                "连线中位间距_毫米": median_link_mm,
                "接近间距上限连线数量": near_limit_link_count,
                "边缘及避让缩短连线数量": shortened_link_count,
                "单点连接数范围": [min(degree) if degree else 0, max(degree) if degree else 0],
                "连续区域数量": region_count,
                "覆盖完整率_百分比": coverage_percent,
                "斜向连线数量": diagonal_link_count,
                "非节点交叉数量": crossing_link_count,
                "闭合包边区域数量": closed_perimeter_count,
                "排除色块内信标数量": excluded_point_count,
                "穿越排除色块连线数量": excluded_link_count,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as error:
        raise SystemExit(str(error)) from None
