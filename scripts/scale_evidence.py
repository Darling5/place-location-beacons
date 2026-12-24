"""Per-sheet calibration. Object sizes are priors, never surveyed dimensions."""

import math
from statistics import median

# Outer length and width in metres. The last field is a conservative planning
# sensitivity, not a statistical confidence interval. See references/images.md.
SIZES = {
    "20英尺集装箱": (6.058, 2.438, 0.04),
    "40英尺集装箱": (12.192, 2.438, 0.04),
    "小汽车": (4.8, 1.8, 0.18),
    "停车位": (5.3, 2.4, 0.15),
    "篮球场": (28.0, 15.0, 0.06),
}


def point(p, size):
    if len(p) != 2 or any(
        type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v < n for v, n in zip(p, size)
    ):
        raise ValueError("像素坐标必须为当前页面内的有限数值")
    return tuple(p)


def observation(kind, ends, meters, source, uncertainty, rank):
    px = math.dist(*ends)
    if (
        px < 8
        or type(meters) not in (int, float)
        or not math.isfinite(meters)
        or meters <= 0
        or not math.isfinite(px / meters)
    ):
        raise ValueError("标定线需至少 8 像素并对应正的实际尺寸")
    return {
        "类别": kind,
        "端点_像素": [list(p) for p in ends],
        "长度_米": meters,
        "来源": source,
        "每米像素": px / meters,
        "相对裕量": uncertainty,
        "优先级": rank,
    }


def manual(opts, size):
    rows = []
    for group in ("标定线", "参照物"):
        for item in opts.get(group, []):
            ends = [point(p, size) for p in item["端点_像素"]]
            if group == "标定线":
                rows.append(observation("实长", ends, item["长度_米"], "已知尺寸", 0.01, 0))
            else:
                name = item["类别"]
                length, width, error = SIZES[name]
                span = length if item["方向"] == "长" else width
                rows.append(observation(name, ends, span, "指定参照物", error, 2 if error < 0.1 else 3))
    return rows


def same_object(a, b):
    def middle(r):
        p, q = r["端点_像素"]
        return ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)

    # One object may have both length and width annotations or multiple contours.
    size = min(math.dist(*z["端点_像素"]) for z in (a, b))
    return math.dist(middle(a), middle(b)) < max(3, 0.12 * size)


def estimate(rows):
    rows = sorted((dict(r) for r in rows), key=lambda r: (r["优先级"], r["来源"] != "指定参照物"))
    active = []
    for r in rows:
        if r["优先级"] != 0 and any(same_object(r, other) for other in active):
            r["判定"] = "同处参照不重复计票"
        else:
            active.append(r)
    out = {
        "每米像素": None,
        "米每像素": None,
        "可信度": "不足",
        "允许初排": False,
        "证据": rows,
        "说明": "未找到足够参照，请提供一条已知长度及两端像素坐标",
    }
    if not active:
        return out

    def val(r):
        return r["每米像素"]

    def fail(msg):
        out["说明"] = msg + "，请核实比例或提供一条已知长度"
        return out

    def agrees(a, b, t):
        return max(a, b) / min(a, b) <= 1 + t + 1e-9

    top = active[0]["优先级"]
    best = [r for r in active if r["优先级"] == top]
    if top == 0:
        if not agrees(min(map(val, best)), max(map(val, best)), 0.03):
            return fail("已知长度换算结果相互冲突")
        group = best
    else:
        # A clear majority at the strongest evidence level must agree. Compare
        # object-only evidence with the entire sheet to reject local detail views.
        tol = {1: 0.05, 2: 0.09, 3: 0.15}[top]
        clusters = [[r for r in best if agrees(val(r), val(seed), tol)] for seed in best]
        group = max(clusters, key=len)
        if 2 * len(group) <= len(best) or not agrees(min(map(val, group)), max(map(val, group)), tol * 1.5):
            return fail("同级参照比例冲突，可能存在多比例或透视变形")
    ppm = median(map(val, group))
    used = []
    for r in active:
        if r in group or (r["优先级"] > top and agrees(val(r), ppm, r["相对裕量"] + 0.04)):
            r["判定"] = "采用" if r in group else "交叉验证"
            used.append(r)
        else:
            r["判定"] = "偏差过大，未采用"
    if top > 0 and len(used) * 2 <= len(active):
        return fail("多种参照之间缺少一致比例")
    enough = top == 0 or len(used) >= 2
    if top == 3 and len({r["类别"] for r in used}) == 1 and len(used) < 3:
        enough = False
    spread = max(max(abs(val(r) / ppm - 1) for r in group), group[0]["相对裕量"])
    out.update(
        {
            "每米像素": ppm,
            "米每像素": 1 / ppm,
            "采纳数": len(used),
            "每米像素参考范围": [ppm * (1 - spread), ppm * (1 + spread)],
            "可信度": "已知尺寸" if top == 0 else ("中" if enough and top < 3 else "低"),
            "允许初排": enough,
            "说明": ("按所给尺寸标定" if top == 0 else "估算比例，仅供初排，须用实测尺寸确认")
            if enough
            else "参照不足，请补充独立参照或一条已知长度",
        }
    )
    return out
