"""Plan or audit measured TOF, TDOA and VTDOA anchors. All inputs stay local."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import itertools
import json
import math
from pathlib import Path

if __package__:
    from .outputs import staging
    from .uwb_geometry import (
        dimension,
        check_mode,
        number,
        xyz,
        visible,
        visibility_groups,
        installation,
        barriers,
        samples,
        witness,
    )
    from .uwb_solver import select, Infeasible
else:
    from outputs import staging
    from uwb_geometry import (
        dimension,
        check_mode,
        number,
        xyz,
        visible,
        visibility_groups,
        installation,
        barriers,
        samples,
        witness,
    )
    from uwb_solver import select, Infeasible


def name(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("点号、楼层和区域名需为非空字符串")
    if value != value.strip():
        raise ValueError("点号、楼层和区域名不可含首尾空格")
    return value


def changeover(stairs, registry, issues):
    required = set()
    if not isinstance(stairs, list):
        raise ValueError("楼梯需为列表")
    for stair in stairs:
        pair = [name(stair[k]["点号"]) for k in ("下口", "上口")]
        if any(key not in registry for key in pair) or registry[pair[0]][0] == registry[pair[1]][0]:
            raise ValueError("楼梯上下口需要两个不同楼层的有效基站点号")
        for end, key in zip(("下口", "上口"), pair):
            required.add(key)
            item = stair[end]
            if item.get("楼梯口附近") is not True:
                issues.append(f"{key} 待确认位于楼梯口附近")
            if "换层距离_米" in item and number(item["换层距离_米"]) <= 0:
                raise ValueError("换层距离必须为正")
            if not all(item.get(k) for k in ("换层距离_米", "本层测点_米", "异层测点_米")):
                issues.append(f"{key} 缺换层距离或本层、异层测点")
                continue
            radius = number(item["换层距离_米"])
            pos = registry[key][1]
            if any(math.dist(xyz(p), pos) > radius for p in item["本层测点_米"]):
                raise ValueError(f"{key} 本层测点超出换层距离")
            if any(math.dist(xyz(p), pos) <= radius for p in item["异层测点_米"]):
                raise ValueError(f"{key} 异层测点进入换层范围")
            if item.get("邻层已核全") is not True:
                issues.append(f"{key} 待核相邻楼层测点是否齐全")
    return required


def single_loss(coverage, stations, chosen, mode, dim):
    """Reuse each visibility group. A surviving proof still covers its entire group."""
    indices = {stations[i].key: i for i in chosen}
    counts = dict.fromkeys(indices, 0)
    for group in coverage:
        for lost in group["几何依据"]["基站"]:
            active = [indices[key] for key in group["可视基站"] if key != lost]
            # Stop as soon as one valid witness remains. Do not recompute visibility.
            if not any(witness(ids, stations, mode, dim)
                       for ids in itertools.combinations(active, dim + 1)):
                counts[lost] += len(group["检查点_米"])
    return [{"失效站": key, "缺有效几何组合的检查点数": n} for key, n in counts.items()]


def solve_zone(zone, objects, forced, audit):
    label = zone["名称"]
    mode = zone["定位模式"]
    dim = dimension(zone["定位维度"])
    channel = zone.get("信道")
    check_mode(mode, channel)
    limit = number(zone.get("有效范围_米", 50))
    if not 0 < limit <= 50:
        raise ValueError("有效范围必须大于 0 且不超过 50 米")
    issues = []
    if mode != "TOF" and dim == 2:
        issues.append(f"{label} 长宽比按最长边与对应高之比计算，需确认项目口径")
    rejected = []
    stations = []
    records = {}
    for item in zone["候选基站"]:
        key = item["点号"]
        required = (
            audit
            or item.get("必选", False)
            or key in forced
            or item.get("源同步基站", False)
            or item.get("同步层级") == 0
        )
        if item.get("源同步基站") and mode != "VTDOA":
            raise ValueError("仅 VTDOA 设置源同步基站")
        try:
            s = installation(item, mode, required)
            if not visible(s.pos, s.pos, objects, limit):
                raise ValueError("基站中心位于障碍物内，请提供外伸后的实际中心")
        except ValueError as exc:
            if required:
                raise ValueError(f"{key} 必选站不可用，{exc}") from exc
            rejected.append({"点号": key, "原因": str(exc)})
            continue
        stations.append(s)
        records[key] = item
    probes = samples(zone)
    groups = defaultdict(list)
    compare = zone.get("视线内核复核", False)
    if type(compare) is not bool:
        raise ValueError("视线内核复核必须是布尔值")
    report = {} if compare and not audit else None
    if audit:
        # Keep independent scalar checks for explicit audits and synchronization.
        for p in probes:
            group = tuple(i for i, s in enumerate(stations) if visible(p, s.pos, objects, limit))
            groups[group].append(p)
    else:
        opts = {"report": report} if report is not None else {}
        rows = visibility_groups(probes, [s.pos for s in stations], objects, limit, **opts)
        for p, group in zip(probes, rows, strict=True):
            groups[group].append(p)
    try:
        chosen, depth, links = select(stations, groups, mode, channel, dim, objects, limit)
    except Infeasible as exc:
        extra = "，".join(r["点号"] + r["原因"] for r in rejected[:5])
        raise Infeasible(f"{label} {exc} {extra}".strip()) from None

    # Re-check the returned assignment. No solver objective is used as a coverage score.
    if not chosen or any(s.required and i not in chosen for i, s in enumerate(stations)):
        raise Infeasible("解缺少必选站")
    if mode == "VTDOA":
        counts = Counter(depth.values())
        if channel == "Ch2":
            if max(counts) > 1 or max(counts.values()) > 8:
                raise Infeasible("Ch2 层级或容量超限")
            if counts[0] > 1:
                issues.append("Ch2 多源方案需确认源站间同步能力")
        else:
            if max(counts) > 7 or counts[0] != 1 or len(chosen) > 50:
                raise Infeasible("Ch9 源站、跳数或容量错误")
            issues.append("Ch9 按源站0级至7级验算，厂家需确认每层级同步限制")
        if not counts[0] or any(
            d and not any(v == i and depth[u] == d - 1 for u, v in links) for i, d in depth.items()
        ):
            raise Infeasible("缺同步源或级联中断")
    parents = {j: stations[i].key for i, j in links if depth.get(j, 0) > 0}
    selected = []
    for i in chosen:
        s = stations[i]
        if (s.level is not None and depth[i] != s.level) or (
            s.parent is not None and parents.get(i) != s.parent
        ):
            raise Infeasible(f"{s.key} 实际同步路径不符合指定配置")
        selected.append(
            {
                **records[s.key],
                "换层基站": s.key in forced,
                "安装待核": list(s.review),
                "同步层级": depth.get(i),
                "源同步基站": depth.get(i) == 0,
                "上级点号": parents.get(i),
            }
        )
        issues.extend(f"{s.key} {reason}" for reason in s.review)
    sync = []
    for i, j in links:
        a, b = stations[i], stations[j]
        if not visible(a.pos, b.pos, objects, limit):
            raise Infeasible("同步链路遮挡或越距")
        sync.append({"起点": a.key, "终点": b.key, "距离_米": math.dist(a.pos, b.pos)})
    coverage = []
    for group, points in groups.items():
        used = [i for i in chosen if i in group]
        proof = witness(used, stations, mode, dim)
        if proof is None:
            raise Infeasible(f"{label} {points[0]} 缺有效定位组合")
        coverage.append({"检查点_米": points, "可视基站": [stations[i].key for i in used], "几何依据": proof})
    return {
        "名称": label,
        "楼层": zone["楼层"],
        "定位模式": mode,
        "定位维度": dim,
        "信道": channel,
        "有效范围_米": limit,
        "基站": selected,
        "同步链路": sync,
        "采样点数": len(probes),
        "最少可视数": min(len(c["可视基站"]) for c in coverage),
        "采样分组": coverage,
        **({"视线复核": report} if report is not None else {}),
        "单站失效几何复核": single_loss(coverage, stations, chosen, mode, dim),
        "排除候选": rejected,
        "待核": issues,
    }


def plan(data):
    if not isinstance(data, dict):
        raise ValueError("输入必须为项目对象")
    audit = data.get("操作", "选址") == "复核"
    if not audit and data.get("操作", "选址") != "选址":
        raise ValueError("操作应为选址或复核")
    zones = data["区域"]
    if not isinstance(zones, list) or not zones:
        raise ValueError("未提供定位区域")
    names, positions, registry = set(), set(), {}
    for z in zones:
        floor = name(z["楼层"])
        key = (floor, name(z["名称"]))
        if key in names:
            raise ValueError("同层区域重名")
        names.add(key)
        for site in z["候选基站"]:
            ident = name(site["点号"])
            if ident in registry:
                raise ValueError("点号含首尾空格、重复或跨区共用")
            for flag in ("必选", "源同步基站", "金属顶", "露天"):
                if flag in site and type(site[flag]) is not bool:
                    raise ValueError(f"{ident} {flag} 需为布尔值")
            location = (floor, xyz(site["坐标_米"]))
            if location in positions:
                raise ValueError("同层重复站址，不得跨区复用")
            positions.add(location)
            registry[ident] = location
    issues = []
    if "楼梯" not in data:
        issues.append("缺楼梯及换层范围资料")
    forced = changeover(data.get("楼梯", []), registry, issues)
    floors = sorted({x[0] for x in names})
    blocks = data.get("楼层障碍", {})
    if set(blocks) - set(floors):
        raise ValueError("障碍楼层无对应定位区域")
    obstacles = {f: barriers(blocks.get(f, [])) for f in floors}
    for floor in floors:
        if floor not in blocks:
            issues.append(f"{floor} 缺障碍资料，按无遮挡试算")
    results = []
    for zone in zones:
        try:
            result = solve_zone(zone, obstacles[zone["楼层"]], forced, audit)
        except ValueError as exc:
            raise ValueError(f"{zone['楼层']} {zone['名称']} {exc}") from None
        results.append(result)
        issues.extend(result["待核"])
    views = []
    for reg in data.get("底图标定", []):
        floor = name(reg["楼层"])
        if floor not in floors:
            raise ValueError("标定楼层没有基站")
        ppm = number(reg["每米像素"])
        if ppm <= 0:
            raise ValueError("标定比例必须为正")
        x0, y0 = xyz(reg["原点像素"], 2)
        points, refs, edges, idx = [], [], [], {}
        modes = []
        for z in results:
            if z["楼层"] != floor:
                continue
            modes.append(f"{z['名称']} {z['定位模式']} {z['信道'] or ''} {z['定位维度']}维")
            for site in z["基站"]:
                x, y, h = site["坐标_米"]
                k = site["点号"]
                i = len(points) + 1
                idx[k] = i
                info = {
                    "编号": i,
                    "点号": k,
                    "所属区域": z["名称"],
                    "换层候选": site["换层基站"],
                    "同步层级": site["同步层级"],
                    "源同步基站": site["源同步基站"],
                }
                refs.append({**info, "横坐标像素": x0 + x * ppm, "纵坐标像素": y0 - y * ppm})
                points.append({**info, "横坐标": x, "纵坐标": y, "高度_米": h})
            edges.extend([idx[l["起点"]], idx[l["终点"]]] for l in z["同步链路"])
        views.append(
            {
                "项目名称": data.get("项目名称", "UWB 定位初排"),
                "楼层": floor,
                "信标类型": "UWB",
                "定位方案": modes,
                "点位": points,
                "参考图点位": refs,
                "每米像素": ppm,
                "CAD单位毫米": 1000,
                "连线": edges,
                "信标总数": len(points),
                "复核说明": f"全项目待核 {len(issues)} 项。现场需验证视距和同步效果。",
            }
        )
    return {
        "状态": "待核" if issues else "采样几何通过",
        "操作": "复核" if audit else "选址",
        "基站总数": sum(len(z["基站"]) for z in results),
        "区域": results,
        "待核": issues,
        "分图预览": views,
        "范围说明": "仅验证输入几何和采样点，不代表连续覆盖、无线实测或时钟已同步",
    }


def export_dxf(result, path, floor, base=None, unit=None):
    """Append one floor to a new file. Never clear pre-existing positioning layers."""
    import ezdxf

    doc = ezdxf.readfile(base) if base else ezdxf.new("R2018", setup=True)
    if not base:
        doc.units = 6
    meters = {1: 0.0254, 2: 0.3048, 4: 0.001, 5: 0.01, 6: 1.0}.get(doc.units)
    if unit is not None:
        if unit <= 0 or not math.isfinite(unit) or (meters and not math.isclose(meters, unit)):
            raise ValueError("CAD单位与图纸不符")
        meters = unit
    if not meters:
        raise ValueError("底图单位不明确，需指定每个 CAD 单位的米数")
    msp = doc.modelspace()
    layers = {"LOC_UWB_BEACON": 4, "LOC_UWB_LINK": 3, "LOC_UWB_STATS": 2, "LOC_UWB_ID": 7}
    if any(e.dxf.layer.upper() in layers for e in msp):
        raise ValueError("已有 UWB 图元，拒绝重复写入")
    for k, c in layers.items():
        if k not in doc.layers:
            doc.layers.add(k, color=c)
    loc = {}
    info = []

    def label(t, x, y, layer):
        msp.add_text(t, height=0.32 / meters, dxfattribs={"layer": layer}).set_placement(
            (x / meters, y / meters)
        )

    for z in result["区域"]:
        if z["楼层"] != floor:
            continue
        info.append(f"{z['名称']} {z['定位模式']} {z['信道'] or ''} {z['定位维度']}维 {len(z['基站'])}台")
        for site in z["基站"]:
            x, y, h = site["坐标_米"]
            pos = (x / meters, y / meters)
            loc[site["点号"]] = pos
            msp.add_circle(pos, 0.6 / meters, dxfattribs={"layer": "LOC_UWB_BEACON"})
            label("UWB", x - 0.44, y - 0.15, "LOC_UWB_BEACON")
            suffix = f" L{site['同步层级']}" if site["同步层级"] is not None else ""
            if site["换层基站"]:
                suffix += " 换层"
            label(f"{site['点号']} {h:g}m{suffix}", x + 0.75, y, "LOC_UWB_ID")
        for link in z["同步链路"]:
            msp.add_line(loc[link["起点"]], loc[link["终点"]], dxfattribs={"layer": "LOC_UWB_LINK"})
    if not loc:
        raise ValueError("DXF 楼层无对应站点")
    left = min(x for x, y in loc.values()) * meters
    top = max(y for x, y in loc.values()) * meters
    info.insert(0, f"{floor} 初排 {len(loc)}台  {result['状态']}  需现场实测")
    for i, row in enumerate(info):
        label(row, left, top + 1.5 + (len(info) - i) * 0.6, "LOC_UWB_STATS")
    doc.saveas(path)
    check = ezdxf.readfile(path).modelspace()
    if len(check.query('CIRCLE[layer=="LOC_UWB_BEACON"]')) != len(loc):
        raise ValueError("DXF 回读数量不一致")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="按实测安装位置规划或复核 UWB 基站")
    ap.add_argument("--input", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--dxf", type=Path)
    ap.add_argument("--base-dxf", type=Path)
    ap.add_argument("--floor")
    ap.add_argument("--cad-unit-m", type=float)
    args = ap.parse_args()
    try:
        if not args.dxf and (args.floor or args.base_dxf or args.cad_unit_m is not None):
            ap.error("DXF 参数需要同时指定 --dxf")
        if args.dxf and args.dxf.suffix.lower() != ".dxf":
            ap.error("导出文件需使用 .dxf 后缀")
        if args.dxf and not args.floor:
            ap.error("导出 DXF 需指定 --floor")
        result = plan(json.loads(args.input.read_text(encoding="utf-8-sig")))
        inputs = [args.input] + ([args.base_dxf] if args.base_dxf else [])
        with staging([args.out, args.dxf], inputs) as (outfile, cad):
            if cad:
                export_dxf(result, cad, args.floor, args.base_dxf, args.cad_unit_m)
            outfile.write_text(
                json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8"
            )
        print(result["状态"], "基站总数", result["基站总数"], "待核项", len(result["待核"]))
    except (TypeError, ValueError, KeyError, OSError, AttributeError) as exc:
        ap.error(str(exc))
