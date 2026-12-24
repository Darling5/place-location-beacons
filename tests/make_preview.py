"""Build the public preview from an invented site, without any project files."""
from pathlib import Path
import sys

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from render_preview import ZONE_COLORS, font, render

S = 3
base = Image.new("RGB", (1515*S, 620*S), "white")
draw = ImageDraw.Draw(base)
plan = {"信标类型": "BL", "底图类型": "布点分区", "项目名称": "示例场站（模拟数据）", "每米像素": 7*S,
        "参考图点位": [], "示意线": [], "道路核查距离_米": []}


def room(x, y, w, h, title, zone=None):
    fill = ZONE_COLORS.get(zone)
    draw.rectangle((x*S, y*S, (x+w)*S, (y+h)*S), fill, "#222", 2)
    draw.text(((x+w/2)*S, (y+h/2-23)*S), title, "#141414", font(13*S), anchor="mm")


def row(positions, category, switch=None):
    ids = []
    for x, y in positions:
        n = len(plan["参考图点位"]) + 1
        plan["参考图点位"].append({"编号": n, "点号": f"B{n:03}", "横坐标像素": x*S,
                            "纵坐标像素": y*S, "类别": category, "换层候选": switch == len(ids),
                            "所属区域": "北区" if y < 300 else "南区"})
        if ids:
            plan["示意线"].append([ids[-1], n])
        ids.append(n)
    return ids


for y in (50, 355):
    for x, w in [(55, 420), (560, 415), (1060, 400)]:
        draw.rounded_rectangle((x*S, y*S, (x+w)*S, (y+215)*S), 26*S, None, "#222", 3)
for x in [45, 1470]:
    draw.line((x*S, 30*S, x*S, 590*S), "#333", 4)
for y in [30, 590]:
    draw.line((45*S, y*S, 1470*S, y*S), "#333", 4)
for x, y, name, zone, label in [
    (90, 80, "装置甲", "装置及泵棚", "装置"),
    (590, 80, "装置乙", "装置及泵棚", "装置"),
    (1090, 80, "值班室", "室内预留", "室内"),
    (90, 385, "储物间", "室内预留", "室内"),
    (590, 385, "泵棚", "装置及泵棚", "装置"),
    (1090, 385, "泄压罐区", "泄压罐区", "装置"),
]:
    room(x, y, 340, 155, name, zone)
    if name == "泄压罐区":
        draw.ellipse(((x+116)*S, (y+24)*S, (x+224)*S, (y+132)*S), None, "black", 3)
    else:
        for i in [28, 265]:
            room(x+i, y+25, 42, 37, "")
    if name == "泄压罐区":
        perimeter = ([(x+12+i*63, y+12) for i in range(6)] + [(x+327, y+77)]
                     + [(x+12+i*63, y+142) for i in reversed(range(6))] + [(x+12, y+77)])
        loop = row(perimeter, label)
        plan["示意线"].append((loop[-1], loop[0]))
        continue
    previous = []
    for j in range(3):
        ids = row([(x+12+i*63, y+12+j*65) for i in range(6)], label,
                  2 if j == 1 and name == "装置甲" else None)
        plan["示意线"].extend(zip(previous, ids))
        previous = ids
room(435, 158, 30, 63, "", "台阶预留")
for y in range(166, 220, 8):
    draw.line((435*S, y*S, 465*S, y*S), "black", 2)
for y in (151, 228):
    row([(450, y)], "台阶", 0)
for x in (90, 590, 1090):
    draw.line((x*S, 293*S, (x+336)*S, 293*S), "#222", 2)
    row([(x+i*56, 265+i%2*28) for i in range(7)], "道路")
    plan["道路核查距离_米"].extend([round((56**2+28**2)**.5/7, 2)]*6)
render(base, [plan], ROOT / "images/bluetooth-preview.png")
