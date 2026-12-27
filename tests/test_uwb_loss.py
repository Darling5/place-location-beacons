"""PB19. A loss can leave enough stations but a degenerate localization triangle."""

import json
from pathlib import Path

import pytest

from scripts import plan_uwb, uwb_kernel


def test_remove_each_selected_station_matches_independent_replans():
    stations = [
        {
            "点号": str(i),
            "坐标_米": [x, y, 2.5],
            "安装面": "非金属面",
            "设备高度_米": 0,
            "露天": True,
        }
        for i, (x, y) in enumerate([(0, 0), (5, 0), (10, 0), (5, 8)])
    ]
    zone = {
        "楼层": "F",
        "名称": "X",
        "定位模式": "TOF",
        "定位维度": 2,
        "候选基站": stations,
        "检查点_米": [[0, 2, 1.4], [4, 3, 1.4]],
    }
    data = {"操作": "复核", "楼梯": [], "楼层障碍": {"F": []}, "区域": [zone]}
    out = plan_uwb.plan(data)["区域"][0]
    losses = out["单站失效几何复核"]
    assert [r["缺有效几何组合的检查点数"] for r in losses] == [0, 0, 0, 2]
    for row in losses:
        zone["候选基站"] = [s for s in stations if s["点号"] != row["失效站"]]
        if row["缺有效几何组合的检查点数"]:
            with pytest.raises(ValueError, match="几何条件"):
                plan_uwb.plan(data)
        else:
            assert plan_uwb.plan(data)["区域"][0]["采样点数"] == 2


def test_opt_in_all_modes_and_independent_scalar_audit(monkeypatch):
    data = json.loads(
        Path(__file__).with_name("uwb_example.json").read_text(encoding="utf-8")
    )
    original = plan_uwb.plan(data)
    for zone in data["区域"]:
        zone["视线内核复核"] = True
    trial = plan_uwb.plan(data)
    for output in trial["区域"]:
        report = output.pop("视线复核")
        assert report["视线数"] == report["一致数"] > 0
        assert report["差异数"] == report["回退批次"] == 0
        assert len(output["单站失效几何复核"]) == len(output["基站"])
    assert original == trial

    def unavailable(*_):
        raise RuntimeError("component missing")

    monkeypatch.setattr(uwb_kernel, "_run", unavailable)
    fallback = plan_uwb.plan(data)
    for output in fallback["区域"]:
        assert output.pop("视线复核")["回退批次"] > 0
    assert original == fallback
    data["操作"] = "复核"
    for zone, output in zip(data["区域"], original["区域"], strict=True):
        chosen = {s["点号"] for s in output["基站"]}
        zone["候选基站"] = [s for s in zone["候选基站"] if s["点号"] in chosen]
    verified = plan_uwb.plan(data)
    for a, b in zip(verified["区域"], original["区域"], strict=True):
        assert "视线复核" not in a
        assert a["单站失效几何复核"] == b["单站失效几何复核"]
    data["区域"][0]["视线内核复核"] = "true"
    with pytest.raises(ValueError, match="视线内核复核"):
        plan_uwb.plan(data)
