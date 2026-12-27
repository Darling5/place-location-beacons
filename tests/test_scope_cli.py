import json
from pathlib import Path

import pytest

from scripts import scope_check


def test_sample(capsys):
    src = Path(__file__).resolve().parents[1] / "native" / "sample.json"
    assert scope_check.main([str(src)]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "engine": "rust-wasm-v1",
        "status": ["keep", "excluded", "outside"],
        "edges": [{"center": [[0, 3], [80, 3]], "width": 6}],
    }


@pytest.mark.parametrize(
    "raw",
    [
        '{"points":[]}',
        '{"points":[],"regions":[],"regions":[]}',
        '{"points":[],"regions":[],"extra":1}',
        '{"points":[[true,1]],"regions":[]}',
    ],
)
def test_no_unintentional_full_plan(tmp_path, raw, capsys):
    path = tmp_path / "input.json"
    path.write_text(raw, encoding="utf-8")
    assert scope_check.main([str(path)]) == 2
    assert json.loads(capsys.readouterr().out) == {"error": "invalid_input"}


def test_missing_module(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(scope_check.scope_kernel, "_WASM", tmp_path / "absent.wasm")
    src = Path(__file__).resolve().parents[1] / "native" / "sample.json"
    assert scope_check.main([str(src)]) == 3
    assert json.loads(capsys.readouterr().out) == {"error": "kernel_unavailable"}
