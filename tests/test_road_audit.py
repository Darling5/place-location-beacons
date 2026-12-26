"""Synthetic checks using deliberately faulty final results, independent of layout."""

import math
import pytest

from scripts import plan_bluetooth
from scripts.road_audit import audit_runs


def road(w=6):
    return {"名称": "A", "中心线_米": [[0, 0], [16, 0]], "净宽_米": w}


def check(coords, ids=(("a", "b", "c"),), spec=None):
    sites = {chr(97 + i): {"坐标_米": xy} for i, xy in enumerate(coords)}
    audit_runs(spec or road(), ids, sites)


@pytest.mark.parametrize(
    "bad, reason",
    [
        ([(1, 3), (8, -3), (16, 3)], "端点"),
        ([(0, 3), (8, 3), (16, 3)], "交错"),
        ([(0, 3), (8, -2.9), (16, 3)], "安装边线"),
        ([(0, 3), (8.01, -3), (16, 3)], "间距"),
        ([(0, 3), (math.nan, -3), (16, 3)], "安装边线"),
    ],
)
def test_tampered_output(bad, reason):
    with pytest.raises(ValueError, match=reason):
        check(bad)


def test_duplicate_missing_wrong_side():
    p = [(0, 3), (8, -3), (16, 3)]
    check(p)
    for change in ("a", "d"):
        with pytest.raises(ValueError, match="点号"):
            check(p, (("a", "b", change),))
    with pytest.raises(ValueError, match="同一侧"):
        check(
            [(0, 5), (9, 5), (0, 5), (9, 5)],
            (("a", "b"), ("c", "d")),
            {**road(10), "中心线_米": [[0, 0], [9, 0]]},
        )


def test_narrow_same_side_too_close():
    with pytest.raises(ValueError, match="同侧过密"):
        check(
            [(0, 4.5), (3, -4.5), (6, 4.5)],
            spec={**road(9), "中心线_米": [[0, 0], [6, 0]]},
        )


def test_solver_cannot_self_certify(monkeypatch):
    def invalid(*args, **kwargs):
        return {"点列": [[(0, 3), (9, -3), (16, 3)]], "待核": [], "前后距离_米": 10}

    monkeypatch.setattr(plan_bluetooth, "plan_road", invalid)
    with pytest.raises(ValueError, match="A-1-1 / A-1-2 间距"):
        plan_bluetooth.survey({"道路": [road()]})


@pytest.mark.parametrize(
    "width, actual, count", [(6, 6, 11), (9.99, 6, 11), (10, 7, 18), (10.01, 10, 18)]
)
def test_reverse_diagonal_and_measured_edges(width, actual, count):
    for endpoints in ([[0, 0], [48, 64]], [[48, 64], [0, 0]]):
        spec = {**road(width), "中心线_米": endpoints, "安装横距_米": actual}
        planned = plan_bluetooth.survey({"道路": [spec]})
        assert planned["初排点数"] == count
