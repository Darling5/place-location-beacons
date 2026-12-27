"""Road footprint policy in metres, including the real scene workflow."""

from math import sqrt

import ezdxf
import pytest
from scripts.bluetooth import plan_road
from scripts.plan_bluetooth import survey
from scripts.road_conflicts import road_conflicts
from scripts.scene_plan import road_plan, scene_workflow
from shapely import LineString, box


def road(key, y, width=6):
    return {"编号": key, "净宽": width, "坐标": [[10, y], [90, y]]}


@pytest.mark.parametrize("width,edge,count", [(6, 5.99, 11), (6, 6, 11), (6, 6.01, 12),
                                               (9.99, 6, 11), (10, 6, 18), (10.01, 6, 18)])
def test_surveyed_mounting_lines_preserve_road_policy(width, edge, count):
    scene = {"道路": [road("A", 10)], "建筑": [], "墙线": [], "路口": []}
    settings = {"实测净宽_米": {"A": width}, "实测安装横距_米": {"A": edge}}
    selected = list(road_plan(scene, scene, settings, None, []))
    assert selected[0]["净宽_米"] == width and selected[0]["安装横距_米"] == edge
    plan = survey({"道路": selected})
    assert len(plan["点位"]) == count
    assert plan["道路"]["A"]["方式"] == ("双侧" if width >= 10 else "交错")
    assert scene["道路"] == [road("A", 10)]


def test_mounting_width_never_substitutes_for_missing_net_width():
    scene = {"道路": [road("A", 10, 10)], "建筑": [], "墙线": [], "路口": []}
    sheet = {"比例": {"可信度": "估算", "每米像素": 1, "每米像素参考范围": [0.9, 1.1]}}
    issues = []
    assert not list(road_plan(scene, scene, {"实测安装横距_米": {"A": 6}}, sheet, issues))
    assert "跨越 10 米" in issues[0]


@pytest.mark.parametrize("delta, reason", [(5.99, "范围重叠"), (6, "边界接触"), (6.01, None)])
def test_two_parallel_roads(delta, reason):
    rows = [road("A", 10), road("B", 10 + delta)]
    for selected in (rows, rows[::-1]):
        issues = []
        scene = {"道路": selected, "建筑": [], "墙线": [], "路口": []}
        ready = list(road_plan(scene, scene, {}, None, issues))
        if reason:
            assert ready == []
            assert [msg[0] for msg in issues] == [r["编号"] for r in selected]
            assert all(reason in msg and "路口" not in msg for msg in issues)
        else:
            assert issues == []
            assert len(survey({"道路": ready})["点位"]) == 22


@pytest.mark.parametrize(
    "coords, expected",
    [
        ([[10, 10], [90, 10]], "范围重叠"),
        ([[30, 10], [55, 10]], "范围重叠"),
        ([[90, 16], [100, 16]], "单点接触"),
        ([[50, 2], [50, 24]], "中心线交叉"),
    ],
)
def test_distinct_relations_preserve_independent_road(coords, expected):
    rows = [road("A", 10), {"编号": "B", "净宽": 6, "坐标": coords}, road("C", 40)]
    blocked = road_conflicts(rows, [])
    assert list(blocked) == ["A", "B"]
    assert all(expected in msg for msg in blocked.values())


def test_withheld_neighbour_and_obstacles_still_count():
    rows = [road("A", 10), road("B", 16), road("C", 40), road("D", 80), road("E", 96)]
    barriers = [("W1", LineString([(10, 7), (80, 7)])), ("B1", box(20, 39, 30, 41))]
    blocked = road_conflicts(rows, [], barriers, zone=box(12, 83, 22, 89))
    assert list(blocked) == ["A", "B", "C", "D"]
    assert "W1" in blocked["A"] and "B1" in blocked["C"]
    assert "与 A 道路边界接触" in blocked["B"]
    assert "重点区" in blocked["D"]


def test_invalid_geometry_isolated_and_partner_order_stable():
    rows = [road("bad", 10, 0), road("D", 10), road("C", 10), road("B", 10)]
    blocked = road_conflicts(rows, [])
    assert "净宽" in blocked["bad"]
    assert "与 C" in blocked["D"]
    assert "与 D" in blocked["C"] and "与 D" in blocked["B"]


def test_report_first_eight_spatial_hits_in_input_order():
    xs = [83, 8, 12, 69, 29, 95, 45, 18, 50, 65, 26, 61]
    barriers = [(f"W{x}", LineString([(x, 2), (x, 19)])) for x in xs]
    for ordered in (barriers, barriers[::-1]):
        reason = road_conflicts([road("A", 10)], [], ordered)["A"]
        expected = [name for name, _ in ordered if name not in {"W8", "W95"}]
        assert reason.split()[-1].split(",") == expected[:8]


@pytest.mark.parametrize(
    "diagonal, delta, pending",
    [
        (False, 10.0000001, True),
        (False, 10.000001, False),
        (True, 10.0000012, True),
        (True, 10.000002, False),
    ],
)
def test_rounded_coordinate_conflict(diagonal, delta, pending):
    if diagonal:
        # The touching sides are offset by 1.2 micrometres along the normal,
        # yet by less than one micrometre per axis. Two sites can round alike.
        rows = []
        for key, d in (("A", -delta / 2), ("B", delta / 2)):
            line = [[20 + (s - d) / sqrt(2), 20 + (s + d) / sqrt(2)] for s in (0, 80)]
            rows.append({"编号": key, "净宽": 10, "坐标": line})
    else:
        rows = [road("A", 10, 10), road("B", 10 + delta, 10)]
    raw = survey({"道路": [{"名称": r["编号"], "中心线_米": r["坐标"], "净宽_米": 10} for r in rows]})
    assert (len(raw["点位"]) < 36) == pending
    for selected in (rows, rows[::-1]):
        blocked = road_conflicts(selected, [])
        assert set(blocked) == ({"A", "B"} if pending else set())
        assert all("坐标精度" in reason for reason in blocked.values())


def test_half_cell_tie_cannot_duplicate_shared_positions():
    delta = 10.000001
    rows = [road("A", 20 - delta / 2, 10), road("B", 20 + delta / 2, 10)]
    assert round(rows[0]["坐标"][0][1] + 5, 6) == round(rows[1]["坐标"][0][1] - 5, 6)
    assert list(road_conflicts(rows, [])) == ["A", "B"]


def test_candidate_limit_still_protects_materialized_runs():
    with pytest.raises(ValueError, match="候选过多"):
        plan_road([(10, 10), (90, 10)], 9.99999999, candidates=True)
    with pytest.raises(ValueError, match="候选过多"):
        plan_road([(0, 0), (1100000, 0)], 10)


def test_dxf_overdense_measured_road_does_not_abort_independent_road(tmp_path):
    doc = ezdxf.new(units=6)
    for y in (7, 13, 37, 43):
        doc.modelspace().add_line((10, y), (90, y), dxfattribs={"layer": "ROAD"})
    path = tmp_path / "near-threshold.dxf"
    doc.saveas(path)
    opts = {"每图单位米": 1}
    scan = scene_workflow(path, opts, "识图", None, None)
    key, accepted = scan["采用编号"]["道路"]
    opts["场景"] = {"核对码": scan["核对码"], "实测净宽_米": {key: 9.99999999, accepted: 6}}
    result = scene_workflow(path, opts, "BL", None, None)
    assert result["数量"] == 11
    assert result["道路"][key]["候选数"] > 100000
    assert not result["道路"][key]["点号列"]
    assert any("同侧过密" in msg for msg in result["待核"])
    assert [msg for msg in result["待核"] if "采用实测净宽" in msg] == [
        f"{accepted} 采用实测净宽 6 米，中心线位置仍需核对"
    ]


@pytest.mark.parametrize("width, mode, count", [(9.99, "交错", 0), (10, "双侧", 18), (10.01, "双侧", 18)])
def test_scale_uncertainty_and_measured_width(width, mode, count):
    scene = {"道路": [road("A", 10, width)], "建筑": [], "墙线": [], "路口": []}
    sheet = {"比例": {"可信度": "估算", "每米像素": 1, "每米像素参考范围": [0.9, 1.1]}}
    issues = []
    assert not list(road_plan(scene, scene, {}, sheet, issues))
    assert "跨越 10 米" in issues[0]
    ready = list(road_plan(scene, scene, {"实测净宽_米": {"A": width}}, sheet, []))
    result = survey({"道路": ready})
    assert result["道路"]["A"]["方式"] == mode
    assert len(result["点位"]) == count
    if not count:
        assert "同侧过密" in result["待核"][0]


def test_dxf_explicit_junction_only_holds_its_own_roads(tmp_path):
    doc = ezdxf.new(units=6)
    add = doc.modelspace().add_line
    for k in (0, 6):
        add((-30, k), (30, k), dxfattribs={"layer": "ROAD"})
        add((k, -30), (k, 30), dxfattribs={"layer": "ROAD"})
        add((100, 100 + k), (180, 100 + k), dxfattribs={"layer": "ROAD"})
    path = tmp_path / "junction.dxf"
    doc.saveas(path)
    opts = {"每图单位米": 1}
    result = scene_workflow(path, opts, "BL", None, None)
    junction = result["场景"]["路口"][0]["来源"]
    assert result["数量"] == 11
    assert all(any(msg.startswith(key + " 涉及路口") for msg in result["待核"]) for key in junction)
    assert not set(junction).intersection(result["采用编号"]["道路"])
    opts["场景"] = {"道路": [junction[0]], "核对码": result["核对码"]}
    with pytest.raises(ValueError, match="涉及路口"):
        scene_workflow(path, opts, "BL", None, None)
