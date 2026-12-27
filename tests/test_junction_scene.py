"""Same source through four combinations of road evidence and placement."""

import ezdxf
import pytest

from scripts import scene_plan


def test_road_evidence_and_junction_solver_are_independent(tmp_path, monkeypatch):
    src = tmp_path / "synthetic.dxf"
    doc = ezdxf.new("R2007", units=6)
    model = doc.modelspace()
    for w, y in ((6, 18), (10, 50)):
        for offset in (-w / 2, w / 2):
            model.add_line((10, y + offset), (90, y + offset), dxfattribs={"layer": "ROAD"})
    for d in (-3, 3):
        model.add_line((110, 33 + d), (170, 33 + d), dxfattribs={"layer": "ROAD"})
        model.add_line((140 + d, 3), (140 + d, 63), dxfattribs={"layer": "ROAD"})
    doc.saveas(src)
    runs = {}
    for edges in (False, True):
        for joints in (False, True):
            with monkeypatch.context() as patch:
                if not edges:
                    patch.setattr(scene_plan, "edge_review", lambda *args: {})
                if not joints:
                    patch.setattr(scene_plan, "junction_batches", lambda *args, **kwargs: [])
                opts = {"每图单位米": 1, "场景": {"路口联合初排": True}}
                result = scene_plan.scene_workflow(src, opts, "BL", None, None)
                runs[edges, joints] = result
                assert result["数量"] == (47 if joints else 29)
                assert all(len(r["路缘_米"]) == 4 for r in result["场景"]["道路"])
                assert len(set(tuple(p["坐标_米"]) for p in result["点位"])) == result["数量"]
                if joints:
                    assert len(result["路口草稿"][0]["corners"]) == 2
                    assert not result["路口草稿"][0]["billable"]
                    assert "暂不计量" in result["答复"]
    for mode in (False, True):
        assert runs[False, mode]["点位"] == runs[True, mode]["点位"]
    assert runs[True, False]["点位"] == runs[True, True]["点位"][:29]


def test_missing_kernel_keeps_only_the_independent_road(tmp_path, monkeypatch):
    def unavailable(*args, **kwargs):
        raise RuntimeError("missing")

    monkeypatch.setattr(scene_plan, "junction_batches", unavailable)
    src = tmp_path / "fallback.dxf"
    doc = ezdxf.new("R2007", units=6)
    for d in (0, 6):
        for a, b in [((-30, d), (30, d)), ((d, -30), (d, 30)), ((100, d), (180, d))]:
            doc.modelspace().add_line(a, b, dxfattribs={"layer": "ROAD"})
    doc.saveas(src)
    opts = {"每图单位米": 1, "场景": {"路口联合初排": True}}
    result = scene_plan.scene_workflow(src, opts, "BL", None, None)
    assert result["数量"] == 11
    assert "路口组件不可用" in str(result["待核"])
    opts["场景"]["路口联合初排"] = "true"
    with pytest.raises(ValueError):
        scene_plan.scene_workflow(src, opts, "BL", None, None)
