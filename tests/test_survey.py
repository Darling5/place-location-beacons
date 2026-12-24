"""No project data. Regression checks for measured plans and output handling."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from scripts.bluetooth import plan_road, road_measurements
from scripts.plan_bluetooth import survey
from scripts.outputs import staging
from scripts.plan_reference_mask import validate_closed_perimeters
from scripts.render_preview import summary


class SurveyTests(unittest.TestCase):
    def test_continuous(self):
        a = plan_road([(0, 0), (24, 0), (48, 0)], 6)
        b = plan_road([(48, 0), (0, 0)], 6)
        self.assertEqual(a["点列"][0], b["点列"][0][::-1])
        self.assertEqual(a["候选数"], 7)
        self.assertFalse(a["待核"])

    def test_cad_seam(self):
        roads = [
            {"名称": "A", "净宽_米": 6, "中心线_米": [[0, 0], [24, 0]]},
            {"名称": "B", "净宽_米": 6, "中心线_米": [[24, 0], [48, 0]]},
        ]
        out = survey({"道路": roads})
        self.assertEqual(out["初排点数"], 7)
        self.assertEqual(out["道路"]["A"]["来源段"], ["A", "B"])

    def test_review_before_counting(self):
        for width in (9.5, 9.9, 9.99):
            q = survey({"道路": [{"名称": "A", "中心线_米": [(0, 0), (60, 0)], "净宽_米": width}]})
            self.assertTrue(q["待核"])
            self.assertEqual(q["初排点数"], 0)
        self.assertEqual(plan_road([(0, 0), (60, 0)], 10)["候选数"], 14)
        self.assertTrue(plan_road([(0, 0), (21, 0)], 12)["待核"])
        self.assertEqual(plan_road([(0, 0), (60, 0)], 9.99, edge_distance=8)["方式"], "交错")

    def test_distance_evidence(self):
        p = {
            "信标类型": "BL",
            "参考图点位": [{"横坐标像素": x, "纵坐标像素": 10, "类别": "道路"} for x in (10, 130)],
            "道路核查距离_米": [9],
            "每米像素": 10,
            "示意线": [[1, 2]],
        }
        self.assertEqual(road_measurements(p), ([12], 0, 1))
        self.assertIn("超限 1", "".join(summary([p])[2]))
        p.pop("每米像素")
        self.assertEqual(road_measurements(p), ([], 1, 0))
        p["参考图点位"][1]["楼层"] = 2
        with self.assertRaises(ValueError):
            road_measurements(p)

    def test_junction_reuse(self):
        corners = [(0, 5), (0, -5), (10, 5), (10, -5)]
        points = [
            {"点号": str(i), "坐标_米": pt, "类别": "路口", "安装备选": [{"朝上": True, "高度_厘米": 0}]}
            for i, pt in enumerate(corners)
        ]
        q = {
            "道路": [{"名称": "R", "中心线_米": [(0, 0), (10, 0)], "净宽_米": 10}],
            "路口": [{"名称": "J", "宽度_米": 10, "点号": ["0", "1", "2", "3"], "拐角_米": list(corners)}],
            "点位": points,
            "底图标定": [{"地图": "全景", "原点像素": [20, 100], "每米像素": 10}],
        }
        out = survey(q)
        self.assertEqual(out["初排点数"], 4)
        self.assertFalse(out["待核"])
        self.assertEqual(road_measurements(out["分图预览"][0])[0], [10, 10])
        q["路口"][0]["拐角_米"][1] = (5, 10)
        self.assertTrue(survey(q)["待核"])

    def test_floors(self):
        data = {
            "装置楼层": [{"装置": "X", "楼层": i} for i in (1, 2)],
            "点位": [
                {
                    "类别": "楼梯",
                    "装置": "X",
                    "楼层": i,
                    "点号": str(i),
                    "坐标_米": [4, 4],
                    "换层": "下口" if i == 1 else "上口",
                    "安装备选": [{"朝上": False, "高度_厘米": 0, "朝内": False}],
                }
                for i in (1, 2)
            ],
            "楼梯": [{"上口": "2", "下口": "1"}],
        }
        out = survey(data)
        self.assertEqual(out["初排点数"], 2)
        self.assertEqual(len(out["分图数量"]), 2)
        self.assertIsNone(out["点位"][0]["建议安装"])
        self.assertIn("中部", "".join(out["待核"]))
        self.assertIn("异层", "".join(out["待核"]))

    def test_touching_cycles(self):
        edges = [(0, 1), (1, 2), (2, 3), (3, 0), (0, 4), (4, 5), (5, 6), (6, 0)]
        with self.assertRaises(SystemExit):
            validate_closed_perimeters(list(range(7)), edges, [0] * 7)

    def test_rollback(self):
        import os

        with TemporaryDirectory() as directory:
            a, b = [Path(directory) / n for n in ("out.json", "out.lsp")]
            for file in (a, b):
                file.write_text("old")
            move = os.replace

            def fail_second(src, dst):
                if dst == b and src.name == "new.lsp":
                    raise OSError("simulated failure")
                move(src, dst)

            with self.assertRaises(OSError), patch("os.replace", fail_second):
                with staging([a, b]) as paths:
                    for f in paths:
                        f.write_text("new")
            self.assertEqual([f.read_text() for f in (a, b)], ["old", "old"])
