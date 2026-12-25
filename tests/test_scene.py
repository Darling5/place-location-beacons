"""End-to-end regression cases for the opt-in scene workflow."""

import json
from pathlib import Path
import subprocess
import sys
import ezdxf
import pytest

from scripts.make_scene_demo import generate
from scripts.run import workflow
from scripts.scene_plan import scene_workflow
from scripts.scene_vision import check_vote
from scripts.make_image_demo import generate as images

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def yard(tmp_path_factory):
    p = tmp_path_factory.mktemp("beta")
    generate(p)
    return p


def load(p):
    return json.loads(p.read_text(encoding="utf8"))


def run(path, opts=None, task="识图"):
    return scene_workflow(path, opts or {}, task, None, None)


def test_beta_off_by_default_and_unscaled(yard):
    file = yard / "scene.dxf"
    assert "场景" not in workflow(file, task="识图")
    assert run(file)["坐标单位"] == "图单位"
    with pytest.raises(ValueError, match="比例"):
        run(file, {}, "BL")
    with pytest.raises(ValueError, match="图头"):
        run(file, {"每图单位米": 0.001})
    with pytest.raises(ValueError, match="未知字段"):
        run(file, {"每图单位米": 1, "备注": "fake"})


def test_strong_roads_and_ignored_pipe(yard):
    r = workflow(yard / "scene.dxf", yard / "frame.json", "BL", beta_scene=True)
    assert r["候选统计"] == {"道路": 2, "建筑": 2, "墙线": 1, "楼层": 1, "楼梯": 1, "路口": 0}
    assert r["数量"] == 23 and r["状态"] == "待核"
    assert {v["方式"] for v in r["道路"].values()} == {"交错", "双侧"}
    assert {tuple(p["分图"]) for p in r["点位"]} == {("全景", "")}


def test_indoor_and_stale_review(yard):
    opts = load(yard / "inside.json")
    file = yard / "scene.dxf"
    r = run(file, opts, "BL")
    assert r["数量"] == 8 and all(p["分图"] == ("示例楼", "一层") for p in r["点位"])
    assert any("换层" in item for item in r["待核"])
    opts["场景"]["室内建筑"] = "B998"
    with pytest.raises(ValueError, match="编号"):
        run(file, opts, "BL")
    opts["场景"]["核对码"] = "old"
    with pytest.raises(ValueError, match="核对码"):
        run(file, opts, "BL")


def test_uwb_wall_changes_feasibility(yard, tmp_path):
    opts = load(yard / "tof.json")
    file = yard / "scene.dxf"
    r = run(file, opts, "UWB")
    assert r["数量"] == 3 and r["状态"] == "待核"
    assert len(r["解析输入"]["楼层障碍"]["一层"]) == 3
    doc = ezdxf.readfile(file)
    doc.modelspace().add_line((15, 16), (15, 34), dxfattribs={"layer": "WALL"})
    blocked = tmp_path / "blocked.dxf"
    doc.saveas(blocked)
    with pytest.raises(ValueError, match="可视|覆盖|可用|几何|可行"):
        run(blocked, opts, "UWB")
    opts["规划"]["区域"][0]["楼层"] = "二层"
    with pytest.raises(ValueError, match="楼层"):
        run(file, opts, "UWB")


def test_no_automatic_roads_in_building_or_across_wall(tmp_path, yard):
    doc = ezdxf.readfile(yard / "scene.dxf")
    doc.modelspace().add_line((10, 0), (10, 13), dxfattribs={"layer": "WALL"})
    file = tmp_path / "cuts.dxf"
    doc.saveas(file)
    opts = {"每图单位米": 1}
    r = run(file, opts, "BL")
    assert r["数量"] == 14 and any("相交" in m for m in r["待核"])
    doc.modelspace().add_text("二层平面图", height=1).set_placement((10, 65))
    doc.saveas(file)
    with pytest.raises(ValueError, match="多个楼层"):
        run(file, opts, "BL")


def test_junction_and_rotated_untyped_roads(tmp_path):
    doc = ezdxf.new(units=6)
    for k in (0, 6):
        doc.modelspace().add_line((-30, k), (30, k), dxfattribs={"layer": "ROAD"})
        doc.modelspace().add_line((k, -30), (k, 30), dxfattribs={"layer": "ROAD"})
        doc.modelspace().add_line((100 + k, 100 - k), (130 + k, 130 - k))
    file = tmp_path / "junction.dxf"
    doc.saveas(file)
    opts = {"每图单位米": 1}
    r = run(file, opts)
    assert r["场景"]["路口"][0]["证据"].startswith("十字")
    with pytest.raises(ValueError, match="路口"):
        run(file, opts, "BL")
    key = next(t["编号"] for t in r["场景"]["道路"] if t["等级"] == "待辨认")
    opts["场景"] = {"道路": [key]}
    with pytest.raises(ValueError, match="核对码"):
        run(file, opts, "BL")
    opts["场景"]["核对码"] = r["核对码"]
    assert run(file, opts, "BL")["采用编号"]["道路"] == [key]


def test_image_selection_and_scale_symbol_exclusion(tmp_path):
    images(tmp_path)
    file = tmp_path / "yard.jpg"
    opts = {"OCR": False}
    r = run(file, opts)
    assert r["候选统计"]["道路"] == 1
    with pytest.raises(ValueError, match="候选"):
        run(file, opts, "BL")
    opts["场景"] = {"道路": ["R001"], "核对码": r["核对码"]}
    assert run(file, opts, "BL")["数量"] == 7
    with pytest.raises(ValueError, match="选择一页"):
        run(tmp_path / "two-pages.pdf")


def test_native_raster_boundaries_do_not_guess_roles(yard):
    opts = {**load(yard / "scale.json"), "OCR": False}
    r = run(yard / "floor.png", opts)
    assert r["场景"]["墙线"] and len(r["场景"]["建筑"]) == 2
    assert not r["采用编号"]["道路"] and r["本层"] is None


def test_optional_model_cannot_create_features(yard):
    r = run(yard / "scene.dxf", {"每图单位米": 1})
    votes = {"道路": ["R001"], "墙线": [], "楼层": ["F001"], "楼梯": [], "建筑": []}
    assert check_vote(json.dumps(votes), r)["复核建议"] == votes
    for invalid in (["W001"], ["R999"], ["R001", "R001"], [[3, 4]]):
        with pytest.raises(ValueError):
            check_vote(json.dumps({**votes, "道路": invalid}), r)
    with pytest.raises(ValueError):
        check_vote(json.dumps({**votes, "比例": 42}), r)


def test_cli_output_and_gating(yard, tmp_path):
    proof = tmp_path / "proof.png"
    result = tmp_path / "result.json"
    cmd = [
        sys.executable,
        ROOT / "scripts/run.py",
        yard / "scene.dxf",
        "--beta-scene",
        "--rules",
        yard / "frame.json",
        "--preview",
        proof,
        "--out",
        result,
    ]
    assert subprocess.run(cmd, capture_output=True).returncode == 0
    assert load(result)["内测"] and proof.stat().st_size > 0
    before = proof.read_bytes()
    assert subprocess.run(cmd + ["--vision-dir", tmp_path], capture_output=True).returncode == 2
    assert proof.read_bytes() == before


@pytest.mark.parametrize("caption", ["道路结构图", "道路详图", "道路剖面", "ROAD SECTION", "道路设计说明"])
def test_detail_titles_never_promote_parallel_lines(tmp_path, caption):
    file = tmp_path / "detail.dxf"
    doc = ezdxf.new(units=6)
    m = doc.modelspace()
    for y in (0, 7):
        m.add_line((0, y), (180, y))
    m.add_text(caption, height=1).set_placement((20, 3))
    doc.saveas(file)
    r = run(file, {"每图单位米": 1})
    assert len(r["场景"]["道路"]) == 1
    assert not r["采用编号"]["道路"]
    with pytest.raises(ValueError, match="候选"):
        run(file, {"每图单位米": 1}, "BL")


def test_raster_ocr_roles_are_applied_to_plan(yard, monkeypatch):
    import scripts.scene_detect as sd

    def fake_ocr(rgb):
        for label, x, y in [
            ("道路", 645, 180),
            ("道路", 645, 975),
            ("仓库", 1100, 480),
            ("一层平面图", 60, 34),
            ("楼梯", 430, 608),
        ]:
            yield label, [x - 30, y - 18, x + 30, y + 18], "本机OCR"

    monkeypatch.setattr(sd, "ocr_words", fake_ocr)
    r = run(yard / "floor.pdf", load(yard / "scale.json"), "BL")
    assert r["候选统计"]["道路"] == 2 and r["本层"] == "一层"
    assert r["数量"] == 23 and r["采用编号"]["墙线"] == ["W001"]


def test_recover_only_straight_parts_of_open_curbs():
    from scripts.scene_detect import cad_features

    doc = ezdxf.new()
    doc.layers.add("ROAD")
    m = doc.modelspace()
    for y in (0, 6):
        m.add_lwpolyline([(-4, y-2, .25), (0, y, 0), (50, y, -.4), (100, y+1, 0)],
                         format="xyb", dxfattribs={"layer": "ROAD"})
    m.add_text("ROAD").set_placement((20, 3))
    assert not cad_features(doc, "Model", None).finish()["道路"]
    det = cad_features(doc, "Model", 1)
    road, = det.finish()["道路"]
    assert road["等级"] == "待辨认"
    assert road["净宽"] == 6
    assert road["坐标"] == [[0, 3], [50, 3]]
    assert len(det.background) == 2


@pytest.mark.parametrize("layer,closed", [("BEACON", False), ("ROAD", True), ("PIPE", False)])
def test_ignore_mixed_symbols(layer, closed):
    from scripts.scene_detect import cad_features

    doc = ezdxf.new()
    doc.layers.add(layer)
    for y in (0, 6):
        doc.modelspace().add_lwpolyline([(0, y, 0), (50, y, -.4), (55, y+1, 0)],
                                       format="xyb", close=closed, dxfattribs={"layer": layer})
    assert not cad_features(doc, "Model", 1).finish()["道路"]

def test_cad_height_labels_are_not_floor_plans(tmp_path):
    doc = ezdxf.new(units=0)
    m = doc.modelspace()
    doc.layers.add("建筑高度")
    m.add_text("3F", dxfattribs={"layer": "建筑高度"}).set_placement((1, 2))
    m.add_text("1F H=4.2m").set_placement((3, 4))
    doc.layers.add("ROAD")
    for y in [0, 2e-10, 8]:
        m.add_line((0, y), (90, y), dxfattribs={"layer": "ROAD"})
    path = tmp_path / "heights.dxf"
    doc.saveas(path)
    media = {"include_cad": True}
    r = scene_workflow(path, {}, "识图", None, None, media)
    assert not r["场景"]["楼层"] and media["cad_doc"].units == 0
    assert r["场景"]["道路"] and all(t["净宽"] > 0 for t in r["场景"]["道路"])
    assert any("建筑高度注记" in msg for msg in r["待核"])
    m.add_text("1F 平面图", dxfattribs={"layer": "建筑高度"}).set_placement((2, 5))
    m.add_text("3F PLAN").set_placement((10, 20))
    doc.saveas(path)
    assert len(run(path)["场景"]["楼层"]) == 2
    with pytest.raises(ValueError, match="多个楼层"):
        run(path, {"每图单位米": 1}, "BL")
