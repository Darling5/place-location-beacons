"""PB33. The Shapely oracle below is test-only and sees synthetic geometry."""

import math
import random
from concurrent.futures import ThreadPoolExecutor

import pytest
from scripts import scope_kernel
from scripts.spacing_kernel import measure
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union


def square(x, y, w, h):
    return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]


def test_distance_closed_thresholds_and_monotone_rgb():
    lengths = [1, 6, 7, 7.9, 7.9999, 8, 9, 10, 10.0001, 10.1, 11, 12, 17]
    pairs = [[[0, 0], [3 * x, 4 * x]] for x in lengths]
    result = measure(pairs, 5)
    assert result == measure([r[::-1] for r in pairs], 5)
    assert [r["meters"] for r in result] == lengths
    colors = [r["color"] for r in result]
    assert colors[:2] == ["#DC2626"] * 2
    assert colors[5:8] == ["#16A34A"] * 3
    assert colors[-2:] == ["#2563EB"] * 2
    assert all(c != "#16A34A" for i, c in enumerate(colors) if not 5 <= i <= 7)
    red = [int(c[1:3], 16) for c in colors[:6]]
    blue = [int(c[-2:], 16) for c in colors[7:]]
    assert red == sorted(red, reverse=True) and blue == sorted(blue)


def test_no_crossing_closed_walls_concavities_or_include_gaps():
    edge = [[[1, 5], [9, 5]]]

    def read(**kwargs):
        return measure(edge, 1, **kwargs)[0]

    assert not read(walls=[[[5, 5], [5, 8]]])
    assert not read(walls=[[[1, 5], [4, 5]]])
    assert not read(walls=[[[5, 5], [5, 5]]])
    assert not read(buildings=[square(0, 0, 10, 10)])
    assert not read(regions=[{"mode": "exclude", "polygon": square(4, 4, 1, 2)}])

    def allowed(*rings):
        return read(regions=[{"mode": "include", "polygon": ring} for ring in rings])

    assert not allowed(square(0, 0, 4.999, 10), square(5, 0, 5, 10))
    assert not allowed(square(0, 0, 4.999999, 10), square(5, 0, 5, 10))
    diagonal = [[0, 0], [2.000001, 1.000001]]
    for ring in ([*diagonal, [0, 3]], [*diagonal, [2, 0]]):
        assert measure([diagonal], 1, regions=[{"mode": "include", "polygon": ring}])[0]
    assert allowed(square(0, 0, 5, 10), square(5, 0, 5, 10))
    assert allowed(square(0, 5, 10, 10))
    assert allowed(square(0, 0, 6, 10), square(4, 1, 7, 10))
    assert not allowed(
        [[0, 0], [10, 0], [10, 10], [6, 10], [6, 2], [4, 2], [4, 10], [0, 10]]
    )


def test_independent_intersections_and_length_oracle():
    rng = random.Random(90014)
    paths = [square(0, 0, 20, 13), square(12, 5, 20, 18)]
    walls = [[[2, 4], [16, 7], [13, 10]], [[10, 8], [12, 12]]]
    regions = [{"mode": "include", "polygon": path} for path in paths]
    exclude = square(16, 4, 2, 12)
    regions.append({"mode": "exclude", "polygon": exclude})
    inside = unary_union(list(map(Polygon, paths)))
    obstacles = unary_union([*map(LineString, walls), Polygon(exclude)])
    pairs = [
        [[rng.randint(-2, 35), rng.randint(-3, 25)] for _ in range(2)]
        for _ in range(1000)
    ]
    rows = measure(pairs, 2, walls=walls, regions=regions)
    assert any(rows)
    for pair, row in zip(pairs, rows, strict=True):
        edge = LineString(pair)
        if edge.length and inside.covers(edge) and not obstacles.intersects(edge):
            assert row and abs(row["meters"] - edge.length / 2) < 1e-7
        else:
            assert row is None


def test_inputs_missing_component_and_isolation(monkeypatch, tmp_path):
    with ThreadPoolExecutor(4) as pool:

        def call(i):
            return measure([[[0, 0], [i, 0]]], 1)[0]["meters"]

        assert list(pool.map(call, range(1, 40))) == list(range(1, 40))
    assert measure([], 1) == []
    assert measure([[[0, 0], [0, 0]]], 1) == [None]
    for scale in (0, math.nan, math.inf, True):
        with pytest.raises(ValueError):
            measure([], scale)
    for bad in ([[0, 0], [math.nan, 1]], [[0, 0], [1, 2, 3]], [[0, 0], [1, False]]):
        with pytest.raises(ValueError):
            measure([bad], 1)
    with pytest.raises(ValueError):
        measure(
            [[[0, 0], [1, 1]]],
            1,
            regions=[{"mode": "exclude", "polygon": [[0, 0], [1, 1], [1, 0], [0, 1]]}],
        )
    monkeypatch.setattr(scope_kernel, "_WASM", tmp_path / "missing.wasm")
    with pytest.raises(RuntimeError):
        measure([[[0, 0], [8, 0]]], 1)
