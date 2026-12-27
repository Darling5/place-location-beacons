"""Synthetic BL tests for floor roles. No camera records or customer drawings."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pytest

from scripts import levels
from scripts.levels import review


def site(name, floor, x, y, kind="室内", asset="A", role=None):
    s = {"点号": name, "类别": kind, "装置": asset, "楼层": floor, "坐标_米": [x, y]}
    if role:
        s["换层"] = role
    return s


def sample():
    floors = [{"装置": "A", "楼层": i} for i in (1, 2, 3)]
    sites = [
        {"点号": "R1", "类别": "道路", "坐标_米": [0, 0]},
        site("A1", 1, 0, 0, "楼梯"),
        site("A2", "2F", 0, 0, "楼梯"),
        site("B2", 2, 20, 0, "楼梯"),
        site("B3", 3, 0, 0, "楼梯"),
    ]
    for i in (1, 2, 3):
        sites.extend(
            [
                site(f"D{i}", i, 20, 20, "出入口"),
                site(f"M{i}", i, 10, 10),
                site(f"Q{i}", i, 2, 3),
                site(f"E{i}", i, 9, 10, "室内出口"),
            ]
        )
    return {
        "装置楼层": floors,
        "点位": sites,
        "楼梯": [{"下口": "A1", "上口": "A2"}, {"下口": "B2", "上口": "B3"}],
    }


def records(result):
    return {p["点号"]: p for p in result["点位"]}


def test_three_floors_exit_and_middle_without_mutation():
    data = sample()
    before = deepcopy(data)
    r = review(data)
    out = records(r)
    assert before == data
    assert out["R1"]["地图"] == "全景"
    assert out["R1"]["角色候选"] is None
    assert [out[k]["角色候选"] for k in ("A1", "A2", "B2", "B3")] == [
        "下口",
        "上口",
        "下口",
        "上口",
    ]
    assert all(x["配对候选"] for x in r["楼梯"])
    assert all(any("双向走测" in s for s in x["待核"]) for x in r["楼梯"])
    assert all(f["出口数"] == 2 for f in r["分层"])
    assert all(not f["待核"] for f in r["分层"])
    for i in (1, 2, 3):
        assert out[f"M{i}"]["角色候选"] == "中部"
        assert any("漏扫恢复" in s for s in out[f"M{i}"]["待核"])
        assert out[f"E{i}"]["角色候选"] is None
    assert not r["自动启用"] and not r["自动计量"]


@pytest.mark.parametrize(
    ("lo", "hi"),
    [
        ("A2", "A1"),
        ("A1", "B3"),
        ("A2", "B2"),
        ("A1", "M2"),
        ("A1", "E2"),
        ("A1", "unknown"),
    ],
)
def test_reject_wrong_layer_stair_or_missing_point(lo, hi):
    data = sample()
    data["楼梯"] = [{"下口": lo, "上口": hi}]
    result = review(data)
    assert result["楼梯"][0]["待核"]
    assert not result["楼梯"][0]["配对候选"]
    assert all(p["角色候选"] not in ("下口", "上口") for p in result["点位"])


def test_crossed_stairs_require_matching_identity_and_unique_endpoints():
    data = sample()
    data["点位"].extend((site("C1", 1, 20, 0, "楼梯"), site("C2", 2, 0, 20, "楼梯")))
    data["楼梯"] = [{"下口": "A1", "上口": "C2"}, {"下口": "C1", "上口": "A2"}]
    ids = {"A1": "east", "A2": "east", "C1": "west", "C2": "west"}
    rejected = review(data, stair_ids=ids)
    assert all("梯号不一致" in p["待核"] for p in rejected["楼梯"])
    data["楼梯"] = [{"下口": "A1", "上口": "A2"}, {"下口": "C1", "上口": "C2"}]
    assert all(p["配对候选"] for p in review(data, stair_ids=ids)["楼梯"])
    data["楼梯"][1]["上口"] = "A2"
    repeated = review(data)
    assert all(not p["配对候选"] for p in repeated["楼梯"])


def test_stair_text_does_not_pair_by_xy_and_panorama_cannot_be_middle():
    data = sample()
    data["楼梯"] = []
    data["点位"][0]["换层"] = "中部"
    out = records(review(data))
    assert all(out[k]["角色候选"] is None for k in ("A1", "A2", "R1"))
    assert any("无有效配对" in s for s in out["A2"]["待核"])


def test_blocked_mismatch_and_wrong_asset():
    data = sample()
    assert not review(data, blocked=["A2"])["楼梯"][0]["配对候选"]
    assert records(review(data, blocked=["M1"]))["M1"]["角色候选"] is None
    data["点位"][1]["换层"] = "上口"
    assert not review(data)["楼梯"][0]["配对候选"]
    data = sample()
    data["装置楼层"].append({"装置": "B", "楼层": 2})
    data["点位"][2]["装置"] = "B"
    assert "楼梯跨装置" in review(data)["楼梯"][0]["待核"]


def test_wrong_floor_missing_first_and_conflicting_names():
    data = sample()
    del data["装置楼层"][0]
    assert "缺一层资料" in review(data)["分层"][0]["待核"]
    data["装置楼层"].append({"装置": "A", "楼层": "二层"})
    with pytest.raises(ValueError):
        review(data)
    data = sample()
    data["点位"][1]["楼层"] = "夹层"
    assert records(review(data))["A1"]["角色候选"] is None


def test_data_only_not_field_acceptance_and_invalid_mount():
    data = sample()
    p = data["点位"][1]
    p.update(
        换层="下口",
        上行无遮挡=True,
        下行无遮挡=True,
        异层有遮挡=True,
        安装备选=[{"朝上": False, "高度_厘米": 0, "朝内": False}],
    )
    assert any("没有合规安装面" in s for s in records(review(data))["A1"]["待核"])
    assert not review(data)["楼梯"][0]["配对候选"]
    p["安装备选"][0]["朝内"] = True
    assert records(review(data))["A1"]["待核"] == []
    assert review(data)["自动启用"] is False


@pytest.mark.parametrize("key", ["上行无遮挡", "下行无遮挡", "异层有遮挡"])
def test_negative_walk_result_differs_from_unknown(key):
    data = sample()
    assert review(data)["楼梯"][0]["配对候选"]
    data["点位"][1][key] = False
    result = review(data)
    assert not result["楼梯"][0]["配对候选"]
    assert records(result)["A1"]["角色候选"] is None
    assert records(result)["A2"]["角色候选"] is None
    assert any("走测未通过" in s for s in result["楼梯"][0]["待核"])
    assert result["楼梯"][1]["配对候选"]


def test_failed_recovery_excludes_only_affected_middle_candidate():
    data = sample()
    next(p for p in data["点位"] if p["点号"] == "M1")["漏扫恢复"] = False
    r = records(review(data))
    assert r["M1"]["角色候选"] is None
    assert "漏扫恢复走测未通过" in r["M1"]["待核"]
    assert r["M2"]["角色候选"] == "中部"


def test_duplicate_coordinates_same_floor_and_no_invented_centre():
    data = sample()
    data["点位"].append(site("DUP", 1, 0, 0, "楼梯"))
    assert "同层同址点位重复" in records(review(data))["A1"]["待核"]
    data = {
        "装置楼层": [{"装置": "A", "楼层": 1}],
        "点位": [
            site(str(i), 1, x, y)
            for i, (x, y) in enumerate(((0, 0), (0, 10), (10, 10), (10, 0)))
        ],
    }
    assert "缺少中部备用点" in review(data)["分层"][0]["待核"]


def test_limits_and_missing_module():
    assert review({})["分层"] == []
    with pytest.raises(ValueError):
        review({"点位": [{}] * 2001})
    with pytest.raises(ValueError):
        review(sample(), blocked=["unknown"])
    with (
        TemporaryDirectory() as d,
        patch.object(levels, "WASM", Path(d) / "missing.wasm"),
        pytest.raises(RuntimeError),
    ):
        review(sample())
