"""End-to-end BL protocol, preview and missing-component recovery."""

import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from scripts import levels
from scripts.plan_bluetooth import survey
from scripts.run import workflow


def input_data():
    floors = [{"装置": "A", "楼层": n} for n in (1, 2)]
    return {
        "装置楼层": floors,
        "点位": [
            {**floor, "点号": f"{prefix}{i}", "类别": kind, "坐标_米": xy}
            for i, floor in enumerate(floors, 1)
            for prefix, kind, xy in (
                ("S", "楼梯", [0, 0]),
                ("M", "室内", [10, 10]),
                ("D", "出入口", [20, 20]),
            )
        ],
        "楼梯": [{"下口": "S1", "上口": "S2"}],
        "底图标定": [
            {"地图": "A", "楼层": n, "原点像素": [20, 500], "每米像素": 10}
            for n in (1, 2)
        ],
        "道路": [{"名称": "R", "中心线_米": [[0, 0], [80, 0]], "净宽_米": 6}],
    }


def test_preview_only_shows_valid_candidate_ids_and_no_double_count():
    data = input_data()
    result = survey(data)
    assert result["初排点数"] == 6 + 11
    assert result["状态"] == "待核"
    assert all("换层" not in site for site in result["点位"])
    assert all("换层" not in site for site in data["点位"])
    assert result["换层复核"]["自动启用"] is False
    assert result["换层复核"]["自动计量"] is False
    assert all(
        [p["换层候选"] for p in view["参考图点位"]] == [True, True, False]
        for view in result["分图预览"]
    )
    data["楼梯"] = [{"下口": "S2", "上口": "S1"}]
    result = survey(data)
    assert not result["换层复核"]["楼梯"][0]["配对候选"]
    assert all(not view["参考图点位"][0]["换层候选"] for view in result["分图预览"])
    assert any("非相邻层" in note for note in result["待核"])


def test_missing_component_keeps_road_and_original_points(tmp_path):
    data = input_data()
    expected = survey(data)
    with patch.object(levels, "WASM", tmp_path / "missing.wasm"):
        result = survey(data)
        road_only = survey({"道路": data["道路"]})
    assert result["状态"] == "待核"
    assert result["道路"] == expected["道路"]
    assert result["点位"] == expected["点位"]
    assert result["换层复核"]["引擎"] is None
    assert any("组件不可用" in msg for msg in result["待核"])
    assert all(not p["换层候选"] for v in result["分图预览"] for p in v["参考图点位"])
    assert "换层复核" not in road_only and road_only["初排点数"] == 11


def test_agent_and_cli_result_match(tmp_path):
    src, out = tmp_path / "sample.json", tmp_path / "result.json"
    src.write_text(json.dumps(input_data(), ensure_ascii=False), encoding="utf8")
    agent = workflow(src, task="BL")
    script = Path(__file__).resolve().parents[1] / "scripts" / "run.py"
    cli = subprocess.run(
        [sys.executable, str(script), str(src), "--task", "BL", "--out", str(out)],
        capture_output=True,
        check=True,
    )
    reply = json.loads(cli.stdout)
    stored = json.loads(out.read_text(encoding="utf8"))
    assert reply["数量"] == agent["数量"] == 17
    assert "含换层候选 4 个" in reply["答复"]
    assert "换层复核" not in reply
    assert agent["换层复核"] == stored["换层复核"]
