"""Plan measured roads and audit junctions, installation and floor assignments locally."""

import argparse
from collections import Counter
import json
import math
from pathlib import Path

if __package__:
    from .bluetooth import plan_road, mounting_rank, junction_counts, xy
    from .road_audit import audit_runs
    from .outputs import staging
else:
    from bluetooth import plan_road, mounting_rank, junction_counts, xy
    from road_audit import audit_runs
    from outputs import staging


def continuous_roads(records):
    """Join consecutive same-width, collinear CAD fragments in travel order."""
    pending = None
    names = set()
    for record in records:
        name = record["名称"]
        if not name or name in names:
            raise ValueError("路段名称需唯一且非空")
        names.add(name)
        line = [xy(v) for v in record["中心线_米"]]
        if len(line) < 2:
            raise ValueError("路段缺起终点")
        if (
            pending
            and not record.get("独立起点")
            and all(record.get(k) == pending.get(k) for k in ("净宽_米", "安装横距_米"))
        ):
            points = pending["中心线_米"]
            if points[-1] == line[-1]:
                line.reverse()
            if points[-1] == line[0]:
                a, b, c = points[0], line[0], line[-1]
                u, v = b[0] - a[0], b[1] - a[1]
                x, y = c[0] - b[0], c[1] - b[1]
                if abs(u * y - v * x) <= 1e-6 * math.hypot(u, v) and u * x + v * y > 0:
                    points.extend(line[1:])
                    pending["来源段"].append(name)
                    continue
        if pending:
            yield pending
        pending = {**record, "中心线_米": line, "来源段": [name]}
    if pending:
        yield pending


def _review_levels(data, issues):
    """Add optional diagnostics without assigning a role to a saved site."""
    try:
        if __package__:
            from .levels import review
        else:
            from levels import review
        report = review(data)
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        detail = str(exc) if isinstance(exc, ValueError) else "换层复核组件不可用"
        warning = f"{detail}，保留已有点位，换层角色需人工核实。"
        issues.append(warning)
        return {"引擎": None, "分层": [], "点位": [], "楼梯": [], "待核": [warning],
                "自动启用": False, "自动计量": False}
    for layer in report["分层"]:
        if layer["待核"]:
            issues.append(f"{layer['装置']} / {layer['楼层']}　" + "、".join(layer["待核"]))
    for edge in report["楼梯"]:
        if not edge["配对候选"]:
            issues.append(f"{edge['下口']} / {edge['上口']}　" + "、".join(edge["待核"]))
    if any(row["待核"] for row in report["点位"]):
        issues.append("换层角色或走测资料待核，逐点说明见换层复核。")
    return report


def survey(data, *, roads_first=False):
    issues, sites, coords, roads = [], {}, {}, {}
    floors = set()
    for f in data.get("装置楼层", []):
        asset, level = f["装置"], str(f["楼层"])
        if not asset or not level:
            raise ValueError("缺少装置或楼层")
        floors.add((asset, level))

    def add(p):
        key, pt = str(p["点号"]), xy(p["坐标_米"])
        if not key or key in sites:
            raise ValueError(f"重复或缺失点号 {key}")
        mode = p["类别"]
        if mode in ("道路", "路口"):
            if p.get("楼层") is not None or p.get("装置") or p.get("地图", "全景") != "全景":
                raise ValueError(f"{key} 道路和路口须归全景")
            layer = ("全景", "")
        else:
            layer = (p["装置"], str(p["楼层"]))
            if layer not in floors:
                raise ValueError(f"{key} 未声明装置楼层")
        address = (layer, tuple(round(v, 6) for v in pt))
        if address in coords:
            raise ValueError(f"{key} 与 {coords[address]} 同图同位置，须复用点号")
        choices = []
        for option in p.get("安装备选", []):
            try:
                rank = mounting_rank(
                    option["朝上"],
                    option["高度_厘米"],
                    equipment=bool(layer[1]),
                    inward=option.get("朝内", False),
                )
                choices.append((rank, option))
            except ValueError:
                continue
        if not choices:
            issues.append(f"{key} 缺少可用安装面及朝向")
        best = min(choices, key=lambda v: v[0])[1] if choices else None
        role = p.get("换层")
        if role and (not layer[1] or role not in ("上口", "下口", "中部")):
            raise ValueError(f"{key} 换层角色或地图错误")
        if role in ("上口", "下口") and mode != "楼梯":
            issues.append(f"{key} 楼梯上下口需确认在楼梯附近")
        if role and not all(p.get(k) is True for k in ("上行无遮挡", "下行无遮挡", "异层有遮挡")):
            issues.append(f"{key} 换层候选待双向及异层遮挡实测")
        if role == "中部" and p.get("漏扫恢复") is not True:
            issues.append(f"{key} 待验证楼梯口漏扫恢复")
        coords[address] = key
        sites[key] = {**p, "坐标_米": pt, "分图": layer, "建议安装": best}
        return key

    if not roads_first:
        for point in data.get("点位", []):
            add(point)
    for road in continuous_roads(data.get("道路", [])):
        name = road["名称"]
        result = plan_road(
            road["中心线_米"],
            road["净宽_米"],
            data.get("最大间距_米", 10),
            minimum=data.get("建议间距下限_米"),
            edge_distance=road.get("安装横距_米"),
        )
        issues.extend(f"{name} {reason}" for reason in result["待核"])
        ids = []
        for j, run in enumerate(result.pop("点列"), 1):
            line = []
            for i, pt in enumerate(run, 1):
                key = coords.get((("全景", ""), tuple(round(v, 6) for v in pt)))
                if key is None:
                    key = add({"点号": f"{name}-{j}-{i}", "坐标_米": pt, "类别": "道路"})
                line.append(key)
            ids.append(line)
        # Audit after resolving shared point IDs. Pending roads deliberately
        # have no runs and remain in the output with their review reasons.
        if ids or not result["待核"]:
            audit_runs(road, ids, sites, maximum=data.get("最大间距_米", 10),
                       minimum=data.get("建议间距下限_米"))
        roads[name] = {**result, "来源段": road["来源段"], "点号列": ids}
    if roads_first:
        for point in data.get("点位", []):
            add(point)
    for junction in data.get("路口", []):
        name, keys = junction["名称"], junction["点号"]
        counts = junction_counts(junction["宽度_米"])
        if len(keys) not in counts or len(set(keys)) != len(keys):
            issues.append(f"{name} 路口点数或去重不合要求")
            continue
        if any(k not in sites or sites[k]["分图"] != ("全景", "") for k in keys):
            raise ValueError(f"{name} 路口点号不存在或不在全景图")
        anchors = [xy(x) for x in junction.get("拐角_米", [])]
        tol = junction.get("容差_米", 0)
        if not math.isfinite(tol) or tol < 0:
            raise ValueError("路口容差无效")
        if len(set(anchors)) < len(keys) or (counts == (4,) and len(anchors) != 4):
            issues.append(f"{name} 缺独立拐角坐标")
            continue
        matches = [
            [j for j, x in enumerate(anchors) if math.dist(sites[k]["坐标_米"], x) <= tol] for k in keys
        ]
        if any(len(m) != 1 for m in matches) or len({m[0] for m in matches}) != len(keys):
            issues.append(f"{name} 拐角漏装、重合或匹配不唯一")
    paired = set()
    for stair in data.get("楼梯", []):
        low, high = stair["下口"], stair["上口"]
        if low not in sites or high not in sites or low == high:
            raise ValueError("楼梯上下口需引用两个不同的现有点号")
        paired.update((low, high))
        a, b = sites[low], sites[high]
        if (
            a.get("换层") != "下口"
            or b.get("换层") != "上口"
            or a["分图"][0] != b["分图"][0]
            or a["分图"] == b["分图"]
        ):
            issues.append(f"{low} / {high} 楼梯需核对装置、上下口和楼层")
    for k, p in sites.items():
        if p.get("换层") in ("上口", "下口") and k not in paired:
            issues.append(f"{k} 未配对楼梯上下口")
    review = _review_levels(data, issues) if floors or data.get("楼梯") else None
    candidates = {p["点号"] for p in review["点位"] if p["角色候选"]} if review else set()
    if review and not review["引擎"]:
        # Preserve the pre-S04 advisory checks when the binary is unavailable.
        for asset in sorted({name for name, _ in floors}):
            if (asset, "1") not in floors:
                issues.append(f"{asset} 缺一层资料")
        for layer in sorted(floors):
            roles = Counter(p.get("换层") for p in sites.values() if p["分图"] == layer)
            if not roles["中部"]:
                issues.append(f"{layer[0]} {layer[1]}层 缺中部换层候选")
            if not (roles["上口"] or roles["下口"]):
                issues.append(f"{layer[0]} {layer[1]}层 缺楼梯口换层候选")
    if not sites and not issues:
        raise ValueError("无点位或道路")
    views = []
    for map_info in data.get("底图标定", []):
        layer = (map_info["地图"], str(map_info.get("楼层", "")))
        ppm = map_info["每米像素"]
        x0, y0 = xy(map_info["原点像素"])
        if not math.isfinite(ppm) or ppm <= 0:
            raise ValueError("底图标定比例错误")
        refs = []
        for key, site in sites.items():
            if site["分图"] != layer:
                continue
            x, y = site["坐标_米"]
            refs.append(
                {
                    "编号": len(refs) + 1,
                    "点号": key,
                    "类别": site["类别"],
                    "换层候选": key in candidates,
                    "横坐标像素": x0 + x * ppm,
                    "纵坐标像素": y0 - y * ppm,
                }
            )
        if not refs:
            issues.append(f"{layer} 无可预览点位")
            continue
        indices = {p["点号"]: p["编号"] for p in refs}
        edges = [
            [indices[a], indices[b]]
            for road in roads.values()
            for run in road["点号列"]
            for a, b in zip(run, run[1:])
            if a in indices and b in indices
        ]
        views.append(
            {
                "信标类型": "BL",
                "地图": layer[0],
                "楼层": layer[1],
                "每米像素": ppm,
                "间距上限_毫米": 1000 * data.get("最大间距_米", 10),
                "建议间距下限_米": data.get("建议间距下限_米", min(8, data.get("最大间距_米", 10))),
                "参考图点位": refs,
                "道路测距线": edges,
                "示意线": edges,
            }
        )
    for view in views:
        view["复核说明"] = f"初排，项目待核 {len(issues)} 项，详见实测计划。"
    return {
        **({"换层复核": review} if review else {}),
        "分图预览": views,
        "状态": "待核" if issues else "已核所填项目",
        "待核": issues,
        "道路": roads,
        "点位": list(sites.values()),
        "初排点数": len(sites),
        "分图数量": [
            {"地图": k[0], "楼层": k[1], "数量": v}
            for k, v in Counter(p["分图"] for p in sites.values()).items()
        ],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = survey(json.loads(args.input.read_text(encoding="utf-8-sig")))
        with staging([args.out], [args.input]) as (path,):
            path.write_text(
                json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8"
            )
        print(result["状态"], "初排点数", result["初排点数"], "待核项", len(result["待核"]))
    except (TypeError, KeyError, ValueError, OSError) as e:
        raise SystemExit(f"实测数据有误 {e}") from None
