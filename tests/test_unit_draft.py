"""An unscaled file can supply references without creating a measured plan."""

import json
from pathlib import Path
import subprocess
import sys

import ezdxf
import pytest

from scripts.run import workflow
from scripts.unit_draft import references


def test_unit_only_scene_returns_reference_endpoints_and_no_quantity(tmp_path):
    src = tmp_path / "unknown.dxf"
    doc = ezdxf.new("R2007", units=0)
    for y in (0, 6):
        doc.modelspace().add_line((0, y), (80, y), dxfattribs={"layer": "ROAD"})
    doc.saveas(src)
    rules, dst, png = [tmp_path / name for name in ("rules.json", "result.json", "proof.png")]
    rules.write_text('{"场景":{"图单位草稿":true}}', encoding="utf8")
    report = workflow(src, rules, "BL", beta_scene=True)
    assert report["数量"] is None and report["自动计量"] is False
    assert [r["坐标"] for r in report["图单位草稿"]] == [[0, 0], [80, 0], [0, 6], [80, 6]]
    program = Path(__file__).resolve().parents[1] / "scripts" / "run.py"
    run = subprocess.run(
        [sys.executable, program, src, "--task", "BL", "--beta-scene", "--rules",
         rules, "--out", dst, "--preview", png], capture_output=True, timeout=45,
    )
    assert run.returncode == 0, (run.stdout, run.stderr)
    assert json.loads(run.stdout)["数量"] is None
    assert json.loads(dst.read_text(encoding="utf8"))["图单位草稿"] == report["图单位草稿"]
    assert png.read_bytes().startswith(b"\x89PNG")
    with pytest.raises(ValueError):
        workflow(src, rules, "UWB", beta_scene=True)


def test_no_guessing_from_weak_geometry_or_mixed_floors():
    edges = [[0, 0], [80, 0], [0, 6], [80, 6]]
    row = {"编号": "R1", "等级": "较强", "路缘_图单位": edges}
    assert not references([{**row, "等级": "待辨认"}], {})[0]
    assert not references([row], {"楼层": [{"楼层": 1}, {"楼层": 2}]})[0]
    assert len(references([row, row], {})[0]) == 4
