"""PB17 local reflow. Verify coordinates independently of the native search."""

import itertools
import math
import random

import pytest

from scripts import field_kernel as field


def run(s, width=10, blocked=(), fixed=(), intervals=(), **kw):
    return field.reflow_run(
        s, width=width, fixed=fixed, blocked=blocked, intervals=intervals, **kw
    )


def test_minimal_anchored_wide_window_and_one_addition():
    s = list(range(0, 81, 10))
    assert run(s, blocked=[4]) == {
        "start": 2,
        "end": 6,
        "distances": [20, 28, 36, 44, 52, 60],
    }
    assert run(s, blocked=[4], fixed=[3])["start"] == 3
    assert run(s, blocked=[4], fixed=[3, 5]) is None
    assert run(s, blocked=[4, 6], fixed=[5]) is None
    assert run(s, blocked=[0]) is None
    assert run(s, intervals=[[0, 80, 81]]) is None
    assert run(s, intervals=[[1, 39, 41]]) is None
    assert run(s, intervals=[[0, 40, 40]]) == run(s, blocked=[4])
    assert run(s, blocked=[4], intervals=[[0, 29, 41]]) is None


def test_reuse_existing_count_and_order_endpoints_preserved():
    s = [0.0000002, 9, 18.0000003]
    result = run(s, blocked=[1])
    assert result["start"] == 0 and result["end"] == 2
    a, b, c = result["distances"]
    assert (a, c) == (s[0], s[-1]) and abs(b - 9) > 0.01


def test_alternate_side_with_one_or_two_measured_exclusions():
    s = list(range(0, 81, 8))
    original = run(s, width=6, blocked=[5])
    assert original["start"] == 3 and original["end"] == 7
    assert len(original["distances"]) == 7
    assert original["distances"][3] == 40  # opposite side
    both = [[0, 39.5, 40.5], [1, 39.5, 40.5]]
    changed = run(s, width=6, blocked=[5], intervals=both)
    assert not any(39.5 <= x <= 40.5 for x in changed["distances"])
    assert original == run(s, width=9.99, blocked=[5], edge_distance=6)
    assert run(s, width=9.99, blocked=[5]) is None
    assert run(s, width=6, blocked=[5], edge_distance=10) is None


def test_randomized_against_complete_run():
    rng = random.Random(5041)
    hits = misses = 0
    for _ in range(256):
        width = rng.choice([3, 5, 6, 7.5, 8, 9, 10, 10.01, 12])
        cross = 0 if width >= 10 else width
        pitch = rng.uniform(
            max(4, math.sqrt(max(0, 64 - cross**2))), math.sqrt(100 - cross**2)
        )
        n = rng.randrange(4, 30)
        offset = rng.uniform(-1200, 500)
        s = [offset + pitch * i for i in range(n)]
        affected, lock = rng.sample(range(1, n - 1), 2)

        def side(i, edge=cross):
            return i % 2 if edge else 0

        bans = [
            [side(affected), s[affected] - rng.random(), s[affected] + rng.random()]
        ]
        result = run(s, width, [affected], [lock], bans)
        if not result:
            misses += 1
            continue
        hits += 1
        i, j = result["start"], result["end"]
        assert i < affected < j and not i < lock < j
        replaced = s[:i] + result["distances"] + s[j + 1 :]
        assert s[lock] in replaced and s[i] in replaced and s[j] in replaced
        assert len(replaced) - n in (0, 2 if cross else 1)
        assert all(
            8 - 3e-6 <= math.hypot(b - a, cross) <= 10 + 3e-6 and b > a
            for a, b in itertools.pairwise(replaced)
        )
        assert all(b - a >= 8 - 3e-6 for a, b in zip(replaced, replaced[2:]))
        assert not any(
            side(k) == curb and low <= value <= high
            for k, value in enumerate(replaced)
            for curb, low, high in bans
        )
    assert hits > 160 and misses > 0


def test_confirmation_limits_and_missing_component(monkeypatch, tmp_path):
    s = [0, 9, 18]
    for bad in ([0, 9, 9], [0, -1, 1], [0, 8, float("nan")], [0, True, 19]):
        with pytest.raises(ValueError):
            run(bad)
    for kw in (
        {"blocked": [True]},
        {"fixed": [3]},
        {"intervals": [[2, 8, 9]]},
        {"intervals": [[0, 9, 8]]},
        {"width": 0},
        {"width": float("inf")},
    ):
        with pytest.raises(ValueError):
            run(s, **kw)
    assert run([0, 8, 19], blocked=[1]) is None
    assert run([i * 9 for i in range(5000)], blocked=list(range(1, 4999))) is None
    assert run([i * 9 for i in range(5000)], blocked=[2501])
    # Up to 128 overlapping field notes may describe the same obstacle.
    intervals = [[0, 579, 591]] + [[0, 100, 101]] * 127
    assert run([i * 9 for i in range(5000)], blocked=[65], intervals=intervals) is None
    monkeypatch.setattr(field, "_WASM", tmp_path / "missing.wasm")
    with pytest.raises(RuntimeError):
        run(s, blocked=[1])
