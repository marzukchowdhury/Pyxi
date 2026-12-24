"""Draws the picture beside the installer's first and last page (164 x 314, a Windows bitmap):
the night sky of Pyxi's tour with its firefly. electron-builder picks the files up by name.

usage: python scripts/installer_art.py"""

from __future__ import annotations

import random
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).resolve().parents[1] / "desktop" / "resources"
W, H, K = 164, 314, 6  # drawn six times larger, then brought down: smooth at this size


def light(size: tuple[int, int], at: tuple[float, float], r: float, colour: tuple[int, int, int]) -> Image.Image:
    layer = Image.new("RGB", size)
    ImageDraw.Draw(layer).ellipse([at[0] - r, at[1] - r, at[0] + r, at[1] + r], fill=colour)
    return layer.filter(ImageFilter.GaussianBlur(r * 0.75))


def draw() -> Image.Image:
    w, h = W * K, H * K
    ramp = Image.linear_gradient("L").resize((w, h))
    img = Image.composite(Image.new("RGB", (w, h), (24, 22, 38)), Image.new("RGB", (w, h), (9, 10, 17)), ramp)
    pen = ImageDraw.Draw(img)
    rnd = random.Random(7)
    for _ in range(46):
        x, y, r = rnd.uniform(0, w), rnd.uniform(0, h * 0.8), rnd.uniform(1.5, 4)
        v = rnd.randint(70, 150)
        pen.ellipse([x - r, y - r, x + r, y + r], fill=(v, v, min(255, v + 25)))
    bug = (w * 0.62, h * 0.36)
    img = ImageChops.add(img, light((w, h), bug, 210, (96, 62, 18)))
    img = ImageChops.add(img, light((w, h), bug, 74, (190, 130, 48)))
    # The way it came, in a loop, fading behind it.
    p0, p1, p2, p3 = (w * 0.05, h * 0.74), (w * 0.95, h * 0.80), (w * 0.02, h * 0.42), bug
    trail = Image.new("RGB", (w, h))
    tp = ImageDraw.Draw(trail)
    for i in range(300):
        t = i / 300
        u = 1 - t
        x, y = (u**3 * p0[k] + 3 * u * u * t * p1[k] + 3 * u * t * t * p2[k] + t**3 * p3[k] for k in (0, 1))
        r = 1.5 + 6 * t
        c = t**1.6
        tp.ellipse([x - r, y - r, x + r, y + r], fill=(int(255 * c), int(196 * c), int(96 * c)))
    img = ImageChops.add(img, trail.filter(ImageFilter.GaussianBlur(3)))
    mark = Image.open(OUT / "icon.png").convert("RGBA").resize((264, 264), Image.LANCZOS)
    img.paste(mark, (int(bug[0] - 132), int(bug[1] - 132)), mark)
    pen = ImageDraw.Draw(img)
    pen.text((w / 2, h * 0.875), "Pyxi", font=ImageFont.truetype("georgiab.ttf", 190), fill=(255, 238, 205), anchor="mm")
    return img.resize((W, H), Image.LANCZOS)


if __name__ == "__main__":
    picture = draw()
    for name in ("installerSidebar.bmp", "uninstallerSidebar.bmp"):
        picture.save(OUT / name)
        print("wrote", OUT / name)
