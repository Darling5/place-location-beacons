"""Local bitmap and PDF reading. Never send pixels to a service or download weights."""

from functools import lru_cache
from pathlib import Path
import re
import math
import cv2
import numpy as np
from PIL import Image, ImageOps

if __package__:
    from .scale_evidence import SIZES, observation
else:
    from scale_evidence import SIZES, observation

MAX_PIXELS = 32_000_000


def pages(path, page, dpi):
    if type(dpi) != int or not 72 <= dpi <= 400:
        raise ValueError("PDF 渲染 DPI 需在 72 至 400 之间")
    if path.suffix.lower() != ".pdf":
        if page not in (None, 1):
            raise ValueError("图片只有第 1 页")
        with Image.open(path) as src:
            if src.format not in ("JPEG", "PNG") or src.width * src.height > MAX_PIXELS:
                raise ValueError("仅接受 JPG、PNG，过大图纸请先分图")
            rgb = ImageOps.exif_transpose(src).convert("RGBA")
            bg = Image.new("RGB", rgb.size, "white")
            bg.paste(rgb, mask=rgb.getchannel("A"))
            yield 1, 1, bg, []
        return
    import pypdfium2 as pdfium
    import pdfplumber

    with pdfium.PdfDocument(path) as doc, pdfplumber.open(path) as pdf:
        if page is not None and not 1 <= page <= len(doc):
            raise ValueError("PDF 页码超出范围")
        for num in [page] if page else range(1, len(doc) + 1):
            pg = doc[num - 1]
            try:
                scale = dpi / 72
                if math.ceil(pg.get_width() * scale) * math.ceil(pg.get_height() * scale) > MAX_PIXELS:
                    raise ValueError(f"第 {num} 页过大，请降低 --dpi 或分图处理")
                bitmap = pg.render(scale=scale)
                try:
                    im = bitmap.to_pil().convert("RGB").copy()
                finally:
                    bitmap.close()
            finally:
                pg.close()
            sheet = pdf.pages[num - 1]
            words = []
            # Cropped/rotated media boxes can have a different text coordinate frame.
            if not sheet.rotation and sheet.cropbox == sheet.mediabox and sheet.bbox[:2] == (0, 0):
                try:
                    for w in sheet.extract_words():
                        words.append(
                            (w["text"], [w[k] * scale for k in ("x0", "top", "x1", "bottom")], "PDF文字")
                        )
                finally:
                    sheet.close()
            yield num, len(doc), im, words


@lru_cache(maxsize=1)
def ocr_engine():
    import rapidocr

    root = Path(rapidocr.__file__).parent / "models"
    params = {
        "Global.log_level": "error",
        "EngineConfig.onnxruntime.intra_op_num_threads": 2,
        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
    }
    for key, name in (
        ("Det", "PP-OCRv6_det_small.onnx"),
        ("Cls", "ch_ppocr_mobile_v2.0_cls_mobile.onnx"),
        ("Rec", "PP-OCRv6_rec_small.onnx"),
    ):
        file = root / name
        if not file.is_file():
            raise ValueError("OCR 本机模型不完整，请安装指定版本依赖")
        params[key + ".model_path"] = str(file)
    return rapidocr.RapidOCR(params=params)


def ocr_words(rgb):
    result = ocr_engine()(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    if result.txts:
        for label, box, score in zip(result.txts, result.boxes, result.scores):
            if score >= 0.82:
                yield label, [*box.min(axis=0).tolist(), *box.max(axis=0).tolist()], "本机OCR"


def lengths(words):
    units = {"mm": 0.001, "毫米": 0.001, "cm": 0.01, "厘米": 0.01, "m": 1, "米": 1, "km": 1000, "千米": 1000}
    for i, (raw, box, source) in enumerate(words):
        s = raw.strip().lower().replace(" ", "")
        x, y, r, b = box
        if re.fullmatch(r"\d+(?:\.\d+)?", s) and i + 1 < len(words):
            text, nb, _ = words[i + 1]
            if text.lower() in units and abs(nb[1] - y) < 0.4 * (b - y) and 0 <= nb[0] - r < b - y:
                s += text.lower()
                r = nb[2]
        m = re.fullmatch(r"(\d+(?:\.\d+)?)(mm|cm|km|m|毫米|厘米|米|千米)", s)
        if m and float(m[1]) > 0:
            yield float(m[1]) * units[m[2]], (x, y, r, b), source


def rulers(ink, words):
    """Only associate a dimension label with a centred horizontal line and two end ticks."""
    hints = list(lengths(words))[:500]
    if not hints:
        return [], []
    horizontal = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((1, 24), np.uint8))
    segments = [
        cv2.boundingRect(c)
        for c in cv2.findContours(horizontal, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
    ]
    refs = []
    labels = []
    for meters, (a, b, c, d), source in hints:
        labels.append({"长度_米": meters, "文字框_像素": [a, b, c, d], "来源": source})
        h = max(6, d - b)
        fits = []
        for x, y, w, t in segments:
            mid = y + t // 2
            if (
                t > h * 0.35
                or w < c - a
                or abs(x + w / 2 - (a + c) / 2) > 0.13 * w
                or min(abs(mid - d), abs(mid - b)) > 1.6 * h
            ):
                continue
            margin = max(3, int(h * 0.17), t + 2)
            if mid - margin < 0 or mid + margin >= len(ink):
                continue

            def tick(x0):
                crop = ink[mid - margin : mid + margin + 1, max(x0 - 2 * t - 1, 0) : x0 + 2 * t + 2]
                return np.max(np.mean(crop > 0, axis=0)) > 0.85

            if tick(x) and tick(x + w - 1):

                def centre(x0):
                    start = max(0, x0 - 2 * t - 1)
                    patch = ink[mid - margin : mid + margin + 1, start : x0 + 2 * t + 2]
                    return start + float(np.where(np.mean(patch > 0, axis=0) > 0.85)[0].mean())

                fits.append([[centre(x), mid], [centre(x + w - 1), mid]])
        if len(fits) == 1:
            refs.append(observation("尺寸线", fits[0], meters, source, 0.035, 1))
    return refs, labels


def parking_symbol(patch):
    # Require a central letter P, not just a parking-bay-shaped rectangle.
    roi = patch[7:53, 53:147]
    for rot in range(4):
        image = np.rot90(roi, rot).copy()
        contours, hier = cv2.findContours(image, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        for i, c in enumerate(contours):
            child = hier[0, i, 2]
            if child < 0:
                continue
            x, y, w, h = cv2.boundingRect(c)
            if not 9 <= h <= image.shape[0] * 0.96 or not 0.28 < w / h < 2.1:
                continue
            if abs((x + w / 2) / image.shape[1] - 0.5) > 0.16:
                continue
            a, b, ww, hh = cv2.boundingRect(contours[child])
            if b + hh > y + 0.77 * h or ww < w * 0.25:
                continue
            tail = np.where(image[y + int(0.78 * h) : y + h, x : x + w] > 0)[1]
            if len(tail) and max(tail) < 0.43 * w:
                return True
    return False


def court_mark(patch):
    # Rectification maps the centre circle to an ellipse.
    yy, xx = np.indices(patch.shape)
    radius = np.hypot((xx - 99.5) / 12.8, (yy - 29.5) / 7.2)
    band = (radius > 0.68) & (radius < 1.32) & (abs(xx - 99.5) > 3)
    scores = [np.mean(patch[band & side] > 0) for side in (xx < 100, xx >= 100)]
    return min(scores) > 0.09 and np.mean(patch[(radius < 0.6) & (abs(xx - 99.5) > 3)] > 0) < 0.25


def objects(ink):
    """Find rotated plan symbols, requiring internal cues as well as aspect ratio."""
    rows = []
    contours = cv2.findContours(ink, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]
    for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:5000]:
        area = cv2.contourArea(contour)
        if area < 320:
            break
        (cx, cy), (w, h), theta = cv2.minAreaRect(contour)
        if w < h:
            w, h = h, w
            theta += 90
        if h < 12 or w < 35 or not 1.78 <= w / h <= 5.4 or area / (w * h) < 0.77:
            continue
        a = math.radians(theta)
        u = np.array((math.cos(a), math.sin(a))) * w / 2
        v = np.array((-math.sin(a), math.cos(a))) * h / 2
        p = np.array((cx, cy))
        corners = np.float32([p - u - v, p + u - v, p + u + v, p - u + v])
        if (
            np.any(corners < 1)
            or np.any(corners[:, 0] >= ink.shape[1] - 1)
            or np.any(corners[:, 1] >= ink.shape[0] - 1)
        ):
            continue
        matrix = cv2.getPerspectiveTransform(corners, np.float32([[0, 0], [199, 0], [199, 59], [0, 59]]))
        patch = cv2.warpPerspective(ink, matrix, (200, 60), flags=cv2.INTER_NEAREST)
        edge = np.mean(np.max(patch[:5], axis=0) > 0) + np.mean(np.max(patch[-5:], axis=0) > 0)
        if edge < 1.3:
            continue
        profile = np.mean(patch[9:51] > 0, axis=0)
        runs = np.where(np.diff(np.r_[False, profile > 0.65, False].astype(int)) != 0)[0].reshape(-1, 2)
        bars = [((x + y) / 2, y - x) for x, y in runs if 9 < (x + y) / 2 < 191]
        if not bars and not 2.02 <= w / h <= 2.38:
            continue
        ticks = np.array([c for c, _ in bars])
        name = None
        if (
            6 <= len(bars) <= 36
            and ticks[-1] - ticks[0] > 125
            and np.std(np.diff(ticks)) / np.mean(np.diff(ticks)) < 0.25
        ):
            for typ in ("20英尺集装箱", "40英尺集装箱"):
                length, width, _ = SIZES[typ]
                if abs(w / h * width / length - 1) < 0.075:
                    name = typ
        elif 2.12 <= w / h <= 3.1 and 2 <= len(bars) <= 4:
            # Front and rear windows must be separated and substantially filled.
            windows = [c for c, span in bars if 7 <= span <= 38]
            if any(22 <= c <= 75 for c in windows) and any(125 <= c <= 178 for c in windows):
                name = "小汽车"
        elif 1.78 <= w / h <= 1.99 and len(bars) == 1 and abs(ticks[0] - 100) < 5:
            # A basketball court also needs a centre circle.
            if court_mark(patch):
                name = "篮球场"
        if not name and 2.02 <= w / h <= 2.38 and len(bars) <= 2 and parking_symbol(patch):
            name = "停车位"
        if name:
            length, width, error = SIZES[name]
            ends = [(p - u).tolist(), (p + u).tolist()]
            row = observation(name, ends, length, "轮廓特征", max(0.06, error), 2 if error < 0.1 else 3)
            row["外框_像素"] = corners.tolist()
            rows.append(row)
            if len(rows) >= 200:
                break
    return rows


def printed_scale(words, dpi):
    # A raster file's DPI is not a plan scale. Vector page ratios require cross-checks.
    text = " ".join(w[0] for w in words)
    ratios = set(
        re.findall(r"(?:比例尺?|SCALE)\s*[:：]?\s*1\s*[:：]\s*([1-9][0-9]{1,5})(?![\d.])", text, re.I)
    )
    return [{"分母": int(n), "每米像素": dpi / (0.0254 * int(n))} for n in sorted(ratios)]


def inspect(im, words, use_ocr):
    rgb = np.asarray(im)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    if np.mean(gray) < 120:
        gray = 255 - gray
    ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    refs, labels = rulers(ink, words)
    if use_ocr and not refs and np.any(ink):
        more, hints = rulers(ink, list(ocr_words(rgb)))
        refs += more
        labels += hints
    return refs + objects(ink), labels
