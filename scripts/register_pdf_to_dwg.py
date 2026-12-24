#!/usr/bin/env python3
"""Estimate a PDF-to-DWG transform from text landmarks exported from a drawing."""

from __future__ import annotations

import argparse
import json
import math
import random
import re
from collections import defaultdict

import pdfplumber


def normalize(text: str) -> str:
    text = text.strip()
    text = re.sub(r"^\{\\[^;]+;", "", text)
    text = text.rstrip("}")
    text = text.replace("\\P", "").replace("%%p", "±").replace("%%P", "±")
    text = re.sub(r"\\[^;]+;", "", text)
    return re.sub(r"\s+", "", text)


def parse_point(value: str):
    parts = value.split(",")
    return float(parts[0]), float(parts[1])


def load_dwg_texts(path: str):
    items = []
    with open(path, "r", encoding="gb18030", errors="replace") as fh:
        for line in fh:
            if not line.startswith("ENTITY\t"):
                continue
            fields = defaultdict(list)
            for part in line.rstrip("\r\n").split("\t")[1:]:
                if "=" in part:
                    code, value = part.split("=", 1)
                    fields[code].append(value)
            if "1" not in fields or "10" not in fields:
                continue
            text = normalize("".join(fields["1"]))
            point = parse_point(fields["10"][0])
            if abs(point[0]) < 1e-8 and abs(point[1]) < 1e-8 and fields.get("11"):
                point = parse_point(fields["11"][0])
            if text:
                items.append({"text": text, "x": point[0], "y": point[1]})
    return items


def load_pdf_words(path: str, page: int = 1):
    with pdfplumber.open(path) as pdf:
        if not 1 <= page <= len(pdf.pages):
            raise ValueError("PDF 页码超出范围")
        words = pdf.pages[page - 1].extract_words()
    return [
        {
            "text": normalize(word["text"]),
            "x": (word["x0"] + word["x1"]) / 2.0,
            "y": (word["top"] + word["bottom"]) / 2.0,
        }
        for word in words
        if normalize(word["text"])
    ]


def apply(model, point):
    cr, ci, tr, ti = model
    x, y = point
    return cr * x + ci * y + tr, ci * x - cr * y + ti


def fit_pair(p1, q1, p2, q2):
    wx, wy = p2[0] - p1[0], p2[1] - p1[1]
    zx, zy = q2[0] - q1[0], q2[1] - q1[1]
    denominator = wx * wx + wy * wy
    if denominator < 25:
        return None
    cr = (zx * wx - zy * wy) / denominator
    ci = (zy * wx + zx * wy) / denominator
    ax, ay = cr * p1[0] + ci * p1[1], ci * p1[0] - cr * p1[1]
    return cr, ci, q1[0] - ax, q1[1] - ay


def score(model, pdf_items, dwg_by_text, tolerance):
    inliers = []
    total_error = 0.0
    for pdf_item in pdf_items:
        options = dwg_by_text.get(pdf_item["text"], ())
        if not options:
            continue
        tx, ty = apply(model, (pdf_item["x"], pdf_item["y"]))
        best = min(options, key=lambda item: (item["x"] - tx) ** 2 + (item["y"] - ty) ** 2)
        error = math.hypot(best["x"] - tx, best["y"] - ty)
        if error <= tolerance:
            inliers.append((pdf_item, best, error))
            total_error += error
    return len(inliers), total_error, inliers


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pdf", required=True)
    parser.add_argument("--page", type=int, default=1)
    parser.add_argument("--dpi", type=int, default=72, help="匹配导出底图的 DPI，默认按 PDF 点坐标")
    parser.add_argument(
        "--texts", required=True, help="Tab-separated entity export containing text and coordinates"
    )
    parser.add_argument("--out", required=True)
    parser.add_argument("--iterations", type=int, default=80000)
    parser.add_argument("--tolerance", type=float, required=True, help="CAD-unit landmark tolerance")
    parser.add_argument("--min-inliers", type=int, default=6)
    parser.add_argument("--min-unique-labels", type=int, default=4)
    parser.add_argument("--min-pdf-axis-span", type=float, default=75.0)
    args = parser.parse_args()

    pdf_items = load_pdf_words(args.pdf, args.page)
    if not 72 <= args.dpi <= 400:
        parser.error("渲染 DPI 必须在 72 至 400 之间")
    for item in pdf_items:
        item["x"] *= args.dpi / 72
        item["y"] *= args.dpi / 72
    dwg_items = load_dwg_texts(args.texts)
    dwg_by_text = defaultdict(list)
    for item in dwg_items:
        dwg_by_text[item["text"]].append(item)

    matched_pdf = [item for item in pdf_items if item["text"] in dwg_by_text and len(item["text"]) >= 2]
    candidates = [(item, option) for item in matched_pdf for option in dwg_by_text[item["text"]]]
    if len(candidates) < 2:
        raise SystemExit("配准失败：没有足够的本地同名文字地标。请补充本地CAD文字导出或让用户确认比例。")

    rng = random.Random(20260717)
    best = None
    for _ in range(args.iterations):
        first, second = rng.sample(candidates, 2)
        if first[0] is second[0]:
            continue
        model = fit_pair(
            (first[0]["x"], first[0]["y"]),
            (first[1]["x"], first[1]["y"]),
            (second[0]["x"], second[0]["y"]),
            (second[1]["x"], second[1]["y"]),
        )
        # CAD drawings may use millimetres, centimetres, or metres.  Keep the
        # similarity-scale guard broad and let landmark residuals rank models.
        if model is None or not 0.01 <= math.hypot(model[0], model[1]) <= 2000:
            continue
        result = score(model, matched_pdf, dwg_by_text, args.tolerance)
        rank = (result[0], -result[1])
        if best is None or rank > best[0]:
            best = (rank, model, result)

    if best is None:
        raise SystemExit("配准失败：未找到可靠模型。禁止猜测比例，请让用户确认图纸比例。")
    _, model, result = best
    scale = math.hypot(model[0], model[1])
    unique_inliers = []
    seen = set()
    for pdf_item, dwg_item, error in result[2]:
        key = (
            pdf_item["text"],
            round(pdf_item["x"], 4),
            round(pdf_item["y"], 4),
            round(dwg_item["x"], 4),
            round(dwg_item["y"], 4),
        )
        if key not in seen:
            seen.add(key)
            unique_inliers.append((pdf_item, dwg_item, error))
    unique_labels = {item[0]["text"] for item in unique_inliers}
    pdf_xs = [item[0]["x"] for item in unique_inliers]
    pdf_ys = [item[0]["y"] for item in unique_inliers]
    span_x = max(pdf_xs) - min(pdf_xs) if pdf_xs else 0.0
    span_y = max(pdf_ys) - min(pdf_ys) if pdf_ys else 0.0
    errors = [item[2] for item in unique_inliers]
    rms_error = math.sqrt(sum(error * error for error in errors) / len(errors)) if errors else float("inf")
    failures = []
    if len(unique_inliers) < args.min_inliers:
        failures.append(f"有效地标仅{len(unique_inliers)}个，至少需要{args.min_inliers}个")
    if len(unique_labels) < args.min_unique_labels:
        failures.append(f"独立文字仅{len(unique_labels)}种，至少需要{args.min_unique_labels}种")
    if min(span_x, span_y) * 72 / args.dpi < args.min_pdf_axis_span:
        failures.append(
            f"地标分布不足，PDF横向/纵向跨度为{span_x * 72 / args.dpi:.1f}/{span_y * 72 / args.dpi:.1f} 点，"
            f"均需至少{args.min_pdf_axis_span:.1f}"
        )
    if failures:
        raise SystemExit(
            "配准质量不足：" + "；".join(failures) + "。禁止按该模型计算，请补充地标或让用户确认比例。"
        )

    payload = {
        "page": args.page,
        "dpi": args.dpi,
        "model": {"cr": model[0], "ci": model[1], "tr": model[2], "ti": model[3]},
        "scale": scale,
        "quality": {
            "unique_inliers": len(unique_inliers),
            "unique_labels": len(unique_labels),
            "pdf_span_x": span_x,
            "pdf_span_y": span_y,
            "rms_error": rms_error,
            "max_error": max(errors) if errors else None,
            "status": "passed",
        },
        "inliers": [
            {
                "text": pdf_item["text"],
                "pdf": [pdf_item["x"], pdf_item["y"]],
                "dwg": [dwg_item["x"], dwg_item["y"]],
                "error": error,
            }
            for pdf_item, dwg_item, error in unique_inliers
        ],
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    print(
        json.dumps(
            {
                "比例": scale,
                "有效地标": len(unique_inliers),
                "独立文字": len(unique_labels),
                "PDF横向跨度": span_x,
                "PDF纵向跨度": span_y,
                "均方根误差": rms_error,
                "状态": "通过",
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
