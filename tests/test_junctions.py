"""Independent checks on saved site coordinates in the S03 synthetic drafts."""

import itertools
import math
from collections import Counter

import pytest

from scripts.junctions import solve
from scripts.road_audit import audit_runs


def roads(width=6, other=None, end=63):
    return [
        {"编号": "R1", "坐标": [[110, 33], [170, 33]], "净宽": width},
        {
            "编号": "R2",
            "坐标": [[140, 3], [140, end]],
            "净宽": width if other is None else other,
        },
    ]


def check_runs(result):
    assert result["draft"] and not result["billable"]
    points = result["points"]
    assert len(set(map(tuple, points))) == len(points)
    sites = {i: {"坐标_米": p} for i, p in enumerate(points)}
    assert [run for arm in result["arms"] for run in arm["runs"]] == result["runs"]
    for arm in result["arms"]:
        audit_runs(
            {"名称": arm["road"], "净宽_米": arm["width"], "中心线_米": arm["center"]},
            arm["runs"],
            sites,
        )
        for run in arm["runs"]:
            assert run[0] in result["corners"]
            for a, b in itertools.pairwise(run):
                assert 8 - 1e-6 <= math.dist(points[a], points[b]) <= 10 + 1e-6


@pytest.mark.parametrize(
    ("width", "count", "angles", "runs"), [(6, 18, 2, 4), (10, 28, 4, 8)]
)
def test_isolated_cross(width, count, angles, runs):
    result = solve(roads(width))
    check_runs(result)
    assert result["kind"] == "cross"
    assert len(result["points"]) == count
    assert len(result["corners"]) == angles
    assert [result["points"][i] for i in result["corners"]] == result["anchors"]
    assert len(result["runs"]) == runs
    frequency = Counter(idx for run in result["runs"] for idx in run)
    for i in range(count):
        assert frequency[i] == (2 if i in result["corners"] else 1)
    h = width / 2
    assert all(
        abs(result["points"][i][0] - 140) == abs(result["points"][i][1] - 33) == h
        for i in result["corners"]
    )
    result["points"][result["corners"][0]][0] += 1
    assert result["anchors"][0] != result["points"][result["corners"][0]]


def test_orientation_permutation_and_saved_distances():
    for width in (6, 10, 10.01):
        canonical = solve(roads(width))
        for degrees in (0, 15.1, 45, 90, 125, 183.5, 231, 270, 312.3):
            c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))

            def turn(p, c=c, s=s):
                return [8e6 + c * p[0] - s * p[1], -7e6 + s * p[0] + c * p[1]]

            rows = roads(width)
            for row in rows:
                row["坐标"] = [turn(p) for p in row["坐标"]]
            result = solve(rows)
            check_runs(result)
            assert len(result["points"]) == len(canonical["points"])
            for p in canonical["points"]:
                assert (
                    min(math.dist(turn(p), candidate) for candidate in result["points"])
                    < 1e-6
                )
            for row in rows:
                row["坐标"].reverse()
            assert solve(rows[::-1]) == result


@pytest.mark.parametrize("width", [6, 10])
def test_tee_at_axis_or_actual_near_curb_only(width):
    stop = 33 - width / 2
    at_axis = solve(roads(width, end=33))
    at_curb = solve(roads(width, end=stop))
    assert at_axis == at_curb and at_curb["kind"] == "tee"
    assert len(at_curb["arms"]) == 3
    assert len(at_curb["corners"]) == (4 if width >= 10 else 2)
    check_runs(at_curb)
    for endpoint in (stop - 0.001, stop + 0.001, 33.001, 33 + width / 2):
        assert solve(roads(width, end=endpoint)) is None


def test_no_crossing_if_ambiguous_or_disconnected():
    rows = roads()
    assert solve(rows[:1]) is None
    assert solve(rows + [roads(8)[0]]) is None
    assert solve([rows[0], rows[0]]) is None
    assert solve([rows[0], {**rows[1], "楼层": "F2"}]) is None
    for pair in (
        [[140, 3], [141, 63]],  # skew
        [[200, 3], [200, 63]],  # outside the first road
        [[120, 33], [160, 33]],  # collinear
        [[170, 3], [170, 33]],  # simple turn
        [[140, 3], [140, 33], [140, 63]],  # unverified intermediate vertex
    ):
        assert solve([rows[0], {**rows[1], "坐标": pair}]) is None


def test_invalid_spacing_keeps_only_corner_draft():
    near = solve(roads(9.99))
    assert len(near["points"]) == len(near["corners"]) == 2
    assert not near["runs"] and not near["billable"]
    assert any("过密" in reason for reason in near["notes"])
    assert len(solve(roads(10.01))["corners"]) == 4
    small = solve(roads(4))
    assert len(small["corners"]) == 1
    assert any("不足 8 米" in reason for reason in small["notes"])
    check_runs(small)


def test_blocked_corner_switches_diagonal_or_suspends_arm():
    narrow = solve(roads(), blocked=[[143, 36]])
    assert len(narrow["corners"]) == 2 and [143, 36] not in narrow["points"]
    check_runs(narrow)
    broad = solve(roads(10), blocked=[[145, 38]])
    assert len(broad["corners"]) == 3 and [145, 38] not in broad["points"]
    assert len(broad["arms"]) == 2 and any("禁装" in s for s in broad["notes"])
    check_runs(broad)
    assert solve(roads(10), blocked=solve(roads(10))["points"]) is None


def test_cross_arm_crowding_checked_after_shared_site_assignment():
    result = solve(roads(8))
    check_runs(result)
    assert len(result["arms"]) == 2
    assert any("邻臂点位过密" in s for s in result["notes"])
    pts = result["points"]
    assert all(math.dist(p, q) >= 8 - 1e-6 for i, p in enumerate(pts) for q in pts[:i])
    mixed = solve(roads(6, 10))
    assert len(mixed["corners"]) == 4
    assert any("拐角过密" in s for s in mixed["notes"])
    assert not mixed["billable"]


def test_cut_off_arm_never_silently_truncated_to_invalid_pitch():
    exclusion = {
        "mode": "exclude",
        "polygon": [[162, 20], [172, 20], [172, 50], [162, 50]],
    }
    result = solve(roads(), regions=[exclusion])
    assert len(result["arms"]) == 3
    assert all(x < 162 for x, _ in result["points"])
    assert any("切断" in s for s in result["notes"])
    check_runs(result)
    assert solve(roads(), regions=[{**exclusion, "mode": "include"}]) is None


def test_paired_kerbs_agree_with_existing_straight_road_candidates():
    from scripts.scene_detect import pair_edges
    from scripts.scope_kernel import check_edges

    for w in (6, 9.99, 10, 10.01):
        h = w / 2
        pairs = [
            [(110, 33 - h), (170, 33 - h), (170, 33 + h), (110, 33 + h)],
            [(140 - h, 3), (140 - h, 63), (140 + h, 3), (140 + h, 63)],
        ]
        rows = []
        for i, (pair, result) in enumerate(
            zip(pairs, check_edges(pairs), strict=True), 1
        ):
            ((line, width, _),) = pair_edges([(pair[:2], "a"), (pair[2:], "b")], True)
            assert result["center"] == line
            assert result["width"] == pytest.approx(width, abs=1e-7)
            rows.append(
                {"编号": f"R{i}", "坐标": result["center"], "净宽": result["width"]}
            )
        assert solve(rows) == solve(roads(w))
