"""Keep explicit in-process CAD injection out of file-dispatched tasks and JSON options."""

import ezdxf
import pytest

from scripts import scene_plan


def test_scene_per_call_cad_opener_is_keyword_only(tmp_path, monkeypatch):
    path = tmp_path / "source.dxf"
    doc = ezdxf.new(units=0)
    doc.layers.add("ROAD")
    for y in (0, 6):
        doc.modelspace().add_line((0, y), (65, y), dxfattribs={"layer": "ROAD"})
    doc.saveas(path)
    settings = {"每图单位米": 1}
    standard = scene_plan.scene_workflow(path, settings, "识图", None, None)
    decoded, warnings = scene_plan.open_drawing(path)
    original = scene_plan.open_drawing
    calls = []

    def read(file):
        calls.append(file)
        return decoded, warnings

    output = {"include_cad": True}
    repeated = scene_plan.scene_workflow(
        path, settings, "识图", None, None, output, cad_opener=read
    )
    assert output["cad_doc"] is decoded and repeated == standard
    assert calls == [path] and scene_plan.open_drawing is original
    with pytest.raises(TypeError):
        scene_plan.scene_workflow(path, settings, "识图", None, None, output, read)
    monkeypatch.setattr(scene_plan, "open_drawing", read)
    scene_plan.scene_workflow(path, settings, "识图", None, None)
    assert calls == [path, path]
