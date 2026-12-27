"""PB08 per-segment truth set. One isolated, labelled case per drawing."""

import math

import ezdxf
import pytest

from scripts import curb_candidates, scene_detect, scene_plan
from scripts.joint_plan import batches, edge_review
from scripts.road_conflicts import road_conflicts

ANGLES = (0, 17, 45, 90, 113, 166, 219, 301)
AUTO = ("narrow", "wide", "staggered", "both_fragmented", "one_fragmented", "polyline")
PENDING = ("taper", "threshold", "arc", "ambiguous")
NEGATIVE = (
    "pipe",
    "conduit",
    "building",
    "mixed",
    "different_z",
    "pinched",
    "branches",
    "gap",
    "shifted_arc",
)


def case(kind, angle=0):
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    doc = ezdxf.new("R2007", units=6)
    m = doc.modelspace()
    layer = {
        "pipe": "ROAD_PIPE",
        "conduit": "道路_管沟",
        "building": "BUILDING",
        "mixed": "ROAD-BUILDING",
    }.get(kind, "ROAD")
    doc.layers.add(layer)
    at = {"layer": layer}

    def xy(x, y, z=0):
        return (480 + c * x - s * y, 710 + s * x + c * y, z)

    def line(a, b):
        m.add_line(a, b, dxfattribs=at)

    width = 10 if kind == "wide" else 6
    if kind in ("arc", "shifted_arc"):
        for r in (30, 36):
            origin = xy(int(kind == "shifted_arc" and r == 36), 0)
            m.add_arc(origin, r, angle - 40, angle + 35, dxfattribs=at)
    elif kind in ("taper", "threshold", "pinched"):
        left, right = {
            "taper": (7, 11),
            "threshold": (9.999, 10.001),
            "pinched": (2, 8),
        }[kind]
        line(xy(0, 0), xy(80, 0))
        line(xy(0, left), xy(80, right))
        m.add_text("ROAD").set_placement(xy(40, 4))
    elif kind == "branches":
        line(xy(0, 0), xy(80, 0))
        line(xy(20, 8), xy(20, 40))
    elif kind == "ambiguous":
        for y in (0, 6, 12):
            line(xy(0, y), xy(80, y))
    else:
        for y in (0, width):
            if (
                kind in ("both_fragmented", "gap")
                or kind == "one_fragmented"
                and y == 0
            ):
                for i in range(16):
                    start = i * 5 + (0 if not i else 1.2 if kind == "gap" else 0.08)
                    a, b = xy(start, y), xy(5 * i + 5, y)
                    line(b, a) if i % 2 else line(a, b)
            elif kind == "polyline":
                m.add_lwpolyline([xy(i * 5, y)[:2] for i in range(17)], dxfattribs=at)
            else:
                z = 4 if y and kind == "different_z" else 0
                a = xy(0, y, z)
                b = xy(80 + (10 if y and kind == "staggered" else 0), y, z)
                line(b, a) if y else line(a, b)
    return doc, [xy(0, width / 2)[:2], xy(80, width / 2)[:2]], width


def matches(row, expected, width):
    pts = row["坐标"]
    return (
        len(pts) == 2
        and abs(row["净宽"] - width) <= 1e-6
        and min(
            max(math.dist(a, b) for a, b in zip(seq, expected))
            for seq in (pts, pts[::-1])
        )
        <= 1e-6
    )


def benchmark(reader=scene_detect.cad_features):
    tp = fp = fn = pending = 0
    for name in (*AUTO, *PENDING, *NEGATIVE):
        for angle in ANGLES:
            doc, expected, width = case(name, angle)
            rows = reader(doc, "Model", 1).finish()["道路"]
            strong = [r for r in rows if r["等级"] == "较强"]
            hit = name in AUTO and any(matches(row, expected, width) for row in strong)
            tp += int(hit)
            fn += int(name in AUTO and not hit)
            fp += len(strong) - int(hit)
            pending += int(
                name in PENDING and len(rows) == 1 and bool(rows[0].get("路缘待核"))
            )
    return tp, fp, fn, pending


def test_segment_precision_and_recall():
    assert benchmark() == (len(AUTO) * len(ANGLES), 0, 0, len(PENDING) * len(ANGLES))


@pytest.mark.parametrize("kind", PENDING)
def test_held_even_with_width_and_explicit_selection(kind, tmp_path):
    doc, _, _ = case(kind)
    path = tmp_path / "review.dxf"
    doc.saveas(path)
    result = scene_plan.scene_workflow(path, {"每图单位米": 1}, "识图", None, None)
    scene = result["场景"]
    (row,) = scene["道路"]
    assert row["等级"] == "待辨认" and row["净宽"] > 0 and row["路缘待核"]
    if kind == "arc":
        assert len(row["坐标"]) > 2 and all(
            abs(math.dist(p, (480, 710)) - 33) < 1e-6 for p in row["坐标"]
        )
    elif kind in ("taper", "threshold"):
        lo, hi = row["变化净宽_米"]
        assert lo < 10 <= hi
    key = row["编号"]
    assert key in edge_review([row], {key})
    assert key in road_conflicts([row], (), measured={key})
    assert not batches([row], scene, measured={key})
    for joints in (False, True):
        opts = {
            "每图单位米": 1,
            "场景": {
                "路口联合初排": joints,
                "道路": [key],
                "核对码": result["核对码"],
                "实测净宽_米": {key: 8},
            },
        }
        with pytest.raises(ValueError, match="未得到可用道路"):
            scene_plan.scene_workflow(path, opts, "BL", None, None)


@pytest.mark.parametrize("kind", NEGATIVE)
def test_negative_geometry_has_no_road(kind):
    doc, _, _ = case(kind)
    assert not scene_detect.cad_features(doc, "Model", 1).finish()["道路"]


def test_gaps_preserve_all_sources_and_cannot_cross_layers():
    doc, _, _ = case("both_fragmented", 37)
    (row,) = scene_detect.cad_features(doc, "Model", 1).finish()["道路"]
    assert row["断线间隙合计_米"] == 2.4 and len(row["来源"]) == 32
    assert not edge_review([row])
    for e in list(doc.modelspace())[16:]:
        e.dxf.layer = "CURB"
    assert not scene_detect.cad_features(doc, "Model", 1).finish()["道路"]


def test_no_advanced_recovery_without_component(monkeypatch):
    def broken(*_):
        raise RuntimeError

    monkeypatch.setattr(curb_candidates, "_check", broken)
    for kind in ("threshold", "both_fragmented", "arc", "narrow", "ambiguous"):
        doc, _, _ = case(kind)
        det = scene_detect.cad_features(doc, "Model", 1)
        assert len(det.finish()["道路"]) == int(kind == "narrow")
        assert "组件不可用" in str(det.notes)


def test_respects_unscaled_and_wall_evidence():
    doc, _, _ = case("one_fragmented")
    assert not scene_detect.cad_features(doc, "Model", None).finish()["道路"]
    doc.modelspace().add_lwpolyline(
        [(475, 700), (565, 700), (565, 730), (475, 730)],
        close=True,
        dxfattribs={"layer": "BUILDING"},
    )
    assert not scene_detect.cad_features(doc, "Model", 1).finish()["道路"]


@pytest.mark.parametrize(
    "kind", ("narrow", "wide", "both_fragmented", "arc", "threshold")
)
def test_large_projected_origins(kind):
    x, y = 39_000_000, -11_000_000
    doc, expected, width = case(kind, 21)
    for entity in doc.modelspace():
        entity.translate(x, y, 0)
    (row,) = scene_detect.cad_features(doc, "Model", 1).finish()["道路"]
    if kind in AUTO:
        assert row["等级"] == "较强"
        assert matches(row, [(x + u, y + v) for u, v in expected], width)
        assert not edge_review([row])
    else:
        assert row["路缘待核"] and row["等级"] == "待辨认"
        assert row["编号"] in edge_review([row], {row["编号"]})


def test_do_not_bridge_turn_or_ambiguous_tee():
    doc, _, _ = case("one_fragmented")
    m = doc.modelspace()
    # Perpendicular endpoint at the seam prevents both possible joins.
    m.add_line((520, 710), (520, 714), dxfattribs={"layer": "ROAD"})
    assert not scene_detect.cad_features(doc, "Model", 1).finish()["道路"]


def test_scope_only_holds_affected_street(tmp_path):
    doc, _, _ = case("threshold")
    for y in (800, 806):
        doc.modelspace().add_line((480, y), (560, y), dxfattribs={"layer": "ROAD"})
    src = tmp_path / "mixed.dxf"
    doc.saveas(src)
    opts = {"每图单位米": 1}
    scene = scene_plan.scene_workflow(src, opts.copy(), "识图", None, None)
    assert scene["候选统计"]["道路"] == 2
    for selection in (
        {},
        {
            "场景": {
                "道路": ["R001", "R002"],
                "核对码": scene["核对码"],
                "路口联合初排": True,
            }
        },
    ):
        plan = scene_plan.scene_workflow(src, {**opts, **selection}, "BL", None, None)
        assert plan["采用编号"]["道路"] == ["R002"]
        assert plan["数量"] == 11 and "变宽" in str(plan["待核"])


def test_limit_rejects_or_marks_invalid_candidates():
    with pytest.raises(ValueError):
        curb_candidates._check([(0, 0, 80, 0, 0, 6, 80, float("nan"), 0, 0)], False)
    with pytest.raises(ValueError):
        curb_candidates._check([(0, 0, 1e8, 0, 0, 6, 80, 6, 0, 0)], False)
    full = curb_candidates._check([(0, 0, 80, 0, 0, 6, 80, 6, 0, 0)] * 10000, False)
    assert len(full) == 10000 and all(v[0] == 1 and v[5] == 6 for v in full)
