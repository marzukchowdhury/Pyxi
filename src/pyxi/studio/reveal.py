"""The picture being made, where they can see it: each new thing sketched with a pencil and
brushed in, rather than there all at once.

Founder, 24 December, after a chess board came up in five jumps: "I want to see Pyxi making it."
The studio hands over pictures, each with a little more in it; ``strokes`` finds what is new
between two of them and gives the moments in between, and ``Performer`` plays those onto the
canvas in a thread of its own time while the model writes on. The pencil and the brush are only in
those moments: the picture that is kept never has them.
"""

from __future__ import annotations

import asyncio
import io
import logging
import math
from collections import deque
from collections.abc import Iterator
from functools import lru_cache
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

log = logging.getLogger(__name__)

_Q = 4  # the brush's path is worked out at a quarter of the size
_SLANT = math.radians(-14)
_SEEN = 9  # a difference in a colour smaller than this is not worth a stroke
_MOST_WAITING = 16
GLIDE = 3  # moments a moved view takes to settle
_BEHIND = 54  # moments the canvas may be behind the writing: about nine seconds


def opened(data: bytes) -> Image.Image | None:
    try:
        return Image.open(io.BytesIO(data)).convert("RGB")
    except Exception:
        return None


@lru_cache(maxsize=48)
def _tool(kind: str, tint: tuple[int, int, int]) -> Image.Image:
    """A pencil or a brush, its tip at the bottom left corner."""
    big = 4
    im = Image.new("RGBA", (230 * big, 230 * big))
    d = ImageDraw.Draw(im)

    def bar(a: float, b: float, w0: float, w1: float, colour: tuple[int, int, int]) -> None:
        # along the diagonal from the tip: from a to b, w0 wide to w1 wide
        s = math.sqrt(0.5)

        def at(along: float, off: float) -> tuple[float, float]:
            return ((along + off) * s * big, (230 - (along - off) * s) * big)

        d.polygon([at(a, -w0), at(b, -w1), at(b, w1), at(a, w0)], fill=(*colour, 255))

    if kind == "pencil":
        bar(0, 9, 0.5, 3.5, (50, 50, 56))
        bar(8, 30, 3, 10, (232, 200, 158))
        bar(30, 210, 10, 10, (244, 183, 52))
        bar(30, 210, 3.5, 3.5, (255, 209, 102))
        bar(210, 226, 10, 10, (190, 194, 202))
        bar(226, 246, 10, 9, (232, 120, 130))
    else:
        bar(0, 26, 2, 15, tint)
        bar(24, 50, 15, 13, tuple(max(0, v - 35) for v in tint))  # type: ignore[arg-type]
        bar(50, 82, 13, 10, (196, 200, 208))
        bar(64, 68, 12, 12, (150, 155, 165))
        bar(82, 170, 10, 12, (52, 78, 130))
        bar(170, 296, 12, 5, (52, 78, 130))
    return im.resize((230, 230), Image.Resampling.LANCZOS)


def _hold(im: Image.Image, kind: str, tip: tuple[float, float], tint: tuple[int, int, int]) -> None:
    tool = _tool(kind, tuple(v // 24 * 24 for v in tint))  # type: ignore[arg-type]
    x, y = int(tip[0]), int(tip[1]) - tool.height
    shadow = Image.new("RGBA", tool.size, (0, 0, 0, 0))
    shadow.putalpha(tool.getchannel("A").point(lambda v: v // 5))
    im.paste(shadow, (x + 9, y + 7), shadow)
    im.paste(tool, (x, y), tool)


def _edges(small: Any) -> Any:
    """Where a picture has lines, small and yes or no."""
    grey = small.mean(axis=2)
    line = np.zeros(grey.shape, dtype=np.float32)
    line[:, 1:-1] += np.abs(grey[:, 2:] - grey[:, :-2])
    line[1:-1, :] += np.abs(grey[2:, :] - grey[:-2, :])
    return line > 26


class Strokes:
    """What changes from one picture to the next, and the way a hand would go over it."""

    def __init__(self, before: Image.Image, after: Image.Image, *, pencil: bool = False) -> None:
        """``pencil``: a sketch, where everything new is itself pencil."""
        self.before, self.after, self.pencil = before, after, pencil
        w, h = after.size
        small = (w // _Q, h // _Q)
        a = np.asarray(before.resize(small, Image.Resampling.BOX), dtype=np.int16)
        b = np.asarray(after.resize(small, Image.Resampling.BOX), dtype=np.int16)
        new = np.abs(a - b).max(axis=2) > _SEEN
        self.area = float(new.mean())
        self.moved = False
        if not new.any():
            return
        old, now = _edges(a), _edges(b)
        near = np.asarray(Image.fromarray(now).filter(ImageFilter.MaxFilter(3)))
        # Most of what was drawn is somewhere else now: the view moved, and nothing was drawn.
        self.moved = not pencil and old.mean() > 0.01 and now.sum() > old.sum() * 0.6 and new[old].mean() > 0.4 and near[old].mean() < 0.8
        ys, xs = np.mgrid[0 : small[1], 0 : small[0]].astype(np.float32)
        self._cos, self._sin = math.cos(_SLANT), math.sin(_SLANT)
        u = xs * self._cos + ys * self._sin
        v = -xs * self._sin + ys * self._cos
        self._v0 = float(v[new].min())
        tall = float(v[new].max()) - self._v0 + 1
        self._wide = max(9.0, min(48.0, tall / 4.5))  # one stroke's width
        self._u0, self._len = float(u.min()) - 1, float(np.ptp(u)) + 2
        wobble = np.sin(u / 17.0) * self._wide * 0.09 + np.sin(u / 5.3 + v) * self._wide * 0.04
        row = np.floor(np.clip(v - self._v0 + wobble, 0, None) / self._wide)
        along = u - self._u0
        along = np.where(row % 2 == 0, along, self._len - along)
        self._key = row * self._len + along
        self._order = np.sort(self._key[new])
        if pencil:
            return
        # Pencil lines where the new picture has edges, on what was there before.
        edges = np.asarray(after.convert("L").filter(ImageFilter.GaussianBlur(1.2)), dtype=np.int16)
        line = np.zeros(edges.shape, dtype=np.int16)
        line[:, 1:-1] += np.abs(edges[:, 2:] - edges[:, :-2])
        line[1:-1, :] += np.abs(edges[2:, :] - edges[:-2, :])
        where = np.asarray(Image.fromarray((new * 255).astype(np.uint8)).resize((w, h)), dtype=np.uint8) > 0
        # (Not over a line that is there already: only its colour is new.)
        there = np.asarray(Image.fromarray(old).filter(ImageFilter.MaxFilter(3)).resize((w, h)))
        ink = (np.clip((line - 12) * 9, 0, 205) * where * ~there).astype(np.uint8)
        self.lines = float((ink > 60).mean())  # how much there is to sketch
        dark = np.asarray(before.convert("L").resize((1, 1), Image.Resampling.BOX))[0, 0] < 90
        self._sketch = before.copy()
        self._sketch.paste((225, 228, 236) if dark else (66, 68, 78), (0, 0), Image.fromarray(ink))

    def _at(self, t: float) -> float:
        return float(self._order[min(len(self._order) - 1, max(0, int(t * len(self._order))))])

    def _mask(self, t: float) -> Image.Image:
        if t >= 1:
            return Image.new("L", self.after.size, 255)
        soft = np.clip((self._at(t) - self._key) / 7.0, 0, 1) * 255
        return Image.fromarray(soft.astype(np.uint8)).resize(self.after.size, Image.Resampling.BILINEAR)

    def _tip(self, t: float) -> tuple[float, float]:
        key = self._at(min(t, 0.999))
        row = math.floor(key / self._len)
        along = key - row * self._len
        u = self._u0 + (along if row % 2 == 0 else self._len - along)
        v = self._v0 + (row + 0.55) * self._wide
        w, h = self.after.size
        x = (u * self._cos - v * self._sin) * _Q
        y = (u * self._sin + v * self._cos) * _Q
        return min(w - 30.0, max(4.0, x)), min(h - 4.0, max(40.0, y))

    def frames(self, n: int) -> Iterator[Image.Image]:
        """``n`` moments, the last of them the new picture itself."""
        if self.moved:
            for i in range(1, GLIDE):  # the finished parts are not drawn a second time
                yield Image.blend(self.before, self.after, i / GLIDE)
        elif self.pencil and self.area > 0:
            for i in range(1, n):
                im = self.before.copy()
                im.paste(self.after, (0, 0), self._mask(i / n))
                _hold(im, "pencil", self._tip(i / n), (0, 0, 0))
                yield im
        elif self.area > 0:
            sketching = 0.4 if n >= 5 and self.lines > 0.0008 else 0.0
            for i in range(1, n):
                t = i / n
                pencil = min(1.0, t / sketching) if sketching else 1.0
                brush = max(0.0, (t - sketching * 0.8) / (1 - sketching * 0.8))
                im = Image.composite(self._sketch, self.before, self._mask(pencil))
                if brush > 0:
                    im.paste(self.after, (0, 0), self._mask(brush))
                if sketching and pencil < 1:
                    _hold(im, "pencil", self._tip(pencil), (0, 0, 0))
                else:
                    x, y = self._tip(brush)
                    _hold(im, "brush", (x, y), self.after.getpixel((int(x), int(y))))  # type: ignore[arg-type]
                yield im
        yield self.after


def moments(area: float, waiting: int) -> int:
    """How many moments a change of this size is worth, with so many more behind it."""
    return max(3, min(round((3 if waiting else 6) + 9 * math.sqrt(area)), _BEHIND // (waiting + 1)))


class Performer:
    """Plays what the studio hands over onto the canvas, in order, without holding it up."""

    def __init__(self, easel: Any, opening: asyncio.Future[bool]) -> None:
        self.easel, self._opening = easel, opening
        self._waiting: deque[tuple[bytes, bool, int]] = deque()
        self._now: Image.Image | None = None
        self._more = asyncio.Event()
        self._over = self._ended = False
        self._task = asyncio.ensure_future(self._play())

    def add(self, picture: bytes, *, plain: bool = False, pencil: int = 0) -> None:
        """``plain``: shown as it is (the view moved), with nothing to paint in. ``pencil``: a
        stage of a sketch, drawn with the pencil alone over this many moments."""
        self._waiting.append((picture, plain, pencil))
        self._more.set()

    async def finish(self) -> None:
        """Everything handed over has been played."""
        self._over = True
        self._more.set()
        await self._task

    def stop(self) -> None:
        self._ended = True
        self._task.cancel()

    async def _play(self) -> None:
        if not await asyncio.shield(self._opening):
            return
        while True:
            while not self._waiting:
                if self._over:
                    return
                self._more.clear()
                await self._more.wait()
            while len(self._waiting) > _MOST_WAITING:
                del self._waiting[0]  # the next one has all of this in it
            picture, plain, pencil = self._waiting.popleft()
            try:
                await asyncio.to_thread(self._one, picture, plain, len(self._waiting), pencil)
            except Exception as exc:  # the finished picture still lands
                log.info("studio: a stage couldn't be played (%s: %s)", type(exc).__name__, exc)

    def _one(self, picture: bytes, plain: bool, waiting: int, pencil: int = 0) -> None:
        after = opened(picture)
        if after is None:
            self.easel.show(picture)
            return
        before = self._now or Image.new("RGB", after.size, "white")
        self._now = after
        if plain or before.size != after.size:
            self.easel.show(after)
            return
        strokes = Strokes(before, after, pencil=pencil > 0)
        for im in strokes.frames(pencil or moments(strokes.area, waiting)):
            if self._ended or not self.easel.show(im):
                return  # stopped, or they are in another window: the next stage has it all
