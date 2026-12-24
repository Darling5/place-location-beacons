"""Regression tests. Run python -m unittest discover -s tests.
Only synthetic data. These tests intentionally expose problems in revision 9d0f44c.
"""

import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from bluetooth import road_runs
from render_preview import summary


class LayoutRegression(unittest.TestCase):
    def grid(self, rectangles):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            im = Image.new("RGB", (400, 400), "white")
            draw = ImageDraw.Draw(im)
            for box, colour in rectangles:
                draw.rectangle(box, fill=colour)
            im.save(base / "in.png")
            model = dict(cr=100, ci=0, tr=0, ti=0)
            (base / "reg.json").write_text(json.dumps(dict(model=model, scale=100)), encoding="utf-8")
            result = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts/plan_reference_mask.py"),
                    "--image",
                    "in.png",
                    "--registration",
                    "reg.json",
                    "--beacon",
                    "BL",
                    "--cad-unit-mm",
                    "1",
                    "--spacing-mm",
                    "10000",
                    "--colors",
                    "red",
                    "--out-lisp",
                    "out.lsp",
                    "--out-json",
                    "out.json",
                    "--preview",
                    "out.png",
                ],
                cwd=folder,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
            )
            if result.returncode:
                self.assertFalse((base / "out.lsp").exists(), "A failed run published LISP")
                self.assertFalse((base / "out.json").exists(), "A failed run published JSON")
                self.assertNotIn("Traceback", result.stderr, result.stderr)
                return None
            self.assertTrue((base / "out.png").is_file())
            return json.loads((base / "out.json").read_text(encoding="utf-8"))

    def test_control(self):
        q = self.grid([((50, 50, 99, 99), "red")])
        self.assertIsNotNone(q)
        self.assertGreater(q["信标总数"], 0)

    def test_corner_only(self):
        q = self.grid([((330, 340, 379, 389), "red")])
        if q is not None:
            self.assertGreater(q["信标总数"], 0)

    def test_two_areas(self):
        boxes = [(50, 50, 99, 99), (330, 340, 379, 389)]
        q = self.grid([(box, "red") for box in boxes])
        if q is None:
            return
        pts = [(p["横坐标像素"], p["纵坐标像素"]) for p in q["参考图点位"]]
        self.assertTrue(pts)
        for l, t, r, b in boxes:
            for x in range(l, r + 1):
                for y in range(t, b + 1):
                    self.assertLessEqual(min(math.dist((x, y), p) for p in pts), 100 / math.sqrt(2) * 1.005)

    def test_excluded_symbol(self):
        q = self.grid([((40, 40, 199, 199), "red"), ((208, 35, 255, 209), (0, 128, 255))])
        if q is None:
            return
        for p in q["参考图点位"]:
            x, y = p["横坐标像素"], p["纵坐标像素"]
            self.assertGreaterEqual(math.hypot(max(208 - x, 0, x - 255), max(35 - y, 0, y - 209)), 12)

    def test_u_shape(self):
        q = self.grid([((40, 40, 239, 239), "red"), ((130, 35, 140, 225), (0, 128, 255))])
        if q is None:
            return
        graph = {i: set() for i in range(1, q["信标总数"] + 1)}
        for i, j in q["连线"]:
            graph[i].add(j)
            graph[j].add(i)
        self.assertTrue(graph)
        stack = [1]
        while stack:
            stack.extend(graph.pop(stack.pop(), ()))
        self.assertFalse(len(graph), "One continuous U-shaped target is split into disconnected graphs")

    def test_width_threshold(self):
        for width in (6, 9.9, 9.99, 10, 12):
            runs = road_runs((0, 0), (60, 0), width)
            self.assertEqual(len(runs), 2 if width >= 10 else 1)
            for run in runs:
                for p, q in zip(run, run[1:]):
                    self.assertEqual(p[1] == q[1], width >= 10)
                    self.assertLessEqual(math.dist(p, q), 10.000001)

    def test_no_road_claim_for_indoor_plan(self):
        p = {"信标类型": "BL", "参考图点位": [{"编号": 1, "类别": "室内"}]}
        self.assertNotIn("宽路双侧", "".join(summary([p])[0]))


if __name__ == "__main__":
    unittest.main()
