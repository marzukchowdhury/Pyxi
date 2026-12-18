"""The operator's wait after a step: a part of the window that never stops moving (a photo
editor's preview, a video) is not waited for, anything else that is still changing is."""

import asyncio
import time

from PIL import Image, ImageDraw

from pyxi.companion import operator as op_mod
from pyxi.companion.operator import Operator, _moving


def frame(n: int, live: tuple[int, int, int, int] | None = None, filling: int = -1, whole: bool = False) -> Image.Image:
    """A 480 by 270 grey look. ``live``: a box whose pixels differ every frame. ``filling``:
    rows of a list appear one per frame up to that many. ``whole``: everything differs."""
    img = Image.new("L", (480, 270), 200 if not whole else (n * 60) % 256)
    d = ImageDraw.Draw(img)
    d.rectangle((10, 10, 100, 40), fill=30)  # a button that stays put
    if live:
        d.rectangle(live, fill=(n * 90) % 256)
    for row in range(min(n, filling) if filling >= 0 else 0):
        d.rectangle((300, 20 + row * 32, 470, 40 + row * 32), fill=60)
    return img


def operator_with(frames) -> Operator:
    op = Operator.__new__(Operator)
    op.glance = lambda rect: None
    it = iter(frames)
    last = {"img": None}

    async def peek(ctx):
        last["img"] = next(it, last["img"])
        return last["img"]

    op._peek = peek
    return op


def timed(op: Operator) -> float:
    started = time.monotonic()
    asyncio.run(op._settle(None))
    return time.monotonic() - started


def test_a_still_window_is_settled_at_once():
    assert timed(operator_with([frame(0)] * 20)) < 0.4


def test_a_live_preview_is_not_waited_for():
    took = timed(operator_with([frame(n, live=(150, 60, 330, 220)) for n in range(30)]))
    assert took < 0.75  # the cap is over a second


def test_a_list_still_filling_in_is_waited_for():
    took = timed(operator_with([frame(n, filling=7) for n in range(30)]))
    assert took >= 0.75  # new rows in new places each look: not a live part


def test_the_whole_window_changing_is_waited_for():
    took = timed(operator_with([frame(n, whole=True) for n in range(30)]))
    assert took >= 1.0


def test_moving_names_the_cells_that_changed():
    a, b = frame(0, live=(150, 60, 170, 80)), frame(1, live=(150, 60, 170, 80))
    assert _moving(a, b) == {(5, 2)}
    assert _moving(a, a) == set()
    assert op_mod.LIVE_MAX_CELLS < 16 * 9
