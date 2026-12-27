"""Independent GEOS cross-checks for the Rust region kernel. All inputs are synthetic."""

import math
import random
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest
import shapely as sh
from scripts.scope_kernel import classify


def ring(seed, size, x0=0, y0=0, radius=300):
    rng = random.Random(seed)
    offset = rng.random()
    coords = []
    for i in range(size):
        angle = (i + offset) * 2 * math.pi / size
        distance = rng.uniform(0.3, 1.0) * radius
        coords.append(
            (
                round(x0 + distance * math.cos(angle)),
                round(y0 + distance * math.sin(angle)),
            )
        )
    if rng.randrange(2):
        coords.reverse()
    if rng.randrange(2):
        coords.append(coords[0])
    assert sh.is_valid(sh.Polygon(coords))
    return coords


def reference(points, regions):
    """Use exact grid coordinates, including vertices and half-integer edge midpoints."""
    markers = sh.points(points)
    included = np.zeros(len(points), dtype=bool)
    excluded = np.zeros(len(points), dtype=bool)
    has_includes = False
    for region in regions:
        poly = sh.Polygon(region["polygon"])
        sh.prepare(poly)
        if region["mode"] == "include":
            has_includes = True
            included |= sh.covers(poly, markers)
        else:
            excluded |= sh.covers(poly, markers)
    if not has_includes:
        included[:] = True
    return np.where(
        excluded, "excluded", np.where(included, "keep", "outside")
    ).tolist()


def compare(seed):
    rng = random.Random(seed)
    points = [(rng.randint(-500, 500), rng.randint(-500, 500)) for _ in range(250)]
    regions = []
    for j in range(rng.randint(1, 6)):
        poly = ring(
            1000 * seed + j,
            rng.randint(3, 30),
            rng.randint(-200, 200),
            rng.randint(-200, 200),
        )
        regions.append({"mode": rng.choice(["include", "exclude"]), "polygon": poly})
        points.extend(poly)
        points.extend(
            ((x + u) / 2, (y + v) / 2)
            for (x, y), (u, v) in zip(poly, poly[1:] + poly[:1])
        )
    assert classify(points, regions) == reference(points, regions), seed


def test_concurrent_random_polygons_match_geos():
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(compare, range(240)))


def test_simple_polygon_validation_matches_geos():
    for seed in range(1600):
        rng = random.Random(seed)
        poly = [
            (rng.randrange(12), rng.randrange(12)) for _ in range(rng.randrange(3, 12))
        ]
        # GEOS permits consecutive duplicate vertices, whereas the kernel rejects them.
        if len(set(poly)) < len(poly):
            continue
        region = {"mode": "include", "polygon": poly}
        if sh.is_valid(sh.Polygon(poly)):
            assert classify([], [region]) == [], seed
        else:
            with pytest.raises(ValueError):
                classify([], [region])


@pytest.mark.parametrize(
    "n,vertices,count",
    [(3000, 4, 1), (3000, 16, 64), (3000, 256, 4), (50000, 4, 1), (50000, 80, 1)],
)
def test_batch_limits_match_geos(n, vertices, count):
    regions = [
        {"mode": "include", "polygon": ring(533 + i, vertices, radius=3000)}
        for i in range(count)
    ]
    points = [(i % 1200, i % 900) for i in range(n)]
    assert classify(points, regions) == reference(points, regions)
