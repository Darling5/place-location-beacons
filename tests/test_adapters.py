"""Test the same entry point that local assistants use, including failure paths."""

from pathlib import Path
import json
import subprocess
import sys

from jsonschema import Draft202012Validator
import pytest

from scripts.check_examples import CASES, EXAMPLES, check
from scripts.contracts import validate, InputError, clean
from scripts.run import workflow

ROOT = EXAMPLES.parent


def call(*args):
    p = subprocess.run([sys.executable, ROOT / "scripts/run.py", *args], capture_output=True)
    assert len(p.stdout.splitlines()) == 1, p.stderr
    result = json.loads(p.stdout)
    validate("response", result)
    assert p.returncode == (2 if result["状态"] == "未完成" else 0)
    return result


@pytest.mark.parametrize("name", CASES)
def test_published_examples(name, tmp_path):
    case = EXAMPLES / name
    expected = json.loads((case / "expected.json").read_text(encoding="utf-8"))
    spec = json.loads((ROOT / "schemas/input.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator(spec).validate(json.loads((case / "input.json").read_text(encoding="utf-8")))
    assert check(name) == expected["答复"]
    dest = tmp_path / "计划.json"
    response = call(case / "source.dxf", "--task", CASES[name], "--rules", case / "input.json", "--out", dest)
    document = json.loads(dest.read_text(encoding="utf-8"))
    for k in ["答复", "数量", "任务", "状态"]:
        assert response[k] == expected[k] == document[k]


def test_one_safe_repair(tmp_path):
    src = tmp_path / "input.json"
    raw = '{"道路":[{"名称":"R,]","净宽_米":6,"中心线_米":[[0,0],[48,0]],},],}'
    fence = chr(96) * 3
    src.write_text(fence + "json\n" + raw + "\n" + fence, encoding="utf-8")
    original = src.read_bytes()
    assert call(src)["错误"]["代码"] == "JSON"
    r = call(src, "--repair")
    assert r["数量"] == 7 and len(r["修复记录"]) == 2
    assert "R,]" in json.loads(Path(r["结果"]).read_text(encoding="utf-8"))["道路"]
    assert src.read_bytes() == original
    assert clean('{"K":[,]}', []) == '{"K":[,]}'
    src.write_text('{"道路":[],"道路":[]}', encoding="utf-8")
    assert call(src, "--repair")["错误"]["代码"] == "DUPLICATE"


def test_declared_schema_and_types():
    for schema in (ROOT / "schemas").glob("*.json"):
        Draft202012Validator.check_schema(json.loads(schema.read_text(encoding="utf8")))
    for bad in ["9个", True, -1, 1.2]:
        with pytest.raises(InputError):
            validate(
                "response", {"任务": "BL", "答复": "初排", "状态": "待核", "结果": "tmp.json", "数量": bad}
            )


def test_missing_channel_and_bad_args(tmp_path):
    path = tmp_path / "input.json"
    data = json.loads((EXAMPLES / "05_vtdoa/input.json").read_text(encoding="utf8"))
    del data["区域"][0]["信道"]
    path.write_text(json.dumps(data))
    r = call(EXAMPLES / "05_vtdoa/source.dxf", "--rules", path, "--repair", "--out", tmp_path / "res.json")
    assert r["错误"]["字段"] == "$.区域[0].信道" and r["数量"] is None
    assert call("--task", "虚构")["错误"]["代码"] == "ARGS"


@pytest.mark.parametrize("key", ["越界", "重叠", "同号", "多层"])
def test_mixed_rejects_unsafe_geometry(key, tmp_path):
    folder = EXAMPLES / "06_mixed"
    cfg = json.loads((folder / "input.json").read_text(encoding="utf8"))
    mix = cfg["混合"]
    z = mix["UWB"]["区域"][0]
    if key == "重叠":
        mix["UWB边界_米"][0] = [32, -5]
    elif key == "越界":
        mix["蓝牙边界_米"][1] = [36, -5]
    elif key == "同号":
        z["候选基站"][0]["点号"] = "R01-1-1"
    else:
        mix["BL"]["装置楼层"] = [{"装置": "A", "楼层": 1}]
    rules = tmp_path / "mix.json"
    rules.write_text(json.dumps(cfg))
    with pytest.raises(ValueError, match="越界|重叠|重复点号|多层"):
        workflow(folder / "source.dxf", rules, "混合")


def test_reverse_source_keeps_handles_and_changes_chain():
    case = EXAMPLES / "05_vtdoa"
    result = workflow(case / "source.dxf", case / "reverse.json", "UWB")
    assert result["操作"] == "复核" and result["数量"] == 3
    zone = result["区域"][0]
    assert {s["点号"]: s["同步层级"] for s in zone["基站"]} == {"D3": 0, "D2": 1, "D1": 2}
    assert {(s["起点"], s["终点"]) for s in zone["同步链路"]} == {("D3", "D2"), ("D2", "D1")}
