"""Generate an entirely fictional yard, a floor plan and ready-to-run review files."""

from pathlib import Path
import argparse
import json
import ezdxf
from PIL import Image, ImageDraw

if __package__:
    from .scene_plan import scene_workflow
    from .render_preview import font
else:
    from scene_plan import scene_workflow
    from render_preview import font


def generate(folder):
    folder.mkdir(exist_ok=True, parents=True)

    def save(name, obj):
        (folder / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf8")

    doc = ezdxf.new("R2010", units=6)
    m = doc.modelspace()

    def line(a, b, layer):
        m.add_line(a, b, dxfattribs={"layer": layer})

    def label(pos, text):
        m.add_text(text, height=1.5).set_placement(pos)

    for layer in ("ROAD", "BUILDING", "WALL", "PIPE", "FRAME"):
        doc.layers.add(layer)
    for y in (5, 11, 39, 49):
        line((5, y), (65, y), "ROAD")
    for y in (53, 59):
        line((5, y), (65, y), "PIPE")
    for x in (7, 42):
        m.add_lwpolyline(
            [(x, 16), (x + 20, 16), (x + 20, 34), (x, 34)], close=True, dxfattribs={"layer": "BUILDING"}
        )
    line((49, 16), (49, 27), "WALL")
    label((10, 28), "办公室")
    label((52, 27), "仓库")
    label((22, 18), "楼梯")
    label((6, 63), "一层平面图")
    doc.saveas(folder / "scene.dxf")
    frame = {"空间": "Model", "每图单位米": 1}
    save("frame.json", frame)
    report = scene_workflow(folder / "scene.dxf", frame, "识图", None, None)
    save("inside.json", {**frame, "场景": {"核对码": report["核对码"], "室内建筑": "B001", "装置": "示例楼"}})
    anchors = [
        {"点号": f"T{i}", "坐标_米": [x, y, 2.5], "安装面": "非金属面", "设备高度_米": 0, "露天": False}
        for i, (x, y) in enumerate([(9, 18), (25, 18), (17, 32)], 1)
    ]
    save(
        "tof.json",
        {
            **frame,
            "规划": {
                "操作": "选址",
                "区域": [
                    {
                        "名称": "室内测试",
                        "定位模式": "TOF",
                        "定位维度": 2,
                        "卡片高度_米": 1.4,
                        "采样步长_米": 2,
                        "候选基站": anchors,
                        "轮廓_米": [[10, 19], [24, 19], [24, 30], [10, 30]],
                    }
                ],
            },
        },
    )
    im = Image.new("RGB", (1440, 1120), "white")
    draw = ImageDraw.Draw(im)
    for y in (120, 240, 880, 1080):
        draw.line((100, y, 1300, y), fill="#354253", width=3)
    for x in (140, 840):
        draw.rectangle((x, 340, x + 400, 700), outline="#354253", width=3)
    draw.line((980, 420, 980, 658), fill="#354253", width=8)
    for x, y, t in [
        (24, 12, "一层平面图"),
        (600, 155, "道路"),
        (600, 954, "道路"),
        (241, 396, "办公室"),
        (1064, 460, "仓库"),
        (406, 587, "楼梯"),
    ]:
        draw.text((x, y), t, font=font(36), fill="#1e2e40")
    im.save(folder / "floor.png")
    im.save(folder / "floor.pdf", resolution=144)
    save(
        "scale.json",
        {"图幅_像素": list(im.size), "标定线": [{"端点_像素": [[100, 120], [1300, 120]], "长度_米": 60}]},
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", type=Path, default=Path("output/scene-demo"))
    generate(parser.parse_args().folder)
