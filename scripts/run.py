"""One local entry for CAD inventory, measured BL and measured UWB. Print one response."""

import argparse
import hashlib
import json
from pathlib import Path
import sys


def unique(pairs):
    obj = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError(f"JSON 重复字段 {k}")
        obj[k] = v
    return obj


def invalid_number(v):
    raise ValueError("非法数值 " + v)


def read(path):
    obj = json.loads(
        path.read_text(encoding="utf-8-sig"),
        object_pairs_hook=unique,
        parse_constant=invalid_number,
    )
    if type(obj) != dict:
        raise ValueError("需要 JSON 对象")
    return obj


def workflow(path, rules=None, task="自动"):
    if __package__:
        from .cad_inventory import open_drawing, inventory
        from .cad_survey import resolve, catalog
        from .plan_bluetooth import survey
        from .plan_uwb import plan
    else:
        from cad_inventory import open_drawing, inventory
        from cad_survey import resolve, catalog
        from plan_bluetooth import survey
        from plan_uwb import plan
    if path.suffix.lower() not in (".dwg", ".dxf", ".json"):
        raise ValueError("需要 DWG、DXF 或实测 JSON。截图和 PDF 无法直接确定比例、安装位置及遮挡")
    drawing = path.suffix.lower() != ".json"
    if not drawing and rules:
        raise ValueError("实测 JSON 不需要第二份配置")
    if task == "识图":
        if not drawing or rules:
            raise ValueError("识图只接受单份 CAD 原图")
        return catalog(*open_drawing(path))
    data = (read(rules) if rules else {}) if drawing else read(path)
    if any(k in data for k in ("分图预览", "基站总数", "初排点数", "统计", "答复")):
        raise ValueError("检测到结果文件，请使用原始输入")
    choices = []
    if "区域" in data:
        choices.append("UWB")
    if "道路" in data or "点位" in data:
        choices.append("BL")
    if "块名映射" in data or "逐点确认" in data or (drawing and not data):
        choices.append("清点")
    if len(choices) != 1:
        raise ValueError("输入缺少任务依据或混用多种任务。请分开提供蓝牙道路或点位、UWB 区域、清点配置")
    mode = choices[0]
    if task not in ("自动", mode):
        raise ValueError(f"请求 {task}，输入只支持 {mode}。新布点请提供实测参数，不能拿现状清点替代")
    if not drawing and mode == "清点":
        raise ValueError("清点需提供 CAD 原图")
    if mode in ("BL", "UWB"):
        keys = {"项目名称", "楼梯", "底图标定"}
        keys.update(
            {"区域", "操作", "楼层障碍"}
            if mode == "UWB"
            else {"道路", "点位", "路口", "装置楼层", "最大间距_米", "建议间距下限_米"}
        )
        if drawing:
            keys.update({"空间", "每图单位米", "比例复核依据"})
        if extra := set(data) - keys:
            raise ValueError("未识别的项目字段 " + ",".join(sorted(extra)))
    warnings = []
    if drawing:
        doc, warnings = open_drawing(path)
        if mode == "清点":
            if set(data) - {"块名映射", "逐点确认", "原图SHA256"}:
                raise ValueError("存在无法识别的清点参数")
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if (data.get("逐点确认") or "原图SHA256" in data) and data.get("原图SHA256") != digest:
                raise ValueError("逐点确认需匹配本次原图SHA256")
            result = inventory(doc, warnings, data.get("块名映射"), data.get("逐点确认"))
            result["原图SHA256"] = digest
            s = result["统计"]
            result["数量"] = s["暂计"] if s["暂计"] and len(result["分项"]) == 1 else None
            counts = (
                (
                    f"原始 {s['原始']}，明确排除 {s['排除']}，待核候选 {s['待核']}，重合多余 {s['重合多余']}，"
                    f"分项暂计 {s['暂计']}。禁止按图单位推算米制间距。"
                )
                if s["原始"]
                else "无法确定数量，请确认符号块或图层。"
            )
            if len(result["分项"]) > 1:
                counts = "各空间与类型分别统计，数量见分项，不合算安装量。"
        else:
            data = resolve(doc, data)
    if mode != "清点":
        if mode == "UWB":
            if "操作" not in data:
                raise ValueError("需明确 UWB 操作是选址还是复核，避免删减既有点")
            result = plan(data)
            result["数量"] = result["基站总数"]
            counts = f"{result['操作']} {result['基站总数']} 台，按采样点验证，现场视距及同步待实测。"
        else:
            for road in data.get("道路", []):
                if not {"名称", "净宽_米", "中心线_米"} <= road.keys():
                    raise ValueError("道路需明确名称、净宽_米及中心线_米，或用 CAD 边线导入")
                if isinstance(road["净宽_米"], bool):
                    raise ValueError("净宽需为正数")
            result = survey(data)
            result["数量"] = result["初排点数"] or None
            counts = f"初排 {result['初排点数']} 个，待核道路不计入安装数量。"
            if not result["初排点数"]:
                counts = "未形成可用点列，请先核对待核道路。"
        if drawing:
            result["解析输入"] = data
            if warnings:
                result["待核"].extend(warnings)
                result["状态"] = "待核"
    result["任务"] = mode
    result["答复"] = f"{mode}｜{result['状态']}｜{counts}"
    if result["待核"]:
        result["答复"] += f" 待核 {len(result['待核'])} 项，详见结果文件。"
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input", type=Path)
    ap.add_argument("--rules", type=Path)
    ap.add_argument("--task", choices=("自动", "识图", "清点", "BL", "UWB"), default="自动")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    try:
        if __package__:
            from .outputs import staging
        else:
            from outputs import staging
        dest = args.out or args.input.with_name(args.input.name + f".{args.task}.result.json")
        if dest.suffix.lower() != ".json":
            raise ValueError("结果必须为 JSON")
        result = workflow(args.input, args.rules, args.task)
        with staging([dest], [p for p in (args.input, args.rules) if p]) as (output,):
            output.write_text(
                json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8"
            )
        print(
            json.dumps(
                {
                    "答复": result["答复"],
                    "结果": str(dest),
                    "状态": result["状态"],
                    "任务": result["任务"],
                    "数量": result["数量"],
                },
                ensure_ascii=False,
            )
        )
        return 0
    except Exception as exc:
        msg = f"缺少 {exc.name}，请安装 requirements.txt" if isinstance(exc, ImportError) else str(exc)
        print(
            json.dumps(
                {
                    "答复": "未完成｜" + msg + "。勿使用已有输出。",
                    "状态": "未完成",
                    "结果": None,
                    "任务": args.task,
                    "数量": None,
                },
                ensure_ascii=False,
            )
        )
        return 2


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
