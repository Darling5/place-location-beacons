"""Unscaled road references. Never infer an installation count from drawing units."""

import math


def references(rows, scene):
    notes = ["未标定，图单位草稿仅标路缘端点，不代表安装数量或间距。"]
    if len({r["楼层"] for r in scene.get("楼层", [])}) > 1:
        return [], notes + ["存在多个楼层，请先选择单层图。"]
    result, seen = [], set()
    for row in rows:
        edges = row.get("路缘_图单位")
        if not edges or row.get("等级") != "较强" or len(edges) != 4:
            continue
        for pt in edges:
            if len(pt) != 2 or not all(math.isfinite(x) for x in pt):
                continue
            key = tuple(round(x, 7) for x in pt)
            if key in seen:
                continue
            seen.add(key)
            result.append({"点号": f"REF-{len(result) + 1:03d}", "坐标": list(pt), "来源": row["编号"]})
            if len(result) >= 3000:
                return result, notes + ["端点过多，已达到单图上限，请分区。"]
    return result, notes
