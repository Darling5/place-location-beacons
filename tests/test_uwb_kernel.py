"""PB19. Differential testing of the native module against the scalar reference."""

import math
import random

import numpy as np
import pytest

from scripts import uwb_geometry as g
from scripts import uwb_kernel as kernel


def compare(probes, sites, objects, limit=50, batch_size=4096):
    reference = [
        tuple(i for i, q in enumerate(sites) if g.visible(p, q, objects, limit))
        for p in probes
    ]
    report = {}
    rows = list(
        g.visibility_groups(
            probes, sites, objects, limit, batch_size=batch_size, report=report
        )
    )
    assert rows == reference
    assert report == {
        "视线数": len(probes) * len(sites),
        "一致数": len(probes) * len(sites),
        "差异数": 0,
        "回退批次": 0,
        "回退原因": [],
    }
    return rows


def scene(local):
    rect = [[0, 0], [30, 0], [30, 20], [0, 20]]
    probes = g.samples({"采样步长_米": 2, "轮廓_米": rect, "卡片高度_米": 1.4})
    sites = [(*p, 2.5) for p in [*rect, [15, 0], [30, 10], [15, 20], [0, 10]]]
    walls = (
        [(1 + (i * 17) % 29, (i * 7) % 17, (i * 7) % 17 + 2) for i in range(65)]
        if local
        else [(x, 0, 20) for x in range(40, 104)] + [(16, 8, 12)]
    )
    objects = g.barriers([{"墙线_米": [[x, a], [x, b]]} for x, a, b in walls])
    return probes, sites, objects


@pytest.mark.parametrize("local, visible", [(False, 1451), (True, 607)])
def test_original_201_by_8_matrix(local, visible):
    probes, sites, objects = scene(local)
    assert len(probes) * len(sites) == 1608
    assert sum(map(len, compare(probes, sites, objects))) == visible


def test_closed_boundaries_and_distance_cutoff():
    wall = g.barriers([{"墙线_米": [[0, -3], [0, 3]], "底高_米": 1, "顶高_米": 3}])
    for p, q, clear in [
        ((0, 0, -1), (0, 0, 4), False),
        ((0, -5, 1), (0, 5, 1), False),
        ((-1, 3, 1), (1, 3, 1), False),
        ((-1, 0, 1), (1, 0, 5), False),
        ((-1, 0, 1), (1, 0, 5.000001), True),
        ((-1, 0, 0), (1, 0, 1.99), True),
        ((1, 0, 2), (1, 50 + g.EPS, 2), True),
        ((1, 0, 2), (1, math.nextafter(50 + g.EPS, math.inf), 2), False),
    ]:
        for a, b in [(p, q), (q, p)]:
            assert compare([a], [b], wall) == [(0,) if clear else ()]
    roundoff = g.barriers([{"墙线_米": [[1, 5 / 3], [1, 5 / 3 + 1]]}])
    assert compare([(0, 0, 1)], [(3, 5, 2)], roundoff) == [(0,)]
    point = g.barriers([{"墙线_米": [[0.1, -1], [0.1, 1]]}])
    p, q = (2.0, 0.0, 1.0), (0.1, 0.0, 1.0)
    assert compare([p, q], [q, p], point) == [(0, 1), ()]


def test_finite_height_concave_and_station_order_across_chunks():
    objects = g.barriers(
        [
            {"墙线_米": [[-4, 1], [-1, 2], [1, 1]], "底高_米": -1, "顶高_米": 2.5},
            {
                "轮廓_米": [[2, 1], [5, 1], [4, 2], [5, 5], [2, 5]],
                "底高_米": 1.4,
                "顶高_米": 3,
            },
            {"墙线_米": [[0, -2], [0, 2]]},
        ]
    )
    rng = random.Random(199)

    def xyz():
        return tuple(rng.randint(-5, 5) for _ in range(3))

    compare(
        [xyz() for _ in range(87)],
        [xyz() for _ in range(29)],
        objects,
        limit=8,
        batch_size=137,
    )
    assert compare([(3, 2, 1.5)], [(3, 2, 1.5), (3, 2, 4)], objects) == [()]
    assert compare([(0, 0, 1)], [], objects) == [()]


def test_differences_fall_back_and_report_once_per_batch(monkeypatch, tmp_path):
    p, q = (0, 0, 1), (80, 0, 1)

    def rows():
        report = {}
        assert list(
            g.visibility_groups([p, q], [p, q], [], 50, batch_size=2, report=report)
        ) == [(0,), (1,)]
        return report

    monkeypatch.setattr(kernel, "_WASM", tmp_path / "missing.wasm")
    assert rows() == {
        "视线数": 4,
        "一致数": 0,
        "差异数": 0,
        "回退批次": 2,
        "回退原因": ["组件不可用或运行超限"],
    }
    monkeypatch.setattr(kernel, "_run", lambda *_: np.array([True, True]))
    assert rows() == {
        "视线数": 4,
        "一致数": 2,
        "差异数": 2,
        "回退批次": 2,
        "回退原因": ["结果不一致"],
    }
    monkeypatch.setattr(kernel, "_run", lambda *_: None)
    assert rows()["回退原因"] == ["超出支持范围"]
