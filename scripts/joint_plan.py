"""Conservative scene-level admission for isolated S03 junction drafts."""

import math
from collections import defaultdict

from shapely import LineString, Polygon, STRtree

if __package__:
    from .scope_kernel import check_edges
    from .junctions import solve
    from .road_conflicts import footprint_width, width_uncertain
else:
    from scope_kernel import check_edges
    from junctions import solve
    from road_conflicts import footprint_width, width_uncertain


def edge_review(rows, measured=()):
    """Recheck actual edge pairs in one Rust call, preserving the original order."""
    rejected = {r["编号"]: r["编号"] + " " + r["路缘待核"] for r in rows if r.get("路缘待核")}
    paired = [r for r in rows if "路缘_米" in r and not r.get("路缘待核")]
    if not paired:
        return rejected
    # Keep the same local frame as the detector for projected survey coordinates.
    origins = [r["路缘_米"][0] for r in paired]
    checks = check_edges([
        [[x - ox, y - oy] for x, y in r["路缘_米"]]
        for r, (ox, oy) in zip(paired, origins, strict=True)
    ])
    for r, check, (ox, oy) in zip(paired, checks, origins, strict=True):
        key = r["编号"]
        if (
            check is None
            or (key not in measured and abs(check["width"] - r["净宽"]) > 1e-6)
            or any(
                math.dist((x + ox, y + oy), b) > 1e-6
                for (x, y), b in zip(check["center"], r["坐标"], strict=True)
            )
        ):
            rejected[key] = f"{key} 路缘配对与道路候选不一致，需核实中心线和净宽"
    return rejected


def _references(scene):
    claims = defaultdict(list)
    for node in scene.get("路口", ()):
        source = node.get("来源", ())
        if isinstance(source, (list, tuple)):
            for key in source:
                claims[key].append(frozenset(source))
    return claims


def _barriers(scene, zone):
    obstacles = [zone] if zone is not None else []
    for kind, shape in (("建筑", Polygon), ("墙线", LineString)):
        for row in scene.get(kind, ()):
            # Weak closed polygons may be the border of the entire sheet.
            # Retain walls even when weak, never cross a declared wall.
            if kind == "建筑" and row.get("等级") == "待辨认":
                continue
            obstacles.append(shape(row["坐标"]))
    if any(not s.is_valid or s.is_empty for s in obstacles):
        return None
    return STRtree(obstacles)


def batches(
    selected, scene, *, measured=(), zone=None, uncertainty=None, blocked=(), regions=()
):
    """Admit disjoint two-road components only. Work in one metric plane.

    Selection limits candidates, not evidence: unselected branches, shared
    junctions and walls still veto a draft. Caller must remove admitted IDs
    from any independent straight-road processing, including near-curb tees.
    """
    selected = list(selected)
    chosen = {r["编号"]: r for r in selected}
    if len(selected) < 2 or len(chosen) != len(selected):
        return []
    original = scene.get("道路", ())
    rows = {r["编号"]: r for r in original}
    if len(rows) != len(original):
        return []
    # Use measured widths for both the envelope index and the eventual solver.
    rows.update(chosen)
    measured = set(measured)
    keys = list(rows)
    footprints = []
    for row in rows.values():
        width = row.get("净宽")
        if type(width) not in (int, float) or not math.isfinite(width) or not 2.4 <= width <= 35:
            return []
        line = LineString(row["坐标"])
        if not line.is_valid or line.is_empty or not 0.1 <= line.length <= 10000:
            return []
        footprints.append(line.buffer(footprint_width(row) / 2, cap_style="flat"))
    index = STRtree(footprints)
    blockers = _barriers(scene, zone)
    if blockers is None:
        return []
    claims = _references(scene)
    partner = {}
    for i, key in enumerate(keys):
        if key not in chosen:
            continue
        r = chosen[key]
        # This solver places corners on the kerbs. Keep other surveyed offsets
        # as blockers, never silently shift them back to the net road width.
        if r.get("安装横距_米", r["净宽"]) != r["净宽"]:
            continue
        if r.get("路缘待核") or any(abs(n) > 1e7 for xy in r["坐标"] for n in xy):
            # The independent curb check uses local offsets. The junction
            # solver still addresses the entire scene in one metric frame.
            continue
        if key not in measured:
            if r.get("等级") != "较强":
                continue
            if uncertainty and width_uncertain(r["净宽"], *uncertainty):
                continue
        # Include contact within site-address precision as a conflict. The
        # Rust solver still rejects gaps, bends, overlaps and ambiguous ends.
        vicinity = footprints[i].buffer(2e-6)
        if len(blockers.query(vicinity, predicate="intersects")):
            continue
        hits = index.query(vicinity, predicate="intersects")
        adjacent = [keys[j] for j in hits if j != i]
        if len(adjacent) != 1:
            continue
        peer = adjacent[0]
        if claims[key] and claims[key] != [frozenset((key, peer))]:
            continue
        partner[key] = peer

    drafts = []
    for key in sorted(partner):
        peer = partner[key]
        if key < peer and partner.get(peer) == key:
            draft = solve([chosen[key], chosen[peer]], blocked=blocked, regions=regions)
            if draft:
                drafts.append(draft)
    return drafts
