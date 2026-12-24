#!/usr/bin/env python3
"""Check local-only capabilities for confidential beacon-layout projects."""

from __future__ import annotations

import argparse
import glob
import importlib.util
import json
import os
import shutil
from pathlib import Path


def first_existing(patterns: list[str]) -> str | None:
    for pattern in patterns:
        for value in glob.glob(pattern, recursive=True):
            if Path(value).is_file():
                return str(Path(value))
    return None


def module_available(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def main() -> int:
    parser = argparse.ArgumentParser(description="本地信标布点能力预检（不联网）")
    parser.add_argument("--drawing", help="本地 DWG、DXF、JPG、PNG 或 PDF 路径")
    parser.add_argument("--reference", help="本地PDF或图片参考路径")
    parser.add_argument("--uwb", action="store_true", help="检查实测 UWB 选址依赖")
    args = parser.parse_args()

    autocad_core = shutil.which("accoreconsole.exe") or first_existing(
        [
            r"C:\Program Files\Autodesk\AutoCAD *\accoreconsole.exe",
            r"C:\Program Files\Autodesk\AutoCAD *\**\accoreconsole.exe",
        ]
    )
    oda = shutil.which("ODAFileConverter.exe") or first_existing(
        [
            r"C:\Program Files\ODA\**\ODAFileConverter.exe",
            r"C:\Program Files\ODAFileConverter\ODAFileConverter.exe",
            r"C:\Program Files (x86)\ODA\**\ODAFileConverter.exe",
        ]
    )
    pdftoppm = shutil.which("pdftoppm") or first_existing(
        [
            str(Path.home() / ".cache/codex-runtimes/**/native/poppler/**/pdftoppm.exe"),
        ]
    )

    drawing = Path(args.drawing).resolve() if args.drawing else None
    reference = Path(args.reference).resolve() if args.reference else None
    drawing_ext = drawing.suffix.lower() if drawing else ""
    reference_ext = reference.suffix.lower() if reference else ""

    issues: list[str] = []
    actions: list[str] = []
    if drawing and not drawing.is_file():
        issues.append("图纸文件不存在")
    if reference and not reference.is_file():
        issues.append("参考文件不存在")

    if drawing_ext == ".dwg" and not (autocad_core or oda):
        issues.append("本机没有可用的离线DWG读取或转换程序")
        actions.append("请用户在内网电脑用CAD软件离线导出ASCII DXF；禁止使用在线转换器")
    elif drawing_ext == ".dxf" and not module_available("ezdxf") and not autocad_core:
        issues.append("本机没有DXF解析库或CAD核心")
        actions.append("安装本地ezdxf，或在内网CAD软件中处理该DXF")

    if args.uwb:
        try:
            from scipy.optimize import milp
            from shapely import contains_xy, prepare

            if not all(callable(f) for f in (milp, contains_xy, prepare)):
                raise ImportError
        except (ImportError, OSError):
            issues.append("实测 UWB 需要可用的 SciPy >= 1.9 和 Shapely >= 2.0")
            actions.append("使用当前 Python 环境安装 requirements.txt 中的依赖")

    if {reference_ext, drawing_ext} & {".pdf", ".png", ".jpg", ".jpeg"}:
        names = ["PIL", "cv2", "numpy", "scipy", "rapidocr", "onnxruntime"]
        if ".pdf" in (drawing_ext, reference_ext):
            names.extend(["pdfplumber", "pypdfium2"])
        missing = [name for name in names if not module_available(name)]
        if missing:
            issues.append("图像本地处理依赖缺失：" + "、".join(missing))
            actions.append("仅在本机安装缺失依赖，不得上传PDF到在线工具")

    payload = {
        "处理原则": "仅限本机，禁止上传图纸及派生文件",
        "图纸": str(drawing) if drawing else None,
        "参考文件": str(reference) if reference else None,
        "AutoCAD核心": autocad_core,
        "离线ODA转换器": oda,
        "DXF解析库_ezdxf": module_available("ezdxf"),
        "PDF渲染器_pdftoppm": pdftoppm,
        "Python依赖": {
            "numpy": module_available("numpy"),
            "scipy": module_available("scipy"),
            "shapely": module_available("shapely"),
            "Pillow": module_available("PIL"),
            "pdfplumber": module_available("pdfplumber"),
            **{k: module_available(k) for k in ("pypdfium2", "cv2", "rapidocr", "onnxruntime")},
        },
        "状态": "可在本机继续" if not issues else "需要本地补充条件",
        "问题": issues,
        "下一步": actions,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if not issues else 2


if __name__ == "__main__":
    raise SystemExit(main())
