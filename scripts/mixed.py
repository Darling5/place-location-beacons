"""Measured mixed projects share one verified frame. Use each existing planner independently."""

from shapely.geometry import Point, LineString

if __package__:
    from .uwb_geometry import polygon
    from .cad_survey import resolve
    from .plan_bluetooth import survey
    from .plan_uwb import plan
else:
    from uwb_geometry import polygon
    from cad_survey import resolve
    from plan_bluetooth import survey
    from plan_uwb import plan


def mixed(data, doc, warnings):
    zones = data["混合"]
    masks = [polygon(zones[k]) for k in ("蓝牙边界_米", "UWB边界_米")]
    if masks[0].intersection(masks[1]).area > 0:
        raise ValueError("混合部署边界重叠")
    if any(k in zones[t] for t in ("BL", "UWB") for k in ("空间", "每图单位米", "比例复核依据")):
        raise ValueError("混合图只在顶层声明一个坐标系")
    frame = {k: v for k, v in data.items() if k != "混合"}

    def prepare(t):
        return resolve(doc, {**frame, **zones[t]}) if doc is not None else zones[t]

    bl, uwb = prepare("BL"), prepare("UWB")
    if len({z["楼层"] for z in uwb["区域"]}) != 1 or bl.get("装置楼层"):
        raise ValueError("混合初排只接受一张同平面图，多层项目请分图复核")

    def check(i, geometry):
        if not masks[i].covers(geometry) or not masks[1 - i].disjoint(geometry):
            raise ValueError(("BL", "UWB")[i] + " 图元越界或触及另一技术区域")

    for r in bl.get("道路", []):
        line = LineString(r["中心线_米"])
        check(0, line.buffer(max(r["净宽_米"], r.get("安装横距_米", 0)) / 2, cap_style="flat"))
    for z in uwb["区域"]:
        if "轮廓_米" in z:
            check(1, polygon(z["轮廓_米"], z.get("孔洞_米", [])))
        if "路径_米" in z:
            check(1, LineString(z["路径_米"]))
        for p in z.get("检查点_米", []):
            check(1, Point(p[:2]))
    b, u = survey(bl), plan(uwb)
    keys = set()
    for p in b["点位"]:
        check(0, Point(p["坐标_米"]))
        keys.add(p["点号"])
    for z in u["区域"]:
        loc = {s["点号"]: s["坐标_米"][:2] for s in z["基站"]}
        if keys.intersection(loc):
            raise ValueError("混合部署存在重复点号")
        for pt in loc.values():
            check(1, Point(pt))
        for link in z["同步链路"]:
            check(1, LineString([loc[link["起点"]], loc[link["终点"]]]))
    issues = warnings + b["待核"] + u["待核"] + ["需核对同平面配准、图例安全距离及现场条件"]
    return {
        "任务": "混合",
        "状态": "待核",
        "数量": None,
        "待核": issues,
        "分项数量": {"BL": b["初排点数"] or None, "UWB": u["基站总数"]},
        "分项结果": {"BL": b, "UWB": u},
        "解析输入": {"BL": bl, "UWB": uwb},
        "答复": f"混合｜待核｜蓝牙初排 {b['初排点数'] or '暂缺'}，UWB {u['操作']} {u['基站总数']} 台。按技术分项核对。",
    }
