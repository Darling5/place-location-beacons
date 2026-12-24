"""Regression fixtures use only generated drawings and synthetic coordinates."""

import json
from pathlib import Path
import subprocess
import sys

import ezdxf
import pytest

from scripts.cad_inventory import inventory
from scripts.cad_survey import resolve
from scripts.run import workflow

ROOT = Path(__file__).resolve().parents[1]


def example():
    doc = ezdxf.new(units=4)
    b = doc.blocks.new("蓝牙信标", base_point=(1, 1))
    b.add_circle((3, 2), 1)
    m = doc.modelspace()
    for x, y, s, a, l in [
        (10, 10, 1, 90, "设备"),
        (7, 11, 1, 0, "设备"),
        (7.001, 11, 1, 0, "设备"),
        (13, 14, 2, 180, "设备"),
        (1, 1, 1, 0, "图例"),
    ]:
        m.add_blockref("蓝牙信标", (x, y), dxfattribs=dict(xscale=s, yscale=s, rotation=a, layer=l))
    doc.layout().add_blockref("蓝牙信标", (10, 10), dxfattribs={"rotation": 90})
    return doc


def test_transform_and_space(tmp_path):
    source = tmp_path / "99个.dxf"
    example().saveas(source)
    out = workflow(source)
    assert out["统计"] == {"原始": 6, "排除": 1, "待核": 0, "重合多余": 2, "暂计": 3}
    assert out["数量"] is None
    assert {s["空间"]: s["暂计"] for s in out["分项"]} == {"Model": 2, "Layout1": 1}
    assert len([r for r in out["明细"] if r["中心"] == [9, 12, 0]]) == 4
    assert workflow(source) == out
    with pytest.raises(ValueError, match="不能拿现状"):
        workflow(source, task="BL")
    assert workflow(source, task="识图")["数量"] is None


def test_nested_and_array():
    d = ezdxf.new()
    d.blocks.new("BL").add_circle((1, 0), 1)
    wrapper = d.blocks.new("group")
    wrapper.add_blockref("BL", (4, 0))
    d.modelspace().add_blockref("group", (0, 0), dxfattribs={"rotation": 90}).grid((2, 2), (10, 20))
    o = inventory(d)
    assert len({r["句柄"] for r in o["明细"]}) == 4
    assert o["统计"]["暂计"] == 4
    assert min(r["中心"][1] for r in o["明细"]) == pytest.approx(5)


def test_direct_layers_no_text_count_and_no_guess():
    d = ezdxf.new()
    m = d.modelspace()
    m.add_text("UWB", dxfattribs={"layer": "LOC_UWB_BEACON"})
    m.add_circle((0, 0), 2)
    assert inventory(d)["状态"] == "待核"
    for layer in ("LOC_UWB_BEACON", "LOC_BL_BEACON"):
        m.add_circle((1, 2), 1, dxfattribs={"layer": layer})
    assert inventory(d)["统计"]["暂计"] == 2


def test_review_is_bound_to_original(tmp_path):
    d = ezdxf.new()
    m = d.modelspace()
    d.blocks.new("信标").add_circle((0, 0), 1)
    for i in range(10):
        m.add_blockref("信标", (10 * i, 0))
    mark = m.add_blockref("信标", (200, 0), dxfattribs={"xscale": 0.5, "yscale": 0.5})
    m.add_text("蓝牙信标", height=1).set_placement((2, -0.5))
    path = tmp_path / "survey.dxf"
    d.saveas(path)
    o = workflow(path)
    assert o["统计"]["待核"] == 2 and o["数量"] == 9
    rules = tmp_path / "rules.json"
    cfg = {"块名映射": {"信标": "BL"}, "逐点确认": {mark.dxf.handle: "保留"}, "原图SHA256": o["原图SHA256"]}
    rules.write_text(json.dumps(cfg))
    assert workflow(path, rules)["数量"] == 10
    m.add_circle((100, 10), 1)
    d.saveas(path)
    with pytest.raises(ValueError, match="SHA256"):
        workflow(path, rules)


def roads():
    d = ezdxf.new(units=4)
    m = d.modelspace()
    for y, l, x in [
        (0, "R01", 48000),
        (6000, "R01", 48000),
        (20000, "R02", 40000),
        (30000, "R02", 40000),
        (40000, "管道", 90000),
    ]:
        m.add_line((0, y), (x, y), dxfattribs={"layer": l})
    return d


def test_road_catalog_and_measurement(tmp_path):
    source = tmp_path / "roads.dxf"
    roads().saveas(source)
    config = tmp_path / "roads.json"
    data = {
        "空间": "Model",
        "每图单位米": 0.001,
        "道路": [{"名称": "R01", "边线图层": "R01"}, {"名称": "R02", "边线图层": "R02"}],
    }
    config.write_text(json.dumps(data))
    r = workflow(source, config, "BL")
    assert r["数量"] == 17 and r["状态"] == "待核"
    assert [road["方式"] for road in r["道路"].values()] == ["交错", "双侧"]
    assert [a["净宽_米"] for a in r["解析输入"]["道路"]] == [6, 10]
    assert resolve(roads(), data)["道路"][0]["中心线_米"] == [[0, 3], [48, 3]]
    with pytest.raises(ValueError, match="冲突"):
        resolve(roads(), dict(data, 每图单位米=1))
    with pytest.raises(ValueError, match="重复"):
        resolve(roads(), dict(data, 道路=[dict(r) for r in data["道路"] * 2]))
    with pytest.raises(ValueError, match="两条边线"):
        resolve(roads(), dict(data, 道路=[{"名称": "管道", "边线图层": "管道"}]))


def test_u_shape_or_bent_roads_are_not_straight():
    d = roads()
    m = d.modelspace()
    a = m.add_line((0, 0), (5000, 0))
    b = m.add_lwpolyline([(0, 6000), (1000, 6100), (5000, 6000)])
    data = {
        "空间": "Model",
        "每图单位米": 0.001,
        "道路": [{"名称": "支路", "边线句柄": [a.dxf.handle, b.dxf.handle]}],
    }
    with pytest.raises(ValueError, match="折弯"):
        resolve(d, data)


def test_uwb_cad_visibility(tmp_path):
    d = ezdxf.new(units=4)
    m = d.modelspace()
    a = m.add_point((0, 0))
    zone = m.add_lwpolyline([(1000, 0), (2000, 0), (2000, 1000), (1000, 1000)], close=True)
    wall = m.add_line((500, -1000), (500, 2000))
    path = tmp_path / "floor.dxf"
    d.saveas(path)
    cfg = tmp_path / "survey.json"
    data = {
        "空间": "Model",
        "每图单位米": 0.001,
        "操作": "复核",
        "楼梯": [],
        "楼层障碍": {"F": []},
        "区域": [
            {
                "楼层": "F",
                "名称": "Z",
                "定位模式": "TOF",
                "定位维度": 0,
                "卡片高度_米": 1,
                "轮廓句柄": zone.dxf.handle,
                "候选基站": [{"点号": "A", "位置句柄": a.dxf.handle, "安装高度_米": 2.5}],
            }
        ],
    }
    cfg.write_text(json.dumps(data))
    assert workflow(path, cfg, "UWB")["数量"] == 1
    data["楼层障碍"]["F"].append({"墙线句柄": wall.dxf.handle})
    cfg.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="可视"):
        workflow(path, cfg, "UWB")


@pytest.mark.parametrize(
    "payload",
    [
        '{"道路":[],"道路":[]}',
        '{"区域":[],"道路":[]}',
        '{"区域":[]}',
        '{"点位":[],"答复":"通过"}',
        '{"道路":[{"净宽_米":NaN}]}',
    ],
)
def test_bad_input_never_returns_old_result(payload, tmp_path):
    path = tmp_path / "test.json"
    path.write_text(payload, encoding="utf-8")
    out = tmp_path / "old.json"
    out.write_text("99")
    p = subprocess.run([sys.executable, ROOT / "scripts/run.py", path, "--out", out], capture_output=True)
    raw = json.loads(p.stdout)
    assert p.returncode == 2 and raw["状态"] == "未完成"
    assert raw["数量"] is None and raw["结果"] is None and out.read_text() == "99"


def test_stable_surveys():
    for file, qty in [("survey_example.json", 15), ("uwb_example.json", 8)]:
        result = workflow(ROOT / "tests" / file)
        assert result["数量"] == qty and result["状态"] == "待核"
    assert workflow(ROOT / "tests/uwb_example.json")["任务"] == "UWB"
