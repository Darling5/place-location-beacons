"""Differential checks against the independent, single-ray UWB audit."""

import json
import math
import random
from pathlib import Path

import pytest

from scripts import plan_uwb
from scripts import uwb_geometry as geometry


def scalar_groups(probes, sites, objects, limit):
    for p in probes:
        yield tuple(
            i for i, q in enumerate(sites) if geometry.visible(p, q, objects, limit)
        )


@pytest.mark.parametrize(
    "p, q, expected",
    [
        ((0, 0, 1), (0, 0, 1), False),  # point exactly on the base
        ((0, 0, 4), (0, 0, 4), True),
        ((0, 0, -1), (0, 0, 4), False),  # vertical ray
        ((0, 0, 3), (1, 0, 4), False),  # touches only at one height
        ((-1, 0, 0), (0, 0, 1), False),
        ((-1, 3, 1), (1, 3, 1), False),  # touches the wall endpoint
        ((0, -4, 2), (0, 4, 2), False),  # collinear
        ((-1, 0, 1), (1, 0, 5), False),  # crosses exactly at the top
        ((-1, 0, 1), (1, 0, 5.000001), True),
        ((-1, 0, 0), (1, 0, 1.99), True),  # crosses below the base
        ((1, 0, 2), (1, 50 + geometry.EPS, 2), True),
        ((1, 0, 2), (1, math.nextafter(50 + geometry.EPS, math.inf), 2), False),
    ],
)
def test_closed_edges_and_distance(p, q, expected):
    objects = geometry.barriers(
        [{"墙线_米": [[0, -3], [0, 3]], "底高_米": 1, "顶高_米": 3}]
    )
    for a, b in ((p, q), (q, p)):
        assert geometry.visible(a, b, objects, 50) == expected
        assert list(geometry.visibility_groups([a], [b], objects, 50)) == [
            (0,) if expected else ()
        ]


def test_endpoint_uses_same_floating_point_interpolation_as_audit():
    # 2.0 + (0.1 - 2.0) rounds to 0.10000000000000009, just short of the wall.
    objects = geometry.barriers([{"墙线_米": [[0.1, -1], [0.1, 1]]}])
    p, q = (2.0, 0.0, 1.0), (0.1, 0.0, 1.0)
    assert (
        list(geometry.visibility_groups([p, q], [q, p], objects, 50))
        == list(scalar_groups([p, q], [q, p], objects, 50))
        == [(0, 1), ()]
    )


def test_mixed_heights_polylines_and_polygons_match_each_station():
    rng = random.Random(2401)

    def random_xyz():
        return (
            rng.uniform(-8, 8),
            rng.uniform(-8, 8),
            rng.choice([-1, 0, 1.4, 2.5, 5]),
        )

    probes = [random_xyz() for _ in range(101)]
    sites = [random_xyz() for _ in range(23)]
    objects = geometry.barriers(
        [
            {"墙线_米": [[-1, 4], [1, 1], [3, -2]], "底高_米": -1, "顶高_米": 1.4},
            {"墙线_米": [[-2, -4], [2, 4]]},
            {"墙线_米": [[-5, 4], [3, 2]]},
            {"轮廓_米": [[1, 0], [4, -1], [2, 1], [4, 3], [1, 3]], "底高_米": 2.5},
            {"轮廓_米": [[-5, -4], [-2, -4], [-3, -1]], "顶高_米": 2.5},
        ]
    )
    expected = list(scalar_groups(probes, sites, objects, 10))
    assert any(0 < len(group) < len(sites) for group in expected)
    for size in (19, 73, 4096):
        actual = geometry.visibility_groups(
            iter(probes), sites, objects, 10, batch_size=size
        )
        assert list(actual) == expected


def test_split_rows_stay_bounded_and_keep_candidate_order(monkeypatch):
    batch = geometry._visible_batch
    lengths = []

    def measured(pairs, by_height, limit):
        lengths.append(len(pairs))
        return batch(pairs, by_height, limit)

    monkeypatch.setattr(geometry, "_visible_batch", measured)
    sites = [(x, 0, 2.5) for x in range(5000)]
    probes = [sites[4095], sites[1]]
    rows = geometry.visibility_groups(iter(probes), sites, [], 2)
    assert next(rows) == (4093, 4094, 4095, 4096, 4097)
    assert lengths == [4096, 4096]
    assert list(rows) == [(0, 1, 2, 3)]
    assert lengths == [4096, 4096, 1808]
    assert list(geometry.visibility_groups(probes, [], [], 2)) == [(), ()]
    assert list(geometry.visibility_groups([], sites, [], 2)) == []
    with pytest.raises(ValueError):
        list(geometry.visibility_groups(probes, sites, [], 2, batch_size=0))


def test_all_three_plans_match_and_audits_bypass_batches(monkeypatch):
    data = json.loads(
        Path(__file__).with_name("uwb_example.json").read_text(encoding="utf-8")
    )
    planned = plan_uwb.plan(data)
    monkeypatch.setattr(plan_uwb, "visibility_groups", scalar_groups)
    assert plan_uwb.plan(data) == planned

    def no_batch(*args):
        pytest.fail("An independent audit must use visible()")

    monkeypatch.setattr(plan_uwb, "visibility_groups", no_batch)
    data["操作"] = "复核"
    for zone, output in zip(data["区域"], planned["区域"], strict=True):
        chosen = {s["点号"] for s in output["基站"]}
        zone["候选基站"] = [s for s in zone["候选基站"] if s["点号"] in chosen]
    audited = plan_uwb.plan(data)
    assert [z["采样分组"] for z in audited["区域"]] == [
        z["采样分组"] for z in planned["区域"]
    ]
