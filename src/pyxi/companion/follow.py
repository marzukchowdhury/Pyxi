"""Marks that stay on what they mark when the page scrolls.

A ring is drawn at exact pixels. Scroll, and it used to stay where it was, round something
else. So while a mark is up, the strip of screen it sits in is looked at a few times a second
(pixels only, the way every "did the view change" look is taken: never kept, sent or logged),
and what was under the mark is found again in it. Found somewhere else: the overlay is told
how far to move the mark. Scrolled out of sight: the mark is hidden, and comes back if what it
marked does. Up and down only; a page scrolled sideways hides the mark.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from PIL import Image

log = logging.getLogger(__name__)

Rect = tuple[int, int, int, int]
STRIPS = 16  # a line of the strip, as this many greys across
MARGIN = 48  # lines kept above and below the thing, so it is known by its surroundings too
TALLEST = 220  # of what is remembered: more says no more, and costs more to find
WIDE = 520  # the strip is at least this wide, clipped to the window
FLAT = 2.5  # less to it than this (a blank part of a page) and there is nothing to find again
CLOSE = 0.1  # found again: no further from what is remembered than this share of its texture
FOLLOWED =("point", "circle", "highlight", "arrow")


def lines_of(picture: Image.Image) -> Any:
    """A picture as its lines, each one STRIPS greys across (full size up and down)."""
    import numpy as np

    grey = np.asarray(picture.convert("L"), dtype=np.float32)
    edges = np.linspace(0, grey.shape[1], STRIPS + 1).astype(int)
    return np.stack([grey[:, a:b].mean(axis=1) if b > a else grey[:, a] for a, b in itertools.pairwise(edges)], axis=1)


def texture(lines: Any) -> float:
    """How much there is to these lines: how far they are from all one grey."""
    import numpy as np

    return float(np.abs(lines - lines.mean()).mean()) if len(lines) else 0.0


def find(lines: Any, patch: Any, near: int) -> int | None:
    """Where in ``lines`` the remembered ``patch`` is now (its top line), or None when it
    isn't there. Where two places fit about as well (rows that look alike), the one nearest
    to where it last was."""
    import numpy as np

    n = len(lines) - len(patch) + 1
    if n <= 0:
        return None
    score = np.zeros(n, dtype=np.float32)
    for k in range(len(patch)):
        score += np.abs(lines[k : k + n] - patch[k]).mean(axis=1)
    score /= len(patch)
    best = float(score.min())
    if log.isEnabledFor(logging.DEBUG):
        log.debug("find: best %.2f, texture %.2f", best, texture(patch))
    # The same pixels moved fit almost exactly. Other lines of the same page fit a little
    # (text is text): live, with a looser test, a mark scrolled out of view jumped to a
    # paragraph that looked like its own.
    if best > max(1.2, CLOSE * texture(patch)):
        return None
    fits = np.where(score <= best * 1.3 + 0.4)[0]
    return int(fits[np.argmin(np.abs(fits - near))])


def changed_share(before: Any, after: Any) -> float:
    """How much of the strip is different, as a share of its lines."""
    import numpy as np

    return float((np.abs(before - after).mean(axis=1) > 3.0).mean())


def slid(before: Any, after: Any) -> bool:
    """Did the strip scroll between these two looks? A piece from the middle of the first is
    found somewhere else in the second."""
    h = len(before)
    size = min(120, h // 3)
    if size < 24:
        return False
    for top in (h // 2 - size // 2, h // 4 - size // 2, 3 * h // 4 - size // 2):
        piece = before[max(top, 0) : max(top, 0) + size]
        if texture(piece) < FLAT:
            continue
        at = find(after, piece, max(top, 0))
        if at is not None:
            return at != max(top, 0)
    return False


def box_of(ann: dict[str, Any]) -> Rect | None:
    """The part of the screen a mark is about."""
    if ann.get("guide") or ann.get("kind") not in FOLLOWED:
        return None  # a guide step is watched (and looked at again) by the guide itself
    if ann.get("kind") == "arrow" and ann.get("at") and ann.get("to"):
        (x0, y0), (x1, y1) = ann["at"], ann["to"]
        return min(x0, x1) - 12, min(y0, y1) - 12, abs(x1 - x0) + 24, abs(y1 - y0) + 24
    if ann.get("rect"):
        x, y, w, h = ann["rect"]
        return int(x), int(y), int(w), int(h)
    if ann.get("at"):
        x, y = ann["at"]
        return int(x) - 16, int(y) - 16, 32, 32
    return None


def strip_for(box: Rect, view: Rect) -> tuple[Rect, int, int] | None:
    """The strip of the window to watch for this mark (the window's full height, the width
    of the thing and some), and which of its lines to remember (first, one past last)."""
    vx, vy, vw, vh = view
    x, y, w, h = box
    if w <= 0 or h <= 0 or y < vy or y + h > vy + vh or x + w <= vx or x >= vx + vw:
        return None
    pad = max(0, (WIDE - w) // 2)
    left, right = max(vx, x - pad), min(vx + vw, x + w + pad)
    if right - left < 40:
        return None
    top, end = max(vy, y - MARGIN), min(vy + vh, y + h + MARGIN)
    if end - top > TALLEST:  # a tall thing is known by its top
        end = top + TALLEST
    return (left, vy, right - left, vh), top - vy, end - vy


@dataclass
class _Mark:
    id: str
    strip: Rect
    patch: Any
    at: int  # the patch's top line in the strip when the mark was drawn
    last: Any  # the strip as it last looked
    until: float
    dy: int = 0
    hidden: bool = False
    doubt: bool = False  # the strip changed a lot and the thing wasn't found: gone, or mid-move


class Follower:
    """Keeps marks on what they mark. ``glance(rect)`` gives that part of the screen without
    Pyxi's own drawings in it (or None when it can't); ``emit`` is the hub's."""

    def __init__(
        self,
        glance: Callable[[Rect], Image.Image | None],
        emit: Callable[..., Awaitable[Any]],
        period: float = 0.1,
    ) -> None:
        self.glance = glance
        self.emit = emit
        self.period = period
        self.marks: dict[str, _Mark] = {}
        self._task: asyncio.Future[None] | None = None

    async def track(self, anns: list[dict[str, Any]], view: Rect | None, life_s: float = 0.0) -> None:
        """Start following these marks, drawn just now on ``view``. ``life_s``: how long past
        its own time a mark may still be up (one spoken later than it was sent)."""
        if view is None:
            return
        for ann in anns:
            box = box_of(ann)
            found = strip_for(box, view) if box else None
            if found is None:
                continue
            strip, top, end = found
            picture = await asyncio.to_thread(self.glance, strip)
            if picture is None:
                continue
            lines = lines_of(picture)
            patch = lines[top:end].copy()
            if len(patch) < 24 or texture(patch) < FLAT:
                continue  # nothing there to know it by
            until = time.monotonic() + float(ann.get("ttl_s") or 9.0) + life_s
            self.marks[str(ann["id"])] = _Mark(str(ann["id"]), strip, patch, top, lines, until)
        if self.marks and (self._task is None or self._task.done()):
            self._task = asyncio.ensure_future(self._run())

    def stop(self) -> None:
        self.marks.clear()
        if self._task and not self._task.done():
            self._task.cancel()

    async def _run(self) -> None:
        try:
            still = 0  # looks in a row with nothing moving
            while self.marks:
                # Nothing has moved for a second: look less often (a look is ten milliseconds
                # of work), and at full pace again the moment something does.
                await asyncio.sleep(self.period * (3 if still >= 10 else 1))
                now = time.monotonic()
                moves = []
                for mark in list(self.marks.values()):
                    if now > mark.until:
                        self.marks.pop(mark.id, None)
                        continue
                    picture = await asyncio.to_thread(self.glance, mark.strip)
                    if picture is None:
                        continue
                    before = mark.last
                    if self.step(mark, lines_of(picture)):
                        moves.append({"id": mark.id, "dx": 0, "dy": mark.dy, "hidden": mark.hidden})
                    if mark.last is not before:
                        still = -1
                still += 1
                if moves:
                    await self.emit("shift", moves=moves)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.warning("stopped following the marks", exc_info=True)
            self.marks.clear()

    @staticmethod
    def step(mark: _Mark, lines: Any) -> bool:
        """Take one new look at a mark's strip. True when the mark has to move, hide or come
        back."""
        import numpy as np

        if lines.shape != mark.last.shape:
            return False
        was = (mark.dy, mark.hidden)
        if float(np.abs(lines - mark.last).mean()) < 0.35:
            # Nothing is moving. If the thing was lost in a big change and the page has now
            # come to rest without it, it is gone (a jump further down, another page).
            if mark.doubt:
                mark.hidden, mark.doubt = True, False
            return (mark.dy, mark.hidden) != was
        at = find(lines, mark.patch, mark.at + mark.dy)
        if at is not None:
            mark.dy, mark.hidden, mark.doubt = at - mark.at, False, False
        elif slid(mark.last, lines):
            mark.hidden, mark.doubt = True, False  # scrolled, and it is out of view
        elif changed_share(mark.last, lines) >= 0.25:
            mark.doubt = True  # a lot changed and it didn't slide: wait and see (a video never rests)
        # else: a row lit up, a tooltip: the mark stays where it is
        mark.last = lines
        return (mark.dy, mark.hidden) != was
