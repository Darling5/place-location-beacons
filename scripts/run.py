"""Local CAD inventory, image calibration and BL/UWB planning. Print one response."""

import argparse
import hashlib
import json
from pathlib import Path
import sys


if __package__:
    from .contracts import InputError, clean, validate, diagnosis
else:
    from contracts import InputError, clean, validate, diagnosis


def unique(pairs):
    obj = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError(f"JSON 重复字段 {k}")
        obj[k] = v
    return obj


def invalid_number(v):
    raise ValueError("非法数值 " + v)


def read(path, repairs=None):
    text = path.read_text(encoding="utf-8-sig")
    obj = json.loads(
        clean(text, repairs) if repairs is not None else text,
        object_pairs_hook=unique,
        parse_constant=invalid_number,
    )
    if type(obj) != dict:
        raise ValueError("需要 JSON 对象")
    return obj


IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".pdf"}


def workflow(
    path, rules=None, task="自动", repairs=None, *, page=None, dpi=None, beta_scene=False, media=None
):
    if beta_scene:
        if __package__:
            from .scene_plan import scene_workflow
        else:
            from scene_plan import scene_workflow
        return scene_workflow(path, read(rules, repairs) if rules else {}, task, page, dpi, media)
    if path.suffix.lower() in IMAGE_TYPES:
        if __package__:
            from .image_plan import image_workflow
        else:
            from image_plan import image_workflow
        return image_workflow(
            path, read(rules, repairs) if rules else {}, task, page, 144 if dpi is None else dpi
        )
    if page is not None or dpi is not None:
        raise InputError("PAGE", "--page", "仅图像或 PDF 接受页码与分辨率参数")
    if __package__:
        from .cad_inventory import open_drawing, inventory
        from .cad_survey import resolve, catalog
    else:
        from cad_inventory import open_drawing, inventory
        from cad_survey import resolve, catalog
    if path.suffix.lower() not in (".dwg", ".dxf", ".json"):
        raise ValueError("请提供 DWG、DXF、实测 JSON、JPG、PNG 或 PDF")
    drawing = path.suffix.lower() != ".json"
    if not drawing and rules:
        raise ValueError("实测 JSON 不需要第二份配置")
    if task == "识图":
        if not drawing or rules:
            raise ValueError("识图只接受单份 CAD 原图")
        return catalog(*open_drawing(path))
    data = (read(rules, repairs) if rules else {}) if drawing else read(path, repairs)
    if any(k in data for k in ("分图预览", "基站总数", "初排点数", "统计", "答复")):
        raise ValueError("检测到结果文件，请使用原始输入")
    choices = []
    if "混合" in data:
        choices.append("混合")
    if "区域" in data:
        choices.append("UWB")
    if "道路" in data or "点位" in data:
        choices.append("BL")
    if "块名映射" in data or "逐点确认" in data or (drawing and not data):
        choices.append("清点")
    if not choices and task in ("BL", "UWB", "混合"):
        choices.append(task)
    if len(choices) != 1:
        raise InputError(
            "TASK", "$", "请提供蓝牙道路或点位、UWB 区域、清点配置中的一种，分区部署使用混合模板"
        )
    mode = choices[0]
    if task not in ("自动", mode):
        raise ValueError(f"请求 {task}，输入只支持 {mode}。新布点请提供实测参数，不能拿现状清点替代")
    if not drawing and mode == "清点":
        raise ValueError("清点需提供 CAD 原图")
    validate(mode, data)
    if not drawing:
        # A handle without a drawing must not silently fall back to supplied XY values.
        def check_binding(value):
            if isinstance(value, list):
                for item in value:
                    check_binding(item)
            elif isinstance(value, dict):
                for k, v in value.items():
                    if k in {
                        "每图单位米",
                        "空间",
                        "边线图层",
                        "位置句柄",
                        "路径句柄",
                        "轮廓句柄",
                        "边线句柄",
                        "中心线句柄",
                        "墙线句柄",
                    }:
                        raise InputError("CAD", k, "请将原图作为输入并用 --rules 指定配置")
                    check_binding(v)

        check_binding(data)
    if mode == "混合":
        if __package__:
            from .mixed import mixed
        else:
            from mixed import mixed
        return mixed(data, *open_drawing(path)) if drawing else mixed(data, None, [])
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
        result = calculate(mode, data)
        counts = summary(mode, result)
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


def calculate(mode, data):
    if __package__:
        from .plan_bluetooth import survey
        from .plan_uwb import plan
    else:
        from plan_bluetooth import survey
        from plan_uwb import plan
    if mode == "UWB":
        result = plan(data)
        result["数量"] = result["基站总数"]
    else:
        result = survey(data)
        result["数量"] = result["初排点数"] or None
    result["任务"] = mode
    return result


def summary(mode, result):
    if mode == "UWB":
        return f"{result['操作']} {result['基站总数']} 台，按采样点验证，现场视距及同步待实测。"
    if not result["初排点数"]:
        return "未形成可用点列，请先核对待核道路。"
    if "换层复核" in result:
        report = result["换层复核"]
        if report["引擎"]:
            candidates = sum(bool(p["角色候选"]) for p in report["点位"])
            return f"初排 {result['初排点数']} 个，含换层候选 {candidates} 个，未自动启用。"
        return f"初排 {result['初排点数']} 个，换层复核未完成，保留原点位。"
    return f"初排 {result['初排点数']} 个，待核道路不计入安装数量。"


def main():
    class Parser(argparse.ArgumentParser):
        def error(self, message):
            raise InputError("ARGS", "命令行", message)

    ap = Parser(description=__doc__, allow_abbrev=False)
    ap.add_argument("input", type=Path)
    ap.add_argument("--rules", type=Path)
    ap.add_argument("--task", choices=("自动", "识图", "清点", "BL", "UWB", "混合"), default="自动")
    ap.add_argument("--vision-dir", type=Path, help="内测识图可选本机 Qwen2.5-VL 权重目录")
    ap.add_argument("--beta-scene", action="store_true", help="内测场景识别与布点")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--page", type=int, help="PDF 页码，从 1 开始")
    ap.add_argument("--dpi", type=int, help="PDF 渲染精度，默认 144")
    ap.add_argument("--base-image", type=Path, help="另存校正方向后的像素底图")
    ap.add_argument("--preview", type=Path, help="证据图或点位预览 PNG")
    ap.add_argument("--numbered", type=Path, help="另存编号版 PNG")
    ap.add_argument("--repair", action="store_true", help="仅修复 JSON 的外层围栏与尾逗号，原文件不变")
    args = None
    try:
        args = ap.parse_args()
        if __package__:
            from .outputs import staging
        else:
            from outputs import staging
        dest = args.out or args.input.with_name(
            args.input.name + (".scene" if args.beta_scene else "") + f".{args.task}.result.json"
        )
        if dest.suffix.lower() != ".json":
            raise ValueError("结果必须为 JSON")
        repairs = []
        images = [args.base_image, args.preview, args.numbered]
        if any(images) and (
            (not args.beta_scene and args.input.suffix.lower() not in IMAGE_TYPES)
            or any(p.suffix.lower() != ".png" for p in images if p)
        ):
            raise InputError("ARGS", "--preview", "图片或 PDF 输入可另存 PNG")
        if args.numbered and not args.preview:
            raise InputError("ARGS", "--numbered", "请同时指定 --preview")
        if args.vision_dir and (not args.beta_scene or args.task not in ("自动", "识图") or not args.preview):
            raise InputError("ARGS", "--vision-dir", "视觉复核须同时使用 --beta-scene --task 识图 --preview")
        media = {}
        result = workflow(
            args.input,
            args.rules,
            args.task,
            repairs if args.repair else None,
            page=args.page,
            dpi=args.dpi,
            beta_scene=args.beta_scene,
            media=media,
        )
        reply = {k: result[k] for k in ("任务", "状态", "数量", "答复")}
        reply["结果"] = str(dest)
        if repairs:
            reply["修复记录"] = result["修复记录"] = repairs
        validate("response", reply)
        with staging([*images, dest], [p for p in (args.input, args.rules) if p]) as (*temp, output):
            if any(images) and args.beta_scene:
                if __package__:
                    from .scene_plan import export_scene
                else:
                    from scene_plan import export_scene
                export_scene(media, result, *temp)
                if args.vision_dir:
                    from PIL import Image

                    if __package__:
                        from .scene_vision import infer
                    else:
                        from scene_vision import infer
                    with Image.open(temp[1]) as evidence:
                        result["视觉复核"] = infer(args.vision_dir, evidence, result)
                    result["答复"] += "已生成本地视觉模型建议，详见结果。"
                    reply["答复"] = result["答复"]
            elif any(images):
                if __package__:
                    from .image_plan import export_views
                else:
                    from image_plan import export_views
                export_views(args.input, result, *temp)
            if any(images):
                result["输出图片"] = {key: str(p) for key, p in zip(("底图", "预览", "编号图"), images) if p}
            output.write_text(
                json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8"
            )
        print(json.dumps(reply, ensure_ascii=False, allow_nan=False))
        return 0
    except Exception as exc:
        info = diagnosis(exc)
        msg = f"缺少 {exc.name}，请安装 requirements.txt" if isinstance(exc, ImportError) else str(exc)
        if isinstance(exc, ImportError) and exc.name in ("transformers", "torch"):
            msg = "可选视觉复核需安装 requirements-vision.txt 中的依赖"
        reply = {
            "答复": "未完成｜" + msg + "。勿使用已有输出。",
            "状态": "未完成",
            "结果": None,
            "任务": args.task if args else "自动",
            "数量": None,
            "错误": info,
        }
        print(json.dumps(reply, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
