"""Discrete UWB station selection. Enforce visibility, geometry and timing together."""

from __future__ import annotations

import math
from collections import Counter
from itertools import combinations
from time import monotonic

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_matrix

if __package__:
    from .uwb_geometry import visible, witness
else:
    from uwb_geometry import visible, witness


class Infeasible(ValueError):
    pass


def select(stations, groups, mode, channel, dim, obstacles, limit):
    """Minimise station count, then prefer documented sites and mounting surfaces.

    Each row is a sparse binary constraint. If an incumbent covers a probe
    with a geometrically invalid set, any valid solution must add at least
    one other visible station there. Repeat until all witnesses pass.
    """
    n = len(stations)
    if not n:
        raise Infeasible("没有可用候选基站")
    levels = (2 if channel == "Ch2" else 8) if mode == "VTDOA" else 0
    ids = range(n)
    size = n * (1 + levels)
    rows = []

    def rule(indices, lo, hi=math.inf, negative=()):
        rows.append((list(indices), list(negative), lo, hi))

    def layer(i, j):
        return n * (1 + j) + i

    for i, s in enumerate(stations):
        if s.required or s.source:
            rule([i], 1)
    preferred = Counter()
    for group in groups:
        proof = witness(group, stations, mode, dim)
        if proof and dim == 2:
            preferred.update(proof["基站"])
        if not proof:
            raise Infeasible(f"检查点 {groups[group][0]} 无满足可视数量和几何条件的组合")
        rule(group, dim + 1)
    neighbours = [set() for _ in ids]
    for i, j in combinations(ids, 2):
        a, b = stations[i].pos, stations[j].pos
        if math.dist(a[:2], b[:2]) < 1e-6:
            rule([i, j], 0, 1)
        elif mode != "TOF":
            if visible(a, b, obstacles, limit):
                neighbours[i].add(j)
                neighbours[j].add(i)
            elif mode == "TDOA":
                # Conservative interpretation: each pair in this sync group.
                rule([i, j], 0, 1)
    if levels:
        rule([layer(i, 0) for i in ids], 1, 8 if channel == "Ch2" else 1)
        if channel == "Ch2":
            for i, j in combinations(ids, 2):
                if j not in neighbours[i]:
                    rule([layer(i, 0), layer(j, 0)], 0, 1)
        rule(ids, 0, 16 if channel == "Ch2" else 50)
        pinned = any(s.source for s in stations)
        parents = [
            {k for k in neighbours[i] if s.parent is None or stations[k].key == s.parent}
            for i, s in enumerate(stations)
        ]
        for i, s in enumerate(stations):
            rule([layer(i, j) for j in range(levels)], 0, 0, [i])
            if pinned:
                rule([layer(i, 0)], int(s.source), int(s.source))
            if s.parent is not None:
                rule([layer(i, 0)], 0, 0)
            if s.level is not None:
                if s.level >= levels:
                    rule([i], 0, 0)
                else:
                    rule([layer(i, s.level)], 0, 0, [i])
            for j in range(1, levels):
                rule([layer(k, j - 1) for k in parents[i]], 0, math.inf, [layer(i, j)])
        if channel == "Ch2":
            for j in range(levels):
                rule([layer(i, j) for i in ids], 0, 8)
    cost = np.zeros(size)
    for i, s in enumerate(stations):
        cost[i] = 1 + (s.rank + 5 * bool(s.review)) / (20 * n)
        cost[i] -= preferred[s.key] / (100 * n * len(groups))
        for j in range(levels):
            cost[layer(i, j)] = (int(j == 0) if channel == "Ch2" else j) / (1000 * n * n)
    deadline = monotonic() + 60
    while True:
        rr, cc, v, lb, ub = [], [], [], [], []
        for index, (positive, negative, lo, hi) in enumerate(rows):
            rr.extend([index] * (len(positive) + len(negative)))
            cc.extend(positive + negative)
            v.extend([1.0] * len(positive) + [-1.0] * len(negative))
            lb.append(lo)
            ub.append(hi)
        matrix = coo_matrix((v, (rr, cc)), shape=(len(rows), size)).tocsc()
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise Infeasible("选址求解超时，需拆分或缩减候选，不能判为无解")
        result = milp(
            cost,
            integrality=np.ones(size),
            bounds=Bounds(0.0, 1.0),
            constraints=LinearConstraint(matrix, lb, ub),
            options={"time_limit": remaining, "mip_rel_gap": 0.0},
        )
        if not result.success:
            if result.status == 2:
                raise Infeasible("安装、覆盖与同步约束无法同时满足，请复核必选点、可视距离、同步层级与容量")
            raise Infeasible("选址求解未完成，需复核，不能判为无解")
        chosen = [i for i in ids if result.x[i] > 0.5]
        failures = []
        for group in groups:
            subset = tuple(i for i in chosen if i in group)
            if not witness(subset, stations, mode, dim):
                extra = set(group) - set(subset)
                if not extra:
                    raise Infeasible("可见基站几何不合格")
                failures.append(extra)
        if not failures:
            break
        for extra in failures:
            rule(extra, 1)
    depth = {}
    links = []
    if levels:
        depth = {i: next(j for j in range(levels) if result.x[layer(i, j)] > 0.5) for i in chosen}
        links.extend(combinations([i for i in chosen if depth[i] == 0], 2))
        for i, d in depth.items():
            if d:
                parent = min(
                    (j for j in parents[i] if depth.get(j) == d - 1),
                    key=lambda j: (math.dist(stations[i].pos, stations[j].pos), j),
                )
                links.append((parent, i))
    elif mode == "TDOA":
        links = list(combinations(chosen, 2))
    return chosen, depth, links
