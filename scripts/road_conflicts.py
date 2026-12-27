"""PB-03 shared road footprint checks. Input is in metres and in source order.

Touching does not prove a traversable junction, nor that both kerbs are
installable. Keep the affected roads for review, never drop their neighbours.
"""

from math import sqrt

from shapely import LineString, STRtree, box, distance

if __package__:
    from .bluetooth import MAX_SPACING, WIDE_ROAD
else:
    from bluetooth import MAX_SPACING, WIDE_ROAD


def measured_road(row, widths, edges):
    """The net width selects the policy. Only the mounting lines change offset."""
    key = row["编号"]
    record = {**row, "净宽": widths.get(key, row["净宽"])}
    if key in edges:
        value = edges[key]
        if type(value) not in (int, float) or not 0 < value <= 35:
            raise ValueError(f"{key} 安装横距应大于 0 且不超过 35 米")
        record["安装横距_米"] = value
    return record


def footprint_width(row):
    return max(row["净宽"], row.get("安装横距_米", 0))


def survey_road(row):
    """Map a screened metric scene row to one independent measured road."""
    road = {"名称": row["编号"], "中心线_米": row["坐标"], "净宽_米": row["净宽"], "独立起点": True}
    if "安装横距_米" in row:
        road["安装横距_米"] = row["安装横距_米"]
    return road


def road_notes(row, measured):
    """Publish identical survey caveats for admitted roads at all entry points."""
    key = row["编号"]
    notes = []
    if row.get("等级") == "待辨认":
        notes.append(f"{key} 来自待辨认边线，请确认可安装面、拐角和实际走向")
    if key in measured:
        notes.append(f"{key} 采用实测净宽 {measured[key]:g} 米，中心线位置仍需核对")
    if "安装横距_米" in row:
        notes.append(f"{key} 采用实测安装横距 {row['安装横距_米']:g} 米，两侧安装线按中心线对称计算")
    return notes


def width_uncertain(width, ppm, low, high):
    return width * ppm / high < WIDE_ROAD <= width * ppm / low

# plan_bluetooth.survey indexes a site by both coordinates rounded to six
# decimal places in metres. A pair in the same cell can be a diagonal apart.
_CELL = 1e-6


def _same_cell_possible(a, b):
    # Round the bounds with the exact address rule used by survey. At a half-
    # cell tie even a full-cell gap can round to the same coordinate. The
    # Euclidean filter below already limits the check to a cell diagonal.
    ax, ay, au, av = (round(n, 6) for n in a.bounds)
    bx, by, bu, bv = (round(n, 6) for n in b.bounds)
    return max(ax, bx) <= min(au, bu) and max(ay, by) <= min(av, bv)


def _precision_neighbour(tree, i, area):
    """Disjoint road rectangles that may address the same rounded site."""
    x, y, u, v = area.bounds
    nearby = tree.query(box(x - 2 * _CELL, y - 2 * _CELL, u + 2 * _CELL, v + 2 * _CELL))
    nearby = nearby[nearby != i]
    if not len(nearby):
        return None
    near = nearby[distance(area, tree.geometries[nearby]) <= sqrt(2) * _CELL]
    return min((j for j in near if _same_cell_possible(area, tree.geometries[j])), default=None)


def _relation(a, b, line_a, line_b):
    if line_a.crosses(line_b):
        return "中心线交叉，需核实路口和拐角"
    if not a.touches(b):
        # Interior overlap includes complete containment and duplicate roads.
        return "道路范围重叠，需核实并分段"
    if a.intersection(b).length > 0:
        return "道路边界接触，需核实共用安装面"
    return "道路边界单点接触，需核实端部安装位置"


def road_conflicts(rows, junctions, obstacles=(), *, zone=None, uncertainty=None, measured=()):
    """Return the first actionable reason per withheld road, in source order.

    rows already have measured widths applied. An identified junction remains
    relevant if only one of its roads was selected. STRtree traversal order is
    unspecified, so the first conflicting partner follows input order too.
    """
    at_junction = {key for node in junctions for key in node["来源"]}
    obstacles = list(obstacles)
    barriers = STRtree([shape for _, shape in obstacles]) if obstacles and rows else None
    keys = [r["编号"] for r in rows]
    problems = {}
    lines, areas = [], []
    for r in rows:
        key, width = r["编号"], r["净宽"]
        line = LineString(r["坐标"])
        lines.append(line)
        if not 2.4 <= width <= 35 or not 0.1 <= line.length <= 10000:
            areas.append(None)
            problems[key] = key + " 请核实比例、路段长度及道路净宽"
            continue
        area = line.buffer(footprint_width(r) / 2, cap_style="flat")
        areas.append(area)
        if r.get("路缘待核"):
            problems[key] = key + " " + r["路缘待核"]
            continue
        if key in at_junction:
            problems[key] = key + " 涉及路口，需分段核实拐角"
            continue
        edge = r.get("安装横距_米", width)
        if edge <= 2 * _CELL:
            problems[key] = key + " 安装横距在点位精度内难以区分，需核实安装面"
            continue
        if width < WIDE_ROAD and edge >= MAX_SPACING:
            problems[key] = key + " 交错横距达到间距上限，需复核安装边线"
            continue
        if uncertainty and key not in measured and width_uncertain(width, *uncertainty):
            problems[key] = key + " 路宽跨越 10 米分界，需补实测净宽"
            continue
        if zone is not None and area.intersects(zone):
            problems[key] = key + " 与重点区接触或重叠，需分段核对"
            continue
        if barriers is not None:
            blocked = sorted(barriers.query(area, predicate="intersects"))
            if blocked:
                names = ",".join(obstacles[i][0] for i in blocked[:8])
                problems[key] = key + " 道路与建筑或墙线相交，暂缓 " + names
    if len(rows) > 1:
        # Test all valid footprints, including those already withheld. Otherwise
        # taking a road out early could silently approve a conflicting neighbour.
        tree = STRtree(areas)
        for i, key in enumerate(keys):
            if key in problems:
                continue
            hits = tree.query(areas[i], predicate="intersects")
            j = min((j for j in hits if j != i), default=None)
            if j is not None:
                reason = _relation(areas[i], areas[j], lines[i], lines[j])
                problems[key] = f"{key} 与 {keys[j]} {reason}"
                continue
            j = _precision_neighbour(tree, i, areas[i])
            if j is not None:
                problems[key] = f"{key} 与 {keys[j]} 道路边界在点位坐标精度内难以区分，需核实安装面"
    return {key: problems[key] for key in keys if key in problems}
