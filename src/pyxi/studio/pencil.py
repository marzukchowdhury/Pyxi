"""A photo drawn in pencil: a portrait that looks like the person, because it is drawn from them.

Asked for "a sketch of Einstein", the studio's model made up a face: white hair, a moustache and
nobody in particular (live, 24 December). A likeness can't be made up. So this works the way a
street artist does, from a photo: light outlines, then the features, then shading laid in strokes
that follow the hair and the turn of the face, crossed where it is dark. All of it is worked out
here on their PC, with no model, and nothing about the person is changed.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from PIL import Image, ImageFilter

from pyxi.studio import faces

PAPER = (250, 247, 240)
LEAD = (44, 44, 50)
_MARGIN = 0.045


def _blur(a: Any, r: float) -> Any:
    """Smoothed. (Pillow blurs whole numbers only: carried as 16 bits' worth in two halves.)"""
    lo, hi = float(a.min()), float(a.max())
    if hi - lo < 1e-9 or r <= 0:
        return a.astype(np.float32)
    scaled = (a - lo) / (hi - lo) * 65535
    high = np.floor(scaled / 256)
    halves = [np.asarray(Image.fromarray(x.astype(np.uint8)).filter(ImageFilter.GaussianBlur(r)), dtype=np.float32) for x in (high, scaled - high * 256)]
    return ((halves[0] * 256 + halves[1]) / 65535 * (hi - lo) + lo).astype(np.float32)


def _step(x: Any, a: float, b: float) -> Any:
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def _along(noise: Any, angle: Any, length: int) -> Any:
    """The picture averaged along a direction at every point: noise becomes the grain of a pencil
    stroke, and a broken edge one drawn line."""
    vx, vy = np.cos(angle).astype(np.float32), np.sin(angle).astype(np.float32)
    h, w = noise.shape
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    total = noise.copy()
    for sign in (1.0, -1.0):
        x, y = xs.copy(), ys.copy()
        px, py = vx * sign, vy * sign
        for _ in range(length):
            x += px
            y += py
            ix, iy = np.clip(x, 0, w - 1).astype(np.int32), np.clip(y, 0, h - 1).astype(np.int32)
            total += noise[iy, ix]
            nx, ny = vx[iy, ix], vy[iy, ix]
            turn = np.where(nx * px + ny * py < 0, -1.0, 1.0).astype(np.float32)  # keep going the same way
            px, py = nx * turn, ny * turn
    return total / (2 * length + 1)


def _backdrop(calm: Any, unit: float) -> Any:
    """How much of each point is plain backdrop, 0 to 1: what can be reached from the top and the
    upper sides without crossing an edge. A sketch leaves that nearly bare, so the face stands out."""
    k = max(2, round(6 * unit))
    small = calm[::k, ::k]
    gy, gx = np.gradient(_blur(small, 0.8))
    open_ = np.hypot(gx, gy) < 0.035
    reached = np.zeros_like(open_)
    reached[0] = open_[0]
    side = round(len(open_) * 0.6)
    reached[:side, 0], reached[:side, -1] = open_[:side, 0], open_[:side, -1]
    for _ in range(sum(open_.shape) * 2):
        more = reached.copy()
        more[1:] |= reached[:-1]
        more[:-1] |= reached[1:]
        more[:, 1:] |= reached[:, :-1]
        more[:, :-1] |= reached[:, 1:]
        more &= open_
        if (more == reached).all():
            break
        reached = more
    if reached.mean() > 0.8:  # no edge held it in: not a backdrop, the picture itself
        reached[:] = False
    h, w = calm.shape
    grown = Image.fromarray((reached * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(3)).resize((w, h), Image.Resampling.BILINEAR)
    return _blur(np.asarray(grown, dtype=np.float32) / 255, 3 * unit)


def _fitted(photo: Image.Image, size: tuple[int, int]) -> tuple[Image.Image, tuple[int, int]]:
    w, h = size
    room = (w * (1 - 2 * _MARGIN), h * (1 - 2 * _MARGIN))
    s = min(room[0] / photo.width, room[1] / photo.height)
    small = photo.convert("RGB").resize((max(8, round(photo.width * s)), max(8, round(photo.height * s))), Image.Resampling.LANCZOS)
    return small, ((w - small.width) // 2, (h - small.height) // 2)


def framed(photo: Image.Image, found: list[faces.Box]) -> tuple[Image.Image, list[faces.Box]]:
    """Head and shoulders, the way a portrait is set on the paper, when the photo shows more."""
    if not found:
        return photo, found
    x, y, w, h = found[0]
    left, right = max(0.0, x - w * 0.85), min(1.0, x + w * 1.85)
    top, bottom = max(0.0, y - h * 0.65), min(1.0, y + h * 2.0)
    box = (round(left * photo.width), round(top * photo.height), round(right * photo.width), round(bottom * photo.height))
    if min(box[2] - box[0], box[3] - box[1]) < 200:
        return photo, found  # too few pixels in it to draw from
    wide, tall = right - left, bottom - top
    kept = [((a - left) / wide, (b - top) / tall, c / wide, d / tall) for a, b, c, d in found]
    return photo.crop(box), [f for f in kept if f[0] > -0.1 and f[0] + f[2] < 1.1 and f[1] > -0.1 and f[1] + f[3] < 1.1]


def stages(photo: Image.Image, size: tuple[int, int], *, portrait: bool = False) -> list[Image.Image]:
    """The sketch as it grows: the outline, the features, light shading, the darks, the last
    accents. Each has everything of the one before it; the last is the finished drawing.
    ``portrait``: of the person in it, head and shoulders, not of the whole photo."""
    found = faces.find(photo)
    if portrait:
        photo, found = framed(photo, found)
    small, at = _fitted(photo, size)
    grey = np.asarray(small.convert("L"), dtype=np.float32) / 255
    h, w = grey.shape
    unit = min(h, w) / 800
    # Even light: a face half in shadow, or a pale old print, still has its whole range.
    lo, hi = np.percentile(grey, (1, 99))
    grey = np.clip((grey - lo) / max(0.08, hi - lo), 0, 1)
    wide = _blur(grey, 60 * unit)
    tone = np.clip(grey + (0.6 - wide) * 0.5, 0, 1)
    # Cloth and skin have a texture no pencil copies: shaded from a quieter picture.
    quiet = Image.fromarray((tone * 255).astype(np.uint8)).filter(ImageFilter.MedianFilter(max(3, round(3 * unit) * 2 + 1)))
    tone = 0.55 * tone + 0.45 * np.asarray(quiet, dtype=np.float32) / 255
    tone = np.clip(tone + (tone - _blur(tone, 12 * unit)) * 0.45, 0, 1)
    # Which way things run: hair, the edge of a cheek, a fold.
    calm = _blur(grey, 1.6 * unit)
    gy, gx = np.gradient(calm)

    def runs(spread: float) -> tuple[Any, Any]:
        """The direction at every point, looked at this widely, and how sure it is."""
        xx, yy, xy = (_blur(v, spread * unit) for v in (gx * gx, gy * gy, gx * gy))
        one_way = np.sqrt((xx - yy) ** 2 + 4 * xy**2) / (xx + yy + 1e-7)
        return 0.5 * np.arctan2(2 * xy, xx - yy) + np.pi / 2, one_way * np.sqrt(np.sqrt(xx + yy))

    close, _ = runs(3)
    angle, sure = runs(11)
    slant = -np.pi / 4
    # Mixed as directions with no front (doubled angles), leaning on the hand's own slant
    # wherever the form says little: a cheek is hatched straight, hair along itself.
    pull = _step(sure, 0.06, 0.2)
    follow = np.arctan2(
        _blur(np.sin(2 * angle) * pull + np.sin(2 * slant) * (1 - pull), 5 * unit),
        _blur(np.cos(2 * angle) * pull + np.cos(2 * slant) * (1 - pull), 5 * unit),
    ) / 2
    rng = np.random.default_rng(7)

    def grain(a: Any, length: int, seed_blur: float) -> Any:
        out = _along(_blur(rng.random((h, w)).astype(np.float32), seed_blur), a, length)
        return np.clip(0.5 + (out - out.mean()) / (float(out.std()) or 1.0) * 0.27, 0, 1)

    long = max(6, round(17 * unit))
    first = grain(follow, long, 0.7)
    second = grain(follow + 0.55, long, 0.8)
    tooth = rng.random((h, w)).astype(np.float32)  # the paper's own grain
    tooth = np.clip(0.5 + (_blur(tooth, 0.8) - 0.5) * 2.6, 0, 1)

    def lines(fine: float, keen: float) -> Any:
        """Drawn lines: where the light changes, darker and thicker the more it does."""
        d = _along(_blur(calm, fine) - _blur(calm, fine * 1.9), close, max(3, round(7 * unit)))
        return _step(-d, 0.004 / keen, 0.052 / keen)

    # The edges of the sheet fade out, as a sketch does, and most of the backdrop with them.
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    rx, ry = (xs / w - 0.5) / 0.5, (ys / h - 0.47) / 0.53
    out = np.sqrt(np.abs(rx) ** 2.6 + np.abs(ry) ** 2.6)
    fade = 1 - _step(out + (_blur(tooth, 14 * unit) - 0.5) * 0.9, 0.78, 1.0)

    low = _step(np.linspace(0, 1, h, dtype=np.float32), 0.58, 0.82)[:, None]  # dark clothes on a dark wall stay clothes
    # A face gets the most care: its own light, so eyes and mouth are never lost in shade, and
    # tone rubbed in smooth under the strokes.
    care = np.zeros((h, w), dtype=np.float32)
    py, px = np.mgrid[0:h, 0:w].astype(np.float32)
    for fx, fy, fw, fh in found[:12]:
        away = np.hypot((px / w - fx - fw / 2) / (fw * 0.62), (py / h - fy - fh * 0.5) / (fh * 0.68))
        inside = grey[away < 0.8]
        if inside.size < 400:
            continue
        soft = 1 - _step(away, 0.75, 1.15)
        dim, bright = np.percentile(inside, (2, 97))
        own = np.clip((grey - dim) / max(0.12, bright - dim), 0, 1)
        middle = float(np.clip(np.median(own[away < 0.8]), 0.15, 0.9))
        own = own ** (np.log(0.5 * middle + 0.33) / np.log(middle))
        own = np.clip(own + (own - _blur(own, fh * h * 0.03)) * 0.9, 0, 1)
        tone = tone * (1 - soft) + own * soft
        care = np.maximum(care, soft)
    dark = (1 - tone) * (1 - 0.72 * _backdrop(calm, unit) * (1 - 0.6 * low))
    # Strokes press harder where it is darker, and white paper stays between them.
    light_hatch = np.clip((dark - 0.07) * 1.15, 0, 0.62) * _step(first, 0.62 - dark * 0.75, 0.95 - dark * 0.6)
    cross = np.clip((dark - 0.36) * 1.35, 0, 0.6) * _step(second, 0.5 - dark * 0.45, 0.9 - dark * 0.5)
    light_hatch, cross = light_hatch * (1 - 0.5 * care), cross * (1 - 0.6 * care)
    rubbed = np.clip(dark - 0.05, 0, 1) * 0.72 * care
    deep = _step(dark, 0.66, 1.0) * (0.3 + 0.4 * first)
    outline, features, accents = lines(3.2 * unit, 0.8) * 0.4, lines(1.5 * unit, 1.0) * 0.72, lines(1.0 * unit, 1.0) * 0.75

    def sheet(*layers: Any) -> Image.Image:
        left = np.ones((h, w), dtype=np.float32)
        for layer in layers:
            left *= 1 - np.clip(layer, 0, 1)
        lead = (1 - left) * fade
        lead = np.clip(lead * (0.8 + 0.4 * tooth) - 0.02, 0, 0.94)
        page = Image.new("RGB", size, PAPER)
        page.paste(LEAD, at, Image.fromarray((lead * 255).astype(np.uint8)))
        return page

    return [
        sheet(outline),
        sheet(outline, features),
        sheet(outline, features, rubbed, light_hatch),
        sheet(outline, features, rubbed, light_hatch, cross),
        sheet(outline, features, rubbed, light_hatch, cross, deep, accents),
    ]
