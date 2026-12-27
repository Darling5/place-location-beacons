"""S03. Draft an isolated right-angle junction from measured road centre lines.

Rust owns the junction frame, corner geometry and transforms. Each arm uses
the established straight-road planner. Audit the *shared* saved coordinates
independently before publishing a run. No result certifies an installation.
"""

import math

if __package__:
    from .bluetooth import MAX_SPACING, MIN_SPACING, junction_counts, plan_road, wide
    from .road_audit import EPS, audit_runs
    from .scope_kernel import classify, junction_place, junction_split
else:
    from bluetooth import MAX_SPACING, MIN_SPACING, junction_counts, plan_road, wide
    from road_audit import EPS, audit_runs
    from scope_kernel import classify, junction_place, junction_split


def _address(point):
    return tuple(round(v, 6) for v in point)


def _allowed(points, blocked, regions):
    status = classify(points, regions) if regions else ["keep"] * len(points)
    return [
        s == "keep" and _address(p) not in blocked
        for s, p in zip(status, points, strict=True)
    ]


def _draft(rows, frames, anchors, chosen, eligible, blocked, regions, wide_node):
    active = [i for i in chosen if eligible[i]]
    if not active:
        return None
    notes = []
    if len(active) != len(chosen):
        notes.append("拐角缺失、禁装或超出选区，需复核路口。")
    points = [list(anchors[i]) for i in active]
    if not wide_node and len(chosen) == 1:
        notes.append("窄路两角间距不足 8 米，仅保留一处共享拐角。")
    if not wide_node and len(points) == 2 and math.dist(*points) > MAX_SPACING + EPS:
        notes.append("窄路对角距离超过 10 米，须复核路口覆盖。")
    if any(
        math.dist(p, q) < MIN_SPACING - EPS
        for i, p in enumerate(points)
        for q in points[:i]
    ):
        notes.append("路口必需拐角间距不足 8 米，拐角过密，须现场复核。")
    corners = list(range(len(points)))
    codes = dict(zip(active, corners, strict=True))
    runs, arms = [], []
    for frame in frames:
        i, length = int(frame[0]), frame[1]
        current = rows[i % 2]
        name = f"{current['编号']}·臂{i + 1}"
        width = current["净宽"]
        both = wide(width)
        left, right = i, (i + 3) % 4
        keys = [left, right] if both else [left if left in codes else right]
        if any(k not in codes for k in keys):
            notes.append(f"{name} 缺可用角点，保留其余直臂。")
            continue
        local = plan_road([(0.0, 0.0), (length, 0.0)], width)
        if local["待核"]:
            notes.append(name + " " + "、".join(local["待核"]))
            continue
        road = {"名称": name, "中心线_米": [frame[2:4], frame[6:8]], "净宽_米": width}
        ids, additions = [], []
        for key, line in zip(keys, local["点列"], strict=True):
            placed = junction_place(frame, line, mirror=not both and key == right)
            first = len(points) + len(additions)
            ids.append([codes[key], *range(first, first + len(placed) - 1)])
            additions.extend(map(list, placed[1:]))
        if not all(_allowed(additions, blocked, regions)):
            notes.append(f"{name} 存在禁装或选区切断，需重新分段。")
            continue
        sites = {k: {"坐标_米": p} for k, p in enumerate(points + additions)}
        try:
            audit_runs(road, ids, sites)
        except ValueError as exc:
            notes.append(str(exc))
            continue
        # On perpendicular rays, every non-corner point after the first
        # candidate is already >=8 m beyond the mouth (same-side audit).
        # Check the remaining cross-arm pairs on the saved coordinates.
        neighbours = [*corners, *(run[1] for run in runs)]
        if any(
            math.dist(sites[run[1]]["坐标_米"], points[other]) < MIN_SPACING - EPS
            for run in ids
            for other in neighbours
        ):
            notes.append(f"{name} 与拐角或邻臂点位过密，间距不足 8 米，暂缓该臂。")
            continue
        arms.append(
            {
                "road": current["编号"],
                "center": road["中心线_米"],
                "width": width,
                "runs": ids,
            }
        )
        runs.extend(ids)
        points.extend(additions)
    if len({_address(p) for p in points}) != len(points):
        return None
    if wide_node and not all(wide(r["净宽"]) for r in rows):
        notes.append("两路宽度分属不同档位，暂按较宽路投影四角，需复核实际净宽。")
    if len(frames) == 3:
        notes.append("丁字路口背侧为投影角点，需复核安装面与连续路缘。")
    return {
        "points": points,
        "corners": corners,
        # Keep the projected corner coordinates independent of editable sites.
        "anchors": [list(anchors[i]) for i in active],
        "kind": "cross" if len(frames) == 4 else "tee",
        "runs": runs,
        "arms": arms,
        "roads": [r["编号"] for r in rows],
        "draft": True,
        "billable": False,
        "notes": notes
        + ["路口仅为几何草稿，须核实四周安装面、禁装和遮挡，不自动计量。"],
    }


def solve(rows, *, blocked=(), regions=()):
    """Return a draft for two isolated straight rows in metres, or None.

    Blocked XY addresses and region rings use the same metric coordinate frame.
    Order of rows and segment endpoints does not affect site numbering.
    """
    if not isinstance(rows, (list, tuple)) or len(rows) != 2:
        return None
    if any(
        not isinstance(r, dict)
        or not isinstance(r.get("编号"), str)
        or not r["编号"].strip()
        or not isinstance(r.get("坐标"), (list, tuple))
        or r.get("路缘待核")
        or "净宽" not in r
        for r in rows
    ):
        return None
    if rows[0].get("楼层") != rows[1].get("楼层"):
        return None
    rows = sorted(rows, key=lambda r: r["编号"])
    if rows[0]["编号"] == rows[1]["编号"]:
        return None
    geometry = junction_split(rows)
    if geometry is None:
        return None
    anchors, frames = geometry
    if blocked:
        classify(blocked, [])
    denied = {_address(p) for p in blocked}
    eligible = _allowed(anchors, denied, regions)
    wide_node = junction_counts(max(r["净宽"] for r in rows)) == (4,)
    options = [(0, 1, 2, 3)] if wide_node else [(0, 2), (1, 3)]
    if not wide_node and math.dist(anchors[0], anchors[2]) < MIN_SPACING - EPS:
        options = [(i,) for i in range(4)]
    drafts = [
        _draft(rows, frames, anchors, ids, eligible, denied, regions, wide_node)
        for ids in options
    ]
    return max(
        (d for d in drafts if d),
        key=lambda d: (len(d["corners"]), len(d["arms"])),
        default=None,
    )
