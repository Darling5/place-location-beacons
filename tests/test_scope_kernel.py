"""S02 contract checks run against a real, locally built Wasm module."""

import math
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts import scope_kernel
from scripts.scope_kernel import check_edges, classify


def area(x1, x2, mode="include"):
    return {"mode": mode, "polygon": [[x1, 0], [x2, 0], [x2, 6], [x1, 6]]}


class ScopeKernelTests(unittest.TestCase):
    def test_road_with_both_boundaries(self):
        points = [[8 * i, 6 * (i % 2)] for i in range(11)]
        middle, avoid, all_ = (
            area(16, 64),
            area(40, 48, "exclude"),
            area(0, 80, "exclude"),
        )
        cases = (
            ([], list(range(11))),
            ([middle], [2, 3, 4, 5, 6, 7, 8]),
            ([middle, avoid], [2, 3, 4, 7, 8]),
            ([middle, all_], []),
        )
        for regions, expected in cases:
            statuses = classify(points, regions)
            self.assertEqual(
                [i for i, v in enumerate(statuses) if v == "keep"], expected
            )
        self.assertEqual(classify([], []), [])
        self.assertEqual(classify([], [middle]), [])
        self.assertEqual(classify(points, [all_]), ["excluded"] * 11)

    def test_order_union_and_exclusions(self):
        pts = [(1, 5), (2, 4), (3, 3), (4, 2), (5, 1), (6, 0), (7, 0)]
        cases = [area(1, 2), area(2, 3), area(5, 5.5), area(3, 4, "exclude")]
        expected = [
            "keep",
            "keep",
            "excluded",
            "excluded",
            "keep",
            "outside",
            "outside",
        ]
        for regions in (cases, list(reversed(cases))):
            self.assertEqual(classify(pts, regions), expected)

    def test_concave_and_explicit_closure(self):
        poly = [[-3, -3], [3, -3], [3, 3], [0, 0], [-3, 3]]
        pts = [(0, 1), (0, -1), (0, 0), (2, 2), (-3, 2), (0, 3), (3, 3)]
        expected = ["outside", "keep", "keep", "keep", "keep", "outside", "keep"]
        for polygon in (poly, list(reversed(poly)), poly + [poly[0]]):
            self.assertEqual(
                classify(pts, [{"mode": "include", "polygon": polygon}]), expected
            )

    def test_quantization_and_large_cross_product(self):
        pts = [(1.0000004, 0), (1.0000006, 0), (-1.0000004, 0), (-1.0000006, 0)]
        self.assertEqual(classify(pts, [area(-1, 1)]), ["keep", "outside"] * 2)
        triangle = [[-1e7, -1e7], [1e7, 1e7], [1e7, -1e7]]
        self.assertEqual(
            classify(
                [(1, 1), (1, 1.000001), (1, 0.999999)],
                [{"mode": "exclude", "polygon": triangle}],
            ),
            ["excluded", "keep", "excluded"],
        )

    def test_geometry_rejected_even_with_no_points(self):
        for polygon in (
            [[0, 0], [3, 0], [0, 2], [1, -2]],  # self-intersection
            [[0, 0], [3, 0], [1, 0], [1, 2]],  # backtracking
            [[0, 0], [3, 0], [2, 2], [2, 0], [1, 1]],  # nonadjacent contact
            [[0, 0], [1, 1], [2, 2]],  # collinear
            [[0, 0], [1, 0], [1, 0.0000001], [0, 2]],  # collapsed edge
            [[0, 0], [2, 2], [3, 1], [0, 0], [0, 0]],
        ):
            with self.subTest(polygon=polygon), self.assertRaises(ValueError):
                classify([], [{"mode": "include", "polygon": polygon}])

    def test_invalid_values_and_limits(self):
        for bad in (math.nan, math.inf, -math.inf, True, "2", None, 10**400, 1e7 + 1):
            with self.assertRaises(ValueError):
                classify([[0, bad]], [])
            with self.assertRaises(ValueError):
                classify([], [area(0, bad)])
        for pts, regions in (
            (None, []),
            ([(1,)], []),
            ([], {}),
            ([], [None]),
            ([], [{"mode": "keep"}]),
            ([], [{"mode": "include", "polygon": []}]),
            ([], [area(0, 10)] * 65),
            ([(0, 0)] * 50_001, []),
            ([(0, 0)] * 50_000, [area(0, 10)] * 21),
        ):
            with self.assertRaises(ValueError):
                classify(pts, regions)

    def test_large_batch_and_vertex_limit(self):
        def circle(n):
            return {
                "mode": "include",
                "polygon": [
                    [math.cos(i * math.tau / n), math.sin(i * math.tau / n)]
                    for i in range(n)
                ],
            }

        self.assertEqual(classify([(0, 0)] * 50_000, [circle(80)]), ["keep"] * 50_000)
        self.assertEqual(classify([[0, 0]], [circle(256)] * 4), ["keep"])
        for bad in ([circle(257)], [circle(256)] * 4 + [circle(3)]):
            with self.assertRaises(ValueError):
                classify([], bad)

    def test_missing_corrupt_wrong_abi_and_stalled_component_fail_closed(self):
        import wasmtime

        self.assertEqual(classify([(1, 2)], [area(0, 3)]), ["keep"])
        with TemporaryDirectory() as folder:
            artifact = Path(folder) / "missing.wasm"
            with patch.object(scope_kernel, "_WASM", artifact):
                with self.assertRaises(RuntimeError):
                    classify([(1, 2)], [area(0, 3)])
                for raw in (
                    b"broken",
                    wasmtime.wat2wasm(
                        '(module (func (export "scope_abi") (result i32) i32.const 9))'
                    ),
                    wasmtime.wat2wasm(
                        '(module (func (export "scope_abi") (result i32) (loop br 0) unreachable))'
                    ),
                ):
                    artifact.write_bytes(raw)
                    with self.assertRaises(RuntimeError):
                        classify([(1, 2)], [area(0, 3)])
        self.assertEqual(classify([(1, 2)], [area(0, 3)]), ["keep"])

    def test_concurrent_requests_do_not_share_memory(self):
        def invoke(i):
            return classify([[i, 1]] * (i + 1), [area(0, 23)])

        with ThreadPoolExecutor(max_workers=6) as workers:
            for i, result in enumerate(workers.map(invoke, range(48))):
                self.assertEqual(result, ["keep" if i <= 23 else "outside"] * (i + 1))


class EdgeCheckTests(unittest.TestCase):
    def test_rotation_and_translation_do_not_move_metric_thresholds(self):
        def rotated(degrees, width, shift):
            s, c = math.sin(math.radians(degrees)), math.cos(math.radians(degrees))

            def xy(x, y):
                return 9e6 + x * c - y * s, -9e6 + x * s + y * c

            return [xy(0, 0), xy(80, 0), xy(shift, width), xy(80 + shift, width)]

        for width, shift, expected in (
            (2.399999, 0, None),
            (2.4, 0, 2.4),
            (9.99, 0, 9.99),
            (10, 0, 10),
            (10.01, 0, 10.01),
            (35, 0, 35),
            (35.000001, 0, None),
            (6, 32, 6),
            (6, 32.000001, None),
        ):
            pairs = [rotated(i / 10, width, shift) for i in range(1800)]
            rows = check_edges(pairs)
            self.assertEqual([r and r["width"] for r in rows], [expected] * len(pairs))

    def test_width_near_threshold_and_reversed_direction(self):
        widths = (9.99, 10, 10.01)
        pairs = [[[0, 0], [80, 0], [80, w], [0, w]] for w in widths]
        for pair, result, w in zip(pairs, check_edges(pairs), widths):
            self.assertEqual(result, {"center": [[0, w / 2], [80, w / 2]], "width": w})
            reverse = list(reversed(pair[:2])) + pair[2:]
            self.assertEqual(
                check_edges([reverse])[0]["center"], list(reversed(result["center"]))
            )

    def test_partial_overlap_and_diagonal(self):
        pairs = [
            [(0, 0), (80, 0), (10, 6), (90, 6)],
            [(0, 0), (60, 80), (-8, 6), (52, 86)],
            [(4, 50), (4, 0), (10, -2), (10, 48)],
        ]
        expected = [
            {"center": [[10, 3], [80, 3]], "width": 6},
            {"center": [[-4, 3], [56, 83]], "width": 10},
            {"center": [[7, 48], [7, 0]], "width": 6},
        ]
        for row, ref in zip(check_edges(pairs), expected, strict=True):
            self.assertEqual(row["width"], ref["width"])
            for p, q in zip(row["center"], ref["center"], strict=True):
                self.assertLessEqual(math.dist(p, q), 1e-10)

    def test_evidence_too_weak(self):
        cases = [
            [(0, 0), (80, 0), (81, 6), (161, 6)],  # disjoint
            [(0, 0), (80, 0), (0, 6), (80, 7)],  # skew
            [(0, 0), (80, 0), (0, 6), (80, -6)],  # crossing
            [(0, 0), (7, 0), (0, 3), (7, 3)],  # too short
            [(0, 0), (80, 0), (36, 6), (116, 6)],  # too little overlap
            [(0, 0), (80, 0), (0, 2.39), (80, 2.39)],
            [(0, 0), (80, 0), (0, 35.01), (80, 35.01)],
            [(0, 0), (80, 0), (2, 6), (2, 6)],
        ]
        self.assertEqual(check_edges(cases), [None] * len(cases))
        self.assertEqual(check_edges([]), [])
        for bad in (
            None,
            [[]],
            [[(0, 0)] * 3 + [(0, math.inf)]],
            [[(0, 0)] * 4] * 10_001,
        ):
            with self.assertRaises(ValueError):
                check_edges(bad)

    def test_compare_existing_metric_projection(self):
        from scripts.scene_detect import pair_edges

        pairs = [
            [[0, 0], [80, 0], [shift, w], [80 + shift, w + skew]]
            for shift in (0, 30, 35)
            for w in (2.39, 2.4, 9.99, 10, 10.01, 35)
            for skew in (0, 0.02, 0.5)
        ]
        for pair, result in zip(pairs, check_edges(pairs)):
            reference = list(pair_edges([(pair[:2], "a"), (pair[2:], "b")], True))
            expected = (
                {"center": reference[0][0], "width": reference[0][1]}
                if reference
                else None
            )
            self.assertEqual(bool(result), bool(expected), pair)
            if expected:
                self.assertAlmostEqual(result["width"], expected["width"], delta=5e-8)
                for p, q in zip(result["center"], expected["center"], strict=True):
                    self.assertLessEqual(math.dist(p, q), 8e-8)
