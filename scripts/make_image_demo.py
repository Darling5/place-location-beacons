"""Draw a synthetic test sheet and a second sheet at half the scale. No project data."""

from pathlib import Path
import argparse

import cv2
import numpy as np
from PIL import Image


def symbols():
    rgb = np.full((720, 1200, 3), 255, np.uint8)
    ink = (44, 61, 72)
    for x, length in [(95, 121), (332, 244)]:
        cv2.rectangle(rgb, (x, 95), (x + length, 144), ink, 2)
        for i in range(12, length - 7, 12):
            cv2.line(rgb, (x + i, 98), (x + i, 141), ink, 2)
    for x in (165, 420, 665):
        cv2.rectangle(rgb, (x, 530), (x + 96, 566), ink, 2)
        for i in (19, 66):
            cv2.rectangle(rgb, (x + i, 534), (x + i + 11, 562), ink, -1)
    cv2.rectangle(rgb, (100, 240), (1060, 360), ink, 2)
    cv2.rectangle(rgb, (855, 425), (1100, 670), (64, 122, 234), -1)
    return Image.fromarray(rgb)


def dimensioned():
    rgb = np.full((720, 1200, 3), 255, np.uint8)
    black = (0, 0, 0)
    for x, y, meters in [(130, 180, 20), (695, 485, 30)]:
        end = x + 10 * meters
        cv2.putText(
            rgb, f"{meters} m", ((x + end) // 2 - 55, y - 22), cv2.FONT_HERSHEY_SIMPLEX, 1.3, black, 2
        )
        cv2.line(rgb, (x, y), (end, y), black, 2)
        for tick in (x, end):
            cv2.line(rgb, (tick, y - 16), (tick, y + 16), black, 2)
    return Image.fromarray(rgb)


def generate(folder):
    folder.mkdir(exist_ok=True, parents=True)
    page = symbols()
    page.save(folder / "yard.png")
    page.save(folder / "yard.jpg", quality=89)
    page.save(folder / "two-pages.pdf", resolution=144, save_all=True, append_images=[dimensioned()])


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("directory", type=Path, nargs="?", default=Path("output/image-demo"))
    generate(ap.parse_args().directory)
