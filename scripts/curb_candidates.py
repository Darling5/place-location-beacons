"""PB08. Metric, explicitly identified CAD road layers only.

Spatial search and provenance stay with the reader. Rust checks each proposed
pair in both directions. Ambiguous, tapered and curved rows are review-only.
"""

import math
import struct
import sys
from array import array
from itertools import islice, pairwise

from shapely import LineString, Point, STRtree, box

if __package__:
    from . import scope_kernel as kernel
else:
    import scope_kernel as kernel


def _check(values, arcs):
    n = len(values)
    if not 1 <= n <= 10000:
        raise ValueError("路缘批次大小无效")
    words = array("d")
    origins = []
    for row in values:
        if len(row) != 10 or any(
            type(v) not in (float, int) or not -1e9 <= v <= 1e9 for v in row
        ):
            raise ValueError("路缘坐标无效或超出范围")
        # Projected survey eastings can exceed 10^7 m. Shift each pair
        # separately. The kernel still enforces its original local bounds.
        x, y = row[:2]
        origins.append((x, y))
        local = list(row)
        for k in (0, 5) if arcs else (0, 2, 4, 6):
            local[k] -= x
            local[k + 1] -= y
        if any(abs(v) > 1e7 for v in local):
            raise ValueError("局部路缘超出范围")
        words.extend(local)
    if sys.byteorder != "little":
        words.byteswap()
    try:
        with kernel._instance(kernel._WASM, 100_000_000) as (store, api):
            mem = api["memory"]
            start = api["input_addr"](store)
            mem.write(store, words.tobytes(), start)
            if api["curbs_run"](store, n, int(arcs)):
                raise RuntimeError
            out = mem.read(store, start, start + 80 * n)
            if len(out) != 80 * n:
                raise RuntimeError
            result = []
            for (ox, oy), (code, x, y, u, v, w, lo, hi) in zip(
                origins, struct.iter_unpack("<8d16x", out), strict=True
            ):
                if code and not arcs:
                    u += ox
                    v += oy
                result.append((code, x + ox, y + oy, u, v, w, lo, hi))
            return result
    except Exception as exc:
        raise RuntimeError("路缘判别组件不可用") from exc


def _chains(items):
    """Join isolated breaks only. Do not bridge forks, bends or openings."""
    pts = [v for segment, _ in items for v in segment]
    tree = STRtree([Point(v) for v in pts])
    neighbours = {}
    for i, p in enumerate(pts):
        if items[i // 2][1].startswith("闭合"):
            continue
        near = tree.query(box(p[0] - 0.25, p[1] - 0.25, p[0] + 0.25, p[1] + 0.25))
        if len(near) == 2:
            j = int(near[0]) if int(near[0]) != i else int(near[1])
            if i // 2 != j // 2 and math.dist(p, pts[j]) <= 0.25:
                neighbours[i] = j
    joined = {}
    for i, j in neighbours.items():
        if neighbours.get(j) != i:
            continue
        # A join has opposite outgoing directions, no lateral shift and
        # no backtracking. A straight edge may be digitized in either direction.
        a, b, c, d = pts[i ^ 1], pts[i], pts[j], pts[j ^ 1]
        length = math.dist(a, d)
        if length < 1:
            continue
        ux, uy = (d[0] - a[0]) / length, (d[1] - a[1]) / length
        if (c[0] - b[0]) * ux + (c[1] - b[1]) * uy < -1e-6:
            continue
        if max(abs((q[0] - a[0]) * uy - (q[1] - a[1]) * ux) for q in (b, c)) > 1e-4:
            continue
        if length < math.dist(a, b) + math.dist(c, d) - 1e-6:
            continue
        joined[i] = j
    used = set()
    output = []
    for i in range(len(pts)):
        if i in joined or i // 2 in used:
            continue
        sequence = [i]
        while sequence[-1] ^ 1 in joined:
            sequence.append(joined[sequence[-1] ^ 1])
        used.update(j // 2 for j in sequence)
        if len(sequence) == 1:
            j = sequence[0] // 2
            output.append((j, items[j][0], (items[j][1],), 0.0))
            continue
        a, d = pts[i], pts[sequence[-1] ^ 1]
        length = math.dist(a, d)
        gap = sum(math.dist(pts[j ^ 1], pts[k]) for j, k in pairwise(sequence))
        # Test against the entire chord, not just local headings.
        valid = (
            len(sequence) <= 64
            and length > 0
            and gap <= 0.03 * length
            and all(
                abs(
                    (pts[k][0] - a[0]) * (d[1] - a[1])
                    - (pts[k][1] - a[1]) * (d[0] - a[0])
                )
                <= 0.001 * length
                for j in sequence
                for k in (j, j ^ 1)
            )
        )
        if valid:
            output.append(
                (
                    min(sequence) // 2,
                    [a, d],
                    tuple(items[j // 2][1] for j in sequence),
                    gap,
                )
            )
        else:
            output.extend(
                (j // 2, items[j // 2][0], (items[j // 2][1],), 0.0) for j in sequence
            )
    for j, (segment, source) in enumerate(items):
        if j not in used:
            output.append((j, segment, (source,), 0.0))
    return [
        (edge, src, gap)
        for _, edge, src, gap in sorted(output)
        if math.dist(*edge) >= 8 - 5e-8
    ]


def _nearby(rows, arcs):
    shapes = [Point(a[:2]) if arcs else LineString(a) for a, _, _ in rows]
    tree = STRtree(shapes)
    count = 0
    for i, (a, src, _) in enumerate(rows):
        x, y, X, Y = shapes[i].bounds
        reach = 1e-5 if arcs else 35.01
        hits = tree.query(box(x - reach, y - reach, X + reach, Y + reach))
        if len(hits) > 500:
            raise OverflowError
        for j in sorted(int(n) for n in hits if n > i):
            b, other, _ = rows[j]
            if not src[0].startswith("闭合") and not set(src).isdisjoint(other):
                continue
            count += 1
            if count > 100000:
                raise OverflowError
            yield i, j, (*a, *b) if arcs else (*a[0], *a[1], *b[0], *b[1], 0.0, 0.0)


def candidates(items, *, arcs=False):
    if len(items) > 20000:
        raise OverflowError
    rows = [(arc, (src,), 0.0) for arc, src in items] if arcs else _chains(items)
    if len(rows) < 2:
        return
    pending = _nearby(rows, arcs)
    best = {}
    ties = set()
    while batch := list(islice(pending, 10000)):
        checks = _check([row for _, _, row in batch], arcs)
        for (i, j, _), check in zip(batch, checks, strict=True):
            code, *rest = check
            if code == 0:
                continue
            width = rest[5] if arcs else rest[4]
            length = (
                rest[2] * math.radians(rest[4])
                if arcs
                else math.dist(rest[:2], rest[2:4])
            )
            score = (code, round(width, 6), -round(length, 6))
            for k, peer in ((i, j), (j, i)):
                if k not in best or score < best[k][0]:
                    best[k] = (score, peer, check)
                    ties.discard(k)
                elif score == best[k][0]:
                    ties.add(k)
    for i, (_, j, check) in sorted(best.items()):
        if i > j or best[j][1] != i:
            continue
        a, src, gap = rows[i]
        b, other, gap2 = rows[j]
        sources = list(dict.fromkeys((*src, *other)))
        code, x, y, u, v, w, lo, hi = check
        meta = {}
        if code == 3:
            n = max(8, min(96, math.ceil(w / 3)))
            angles = [math.radians(v + w * t / n) for t in range(n + 1)]
            center = [
                [x + u * math.cos(angle), y + u * math.sin(angle)] for angle in angles
            ]
            w = lo
            meta["路缘待核"] = "同心弧路缘，需分段复核弯道和安装面"
        else:
            center = [[x, y], [u, v]]
            meta["路缘_米"] = [list(p) for p in (*a, *b)]
            if code == 2:
                meta["变化净宽_米"] = [lo, hi]
                meta["路缘待核"] = "变宽路段，需按实际净宽拆分，不能采用平均宽度"
            elif i in ties or j in ties:
                meta["路缘待核"] = "路缘存在等距配对，需确认道路两侧"
            if len(src) > 1 or len(other) > 1:
                meta["断线间隙合计_米"] = round(gap + gap2, 7)
        evidence = meta.get("路缘待核") or (
            "同层共线断段与对侧路缘"
            if "断线间隙合计_米" in meta
            else "道路图层与平行边线"
        )
        yield center, sources, evidence, dict(meta, 净宽=w)
