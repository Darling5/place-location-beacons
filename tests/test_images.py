"""Offline image calibration and pixel-to-plan regression tests. Synthetic drawings only."""

import json
from pathlib import Path
import subprocess
import sys

import cv2
import numpy as np
from PIL import Image
import pytest

from scripts.contracts import InputError
from scripts.image_features import objects, printed_scale
from scripts.make_image_demo import generate
from scripts.run import workflow
from scripts.scale_evidence import estimate, manual, observation

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "examples/07_images"


@pytest.fixture(scope="module")
def yard(tmp_path_factory):
    folder = tmp_path_factory.mktemp("raster")
    generate(folder)
    (folder / "fast.json").write_text('{"OCR":false}')
    return folder


def put(folder, data):
    p = folder / "rules.json"
    p.write_text(json.dumps({"OCR": False, **data}), encoding="utf8")
    return p


@pytest.mark.parametrize("file", ["yard.jpg", "yard.png"])
def test_symbols_without_dimensions(yard, file):
    r = workflow(yard / file, yard / "fast.json")
    assert r["任务"] == "识图" and r["状态"] == "待核" and r["数量"] is None
    sheet = r["页面"][0]
    s = sheet["比例"]
    assert s["允许初排"] and s["可信度"] == "中" and s["采纳数"] == 5
    assert s["每米像素"] == pytest.approx(20, rel=0.025)
    assert {a["类别"] for a in s["证据"]} == {"小汽车", "20英尺集装箱", "40英尺集装箱"}
    assert sheet["色区"][0]["编号"] == "蓝1"


def test_pdf_pages_use_independent_scales_with_offline_ocr(yard, monkeypatch, tmp_path):
    import socket

    def block(*args, **kwargs):
        pytest.fail("OCR must be offline")

    monkeypatch.setattr(socket.socket, "connect", block)
    first, second = workflow(yard / "two-pages.pdf")["页面"]
    assert first["比例"]["每米像素"] == pytest.approx(20, rel=0.025)
    assert second["比例"]["每米像素"] == pytest.approx(10, rel=0.015)
    assert second["比例"]["允许初排"] and second["比例"]["采纳数"] == 2
    assert second["比例"]["证据"][0]["来源"] == "本机OCR"
    from scripts.image_plan import export_views

    base, proof = tmp_path / "page.png", tmp_path / "proof.png"
    export_views(
        yard / "two-pages.pdf", {"页面": [second], "渲染DPI": 144, "任务": "识图"}, base, proof, None
    )
    with Image.open(base) as src, Image.open(proof) as out:
        for x, y in [(230, 180), (845, 485)]:
            box = (x - 52, y - 52, x + 52, y - 20)
            assert src.crop(box).tobytes() == out.crop(box).tobytes()
    assert printed_scale([("SCALE", [], "PDF"), ("1:500", [], "PDF")], 144)[0]["每米像素"] == pytest.approx(
        144 / 0.0254 / 500
    )


def test_pdf_selection(yard):
    pdf = yard / "two-pages.pdf"
    with pytest.raises(InputError, match="选定一页"):
        workflow(pdf, CASES / "road.json", "BL")
    with pytest.raises(ValueError, match="超出"):
        workflow(pdf, page=3)
    with pytest.raises(ValueError, match="页码不符"):
        workflow(pdf, CASES / "uwb.json", "UWB", page=2)
    with pytest.raises(InputError, match="图幅"):
        workflow(pdf, CASES / "uwb.json", "UWB", dpi=72)
    assert workflow(pdf, yard / "fast.json", page=2)["页面"][0]["比例"]["每米像素"] is None


def ref(ppm, i=0, rank=2):
    return observation("test", [[0, 100 * i], [10 * ppm, 100 * i]], 10, "test", 0.06, rank)


def test_scale_conflict_and_outlier():
    assert estimate([ref(20), ref(20)])["允许初排"] is False
    assert estimate([ref(20), ref(35, 1)])["每米像素"] is None
    assert estimate([ref(20, 0, 0), ref(30, 0, 0)])["允许初排"] is False
    r = estimate([ref(20), ref(20.2, 1), ref(37, 2)])
    assert r["每米像素"] == pytest.approx(20.1)
    assert r["证据"][-1]["判定"].startswith("偏差")
    assert estimate([ref(19), ref(20, 1), ref(15, 2, 0)])["每米像素"] == 15
    assert estimate([ref(19, 0, 3), ref(19, 1, 3)])["允许初排"] is False


def test_no_scale_from_rectangles_or_one_car(tmp_path):
    gray = np.full((400, 600), 255, np.uint8)
    for y in (150, 250):
        cv2.rectangle(gray, (100, y), (350, y + 50), 0, 2)
    file = tmp_path / "plain.png"
    Image.fromarray(gray).save(file)
    assert not objects(255 - gray)
    data = {"参照物": [{"类别": "小汽车", "方向": "长", "端点_像素": [[20, 50], [116, 50]]}]}
    r = workflow(file, put(tmp_path, data))["页面"][0]["比例"]
    assert r["每米像素"] == 20 and not r["允许初排"]
    data["规划"] = {"道路": [{"名称": "A", "中心线_像素": [[50, 120], [450, 120]], "净宽_米": 10}]}
    with pytest.raises(InputError, match="参照"):
        workflow(file, put(tmp_path, data), "BL")
    data["标定线"] = [{"端点_像素": [[0, 0], [210, 0]], "长度_米": 10}]
    assert estimate(manual(data, (600, 400)))["每米像素"] == 21


def test_rotation_parking_court():
    ink = np.zeros((400, 640), np.uint8)
    cv2.rectangle(ink, (100, 100), (380, 250), 255, 2)
    cv2.line(ink, (240, 100), (240, 250), 255, 2)
    cv2.circle(ink, (240, 175), 18, 255, 2)
    cv2.rectangle(ink, (420, 100), (579, 172), 255, 2)
    cv2.putText(ink, "P", (487, 146), cv2.FONT_HERSHEY_SIMPLEX, 1, 255, 2)
    types = {r["类别"] for r in objects(cv2.rotate(ink, cv2.ROTATE_90_CLOCKWISE))}
    assert types == {"停车位", "篮球场"}


def test_bl_and_ten_metre_gate(yard, tmp_path):
    cfg = json.loads((CASES / "road.json").read_text(encoding="utf8"))
    file = yard / "yard.png"
    r = workflow(file, put(tmp_path, cfg), "BL")
    assert r["状态"] == "待核" and r["比例估算"] and r["数量"] == 7
    assert r["道路"]["R01"]["方式"] == "交错"
    p = r["分图预览"][0]["参考图点位"][0]
    assert p["横坐标像素"] == pytest.approx(100) and p["纵坐标像素"] == pytest.approx(240)
    cfg["规划"]["道路"][0]["净宽_像素"] = 200
    with pytest.raises(InputError, match="10 米"):
        workflow(file, put(tmp_path, cfg), "BL")
    cfg["标定线"] = [{"端点_像素": [[100, 240], [1060, 240]], "长度_米": 48}]
    exact = workflow(file, put(tmp_path, cfg), "BL")
    assert not exact["比例估算"] and exact["道路"]["R01"]["方式"] == "双侧"


def test_uwb_region_and_wrong_page(yard):
    out = workflow(yard / "two-pages.pdf", CASES / "uwb.json", "UWB")
    assert out["数量"] == 3 and out["区域"][0]["最少可视数"] == 3
    assert out["解析输入"]["区域"][0]["候选基站"][0]["坐标_米"] == [43.25, 3.35, 2.5]
    assert out["状态"] == "待核"


def test_outputs_and_protection(yard, tmp_path):
    p = yard / "yard.jpg"
    original = p.read_bytes()
    cmd = [
        sys.executable,
        ROOT / "scripts/run.py",
        p,
        "--task",
        "识图",
        "--rules",
        yard / "fast.json",
        "--out",
        tmp_path / "result.json",
        "--base-image",
        tmp_path / "base.png",
        "--preview",
        tmp_path / "proof.png",
    ]
    assert subprocess.run(cmd, capture_output=True).returncode == 0
    assert (tmp_path / "proof.png").stat().st_size and p.read_bytes() == original
    bad = cmd[:-1] + [tmp_path / "base.png"]
    r = subprocess.run(bad, capture_output=True)
    assert r.returncode == 2 and json.loads(r.stdout)["结果"] is None


def test_mixed_keeps_technologies_separate(yard, tmp_path):
    from scripts.image_plan import export_views

    cfg = json.loads((CASES / "uwb.json").read_text(encoding="utf8"))
    road = json.loads((CASES / "road.json").read_text(encoding="utf8"))["规划"]
    cfg["规划"] = {
        "混合": {
            "BL": road,
            "UWB": cfg["规划"],
            "蓝牙边界_像素": [[20, 180], [1110, 180], [1110, 398], [20, 398]],
            "UWB边界_像素": [[740, 405], [1190, 405], [1190, 709], [740, 709]],
        }
    }
    file = yard / "yard.png"
    r = workflow(file, put(tmp_path, cfg), "混合")
    assert r["数量"] is None and r["分项数量"] == {"BL": 7, "UWB": 3}
    export_views(file, r, None, tmp_path / "mixed.png", tmp_path / "ids.png")
    assert (tmp_path / "ids.png").is_file()


def test_native_pdf_dimension_lines_and_dpi(tmp_path):
    from scripts.register_pdf_to_dwg import load_pdf_words

    content = b""
    for y in (60, 175):
        content += f"BT /F1 14 Tf 133 {y + 10} Td (20 m) Tj ET\n".encode()
        content += f"50 {y} m 250 {y} l 50 {y - 9} m 50 {y + 9} l 250 {y - 9} m 250 {y + 9} l S\n".encode()
    records = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 250] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"endstream",
    ]
    raw = b"%PDF-1.4\n"
    offsets = b"0000000000 65535 f \n"
    for idx, obj in enumerate(records, 1):
        offsets += b"%010d 00000 n \n" % len(raw)
        raw += b"%d 0 obj\n" % idx + obj + b"\nendobj\n"
    raw += (
        b"xref\n0 6\n" + offsets + b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % len(raw)
    )
    file = tmp_path / "native.pdf"
    file.write_bytes(raw)
    assert load_pdf_words(file)[0]["text"] == "20"
    with pytest.raises(ValueError, match="页码"):
        load_pdf_words(file, 2)
    for dpi in (72, 144):
        s = workflow(file, put(tmp_path, {}), dpi=dpi)["页面"][0]["比例"]
        assert s["允许初排"] and s["采纳数"] == 2
        assert s["证据"][0]["来源"] == "PDF文字"
        assert s["每米像素"] == pytest.approx(dpi / 72 * 10, rel=0.01)
