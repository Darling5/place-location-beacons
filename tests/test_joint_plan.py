"""S03 admission uses the full scene while drafting only selected roads."""

import subprocess
import sys
from pathlib import Path

import pytest
from shapely import box

from scripts.joint_plan import batches
from scripts.joint_plan import edge_review


def test_edge_review_rejects_shift_or_ambiguous_pair():
    row = {"编号": "R1", "坐标": [[0, 3], [80, 3]], "净宽": 6,
           "路缘_米": [[0, 0], [80, 0], [80, 6], [0, 6]]}
    assert not edge_review([row])
    assert "R1" in edge_review([{**row, "净宽": 8}])
    assert not edge_review([{**row, "净宽": 8}], ["R1"])
    assert "R1" in edge_review([{**row, "坐标": [[0, 4], [80, 4]]}], ["R1"])
    assert "R1" in edge_review([{**row, "路缘_米": [[0, 0], [80, 0], [0, 6], [1, 6]]}])


def road(name, points, width=6, strong=True):
    return {
        "编号": name,
        "坐标": points,
        "净宽": width,
        "等级": "较强" if strong else "待辨认",
    }


def cross():
    return [road("A", [[110, 33], [170, 33]]), road("B", [[140, 3], [140, 63]])]


def test_admit_isolated_components_in_stable_order():
    rows = cross() + [
        road("C", [[180, 33], [240, 33]], 10),
        road("D", [[210, 3], [210, 28]], 10),
    ]
    scene = {"道路": rows, "路口": [{"来源": ["B", "A"]}]}
    first, second = batches(rows[::-1], scene)
    assert [first["kind"], second["kind"]] == ["cross", "tee"]
    assert [first["roads"], second["roads"]] == [["A", "B"], ["C", "D"]]
    assert [len(first["points"]), len(second["points"])] == [18, 22]
    assert batches(rows[:-1], scene) == [first]
    assert batches([rows[0], rows[2]], scene) == []


def test_hidden_third_road_conflict_and_multiple_junction_claims():
    rows = cross()
    third = road("C", [[115, 3], [115, 63]], strong=False)
    scene = {"道路": [*rows, third]}
    assert not batches(rows, scene)
    assert not batches(scene["道路"], scene, measured={"C"})
    assert not batches(rows, {"道路": rows, "路口": [{"来源": ["A", "B", "C"]}]})
    assert not batches(rows, {"道路": rows, "路口": [{"来源": ["A", "C"]}]})
    assert not batches(rows, {"道路": rows, "路口": [{"来源": ["B", "A"]}] * 2})


def test_prevent_weak_or_scale_uncertain_candidates():
    rows = cross()
    scene = {"道路": rows}
    rows[0]["等级"] = "待辨认"
    assert not batches(rows, scene)
    assert batches(rows, scene, measured=["A"])
    assert not batches(rows, scene, measured=["A"], uncertainty=(1, 0.5, 1.5))
    assert batches(rows, scene, measured=["A", "B"], uncertainty=(1, 0.5, 1.5))


def test_obstacles_and_zone_touch_are_vetoes():
    rows = cross()
    scene = {"道路": rows}
    assert not batches(rows, scene, zone=box(137, 36, 143, 42))
    assert batches(rows, scene, zone=box(200, 200, 240, 240))
    wall = {"坐标": [[120, 36], [130, 36]], "等级": "较强"}
    assert not batches(rows, {**scene, "墙线": [wall]})
    building = {"坐标": [(120, 30), (126, 30), (123, 35)], "等级": "较强"}
    assert not batches(rows, {**scene, "建筑": [building]})


@pytest.mark.parametrize("end", [29.999, 30.001, 33.001])
def test_tee_gap_and_unverified_stub_not_admitted(end):
    rows = cross()
    rows[1]["坐标"][1][1] = end
    assert not batches(rows, {"道路": rows})


def test_no_matching_across_duplicate_selection_or_footprints():
    rows = cross()
    assert not batches(rows + [rows[0]], {"道路": rows})
    assert not batches(rows, {"道路": [*rows, rows[0]]})
    assert not batches(rows, {"道路": [*rows, {**rows[0], "编号": "C"}]})


def test_script_style_imports():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from joint_plan import batches; print(batches([], {}))",
        ],
        cwd=Path(__file__).resolve().parents[1] / "scripts",
        capture_output=True,
        check=True,
    )
    assert result.stdout.strip() == b"[]"


def test_batch_forwards_field_and_selection_constraints():
    rows = cross()
    scene = {"道路": rows}
    (result,) = batches(rows, scene, blocked=[[143, 36]])
    assert [143, 36] not in result["points"]
    assert len(result["points"]) == 18
    region = {"mode": "exclude", "polygon": [[100, 0], [190, 0], [190, 75], [100, 75]]}
    assert batches(rows, scene, regions=[region]) == []
