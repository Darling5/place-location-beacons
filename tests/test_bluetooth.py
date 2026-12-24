"""All fixtures are synthetic. Run with python -m unittest discover -s tests."""
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from PIL import Image, ImageDraw, ImageChops

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from bluetooth import junction_counts, mounting_rank, road_runs
from render_preview import BLUE, GREEN, PANEL, SWITCH, render, summary


class BluetoothRules(unittest.TestCase):
    def test_width_boundary_and_spacing(self):
        for w in (6, 9.9, 10, 14):
            runs = road_runs((0, 0), (40, 0), w)
            self.assertEqual(len(runs), 2 if w >= 10 else 1)
            self.assertEqual(junction_counts(w), (4,) if w >= 10 else (1, 2))
            for run in runs:
                for a, b in zip(run, run[1:]):
                    self.assertEqual(a[1] == b[1], w >= 10)
                    self.assertLessEqual(math.dist(a, b), 10.00001)
                    self.assertGreaterEqual(math.dist(a, b), 8)
        self.assertEqual(road_runs((0, 0), (0, 20), 10)[0][1], (-5, 10))
        for width in (0, -1, math.nan):
            with self.assertRaises(ValueError):
                junction_counts(width)

    def test_installation_priority(self):
        self.assertEqual([mounting_rank(up, h) for up, h in
                          [(True, 0), (True, 20), (False, 0), (False, 5)]], [1, 2, 3, 4])
        for up, h in [(True, 20.1), (False, 5.1), (False, -1)]:
            with self.assertRaises(ValueError):
                mounting_rank(up, h)
        with self.assertRaises(ValueError):
            mounting_rank(False, 0, equipment=True)
        self.assertEqual(mounting_rank(False, 0, equipment=True, inward=True), 3)


class CommandTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def run_script(self, script, *args, success=True):
        result = subprocess.run([sys.executable, SCRIPTS / script, *args], cwd=self.dir,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result

    def test_config_defaults_and_overrides(self):
        item = {"信标类型": "BL", "区域": ["示例"]}
        config = {"用户已确认": True, "部署模式": "单一", "分区方案": [item]}

        def check(success=True):
            (self.dir / "config.json").write_text(json.dumps(config))
            self.run_script("validate_project_config.py", "--config", "config.json",
                            "--out", "result.json", success=success)
            if success:
                return json.loads((self.dir / "result.json").read_text(encoding="utf-8"))["分区方案"][0]

        self.assertEqual((check()["建议间距下限_米"], check()["最大间距_米"]), (8, 10))
        item["最大间距_米"] = 9
        self.assertEqual(check()["最大间距_米"], 9)
        item["最大间距_米"] = "nan"
        check(False)
        del item["最大间距_米"]
        item["信标类型"] = "UWB"
        check(False)

    def test_both_views(self):
        base = Image.new("RGB", (1515, 300), "white")
        plan = {"信标类型": "BL", "底图类型": "布点分区", "参考图点位": [
            {"编号": 1, "横坐标像素": 100, "纵坐标像素": 100, "换层候选": True},
            {"编号": 2, "横坐标像素": 180, "纵坐标像素": 100}], "示意线": [[1, 2]]}
        clean, numbered = self.dir / "clean.png", self.dir / "ids.png"
        render(base, [plan], clean, numbered)
        self.assertIn("信标总数：2 个", summary([plan])[1])
        self.assertIn("换层候选：1 个，已计入总数", summary([plan])[1])
        with Image.open(clean) as a, Image.open(numbered) as b:
            self.assertEqual(a.size, b.size)
            self.assertEqual(a.size, (1515, 602))
            diff = ImageChops.difference(a, b)
            self.assertIsNotNone(diff.getbbox())
            self.assertIsNone(diff.crop((0, 300, a.width, a.height)).getbbox())
            for x in (100, 180):
                self.assertIsNone(diff.crop((x-5, 95, x+6, 106)).getbbox())
            for color in (BLUE, GREEN, SWITCH, PANEL):
                self.assertIn(bytes.fromhex(color[1:]), a.tobytes())

    def test_single_and_mixed_grid_cli(self):
        image = Image.new("RGB", (500, 240), "white")
        draw = ImageDraw.Draw(image)
        draw.rectangle((20, 20, 200, 200), fill="red")
        draw.rectangle((300, 20, 480, 200), fill="#0099ff")
        image.save(self.dir / "base.png")
        model = dict(cr=0.5, ci=0, tr=0, ti=0)
        (self.dir / "model.json").write_text(json.dumps(dict(model=model, scale=0.5)))
        for kind, color in (("BL", "blue"), ("UWB", "red")):
            self.run_script("plan_reference_mask.py", "--image", "base.png", "--registration",
                            "model.json", "--beacon", kind, "--cad-unit-mm", "1000", "--colors",
                            color, "--out-lisp", kind + ".lsp", "--out-json", kind + ".json",
                            "--preview", kind + ".png", "--allow-mixed-project",
                            *(["--spacing-mm", "30000"] if kind == "UWB" else []))
        self.run_script("merge_beacon_plans.py", "--plan", "BL.json", "--plan", "UWB.json",
                        "--image", "base.png", "--out-json", "mix.json", "--preview", "mix.png",
                        "--numbered", "mix-id.png")
        result = json.loads((self.dir / "mix.json").read_text(encoding="utf-8"))
        self.assertEqual(result["分类型统计"]["BL"]["间距上限_毫米"], 10000)
        self.assertEqual(result["分类型统计"]["UWB"]["间距上限_毫米"], 30000)
        self.assertTrue((self.dir / "mix-id.png").is_file())
