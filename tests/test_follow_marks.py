"""Marks that follow the page as it scrolls (companion/follow.py)."""

from __future__ import annotations

import asyncio
import random

from PIL import Image, ImageDraw

from pyxi.companion import follow
from pyxi.companion.follow import Follower, box_of, strip_for


def page(height: int = 3000, width: int = 900, seed: int = 7) -> Image.Image:
    """A long page: paragraphs of grey bars of different lengths, none like another."""
    rng = random.Random(seed)
    img = Image.new("RGB", (width, height), (250, 249, 246))
    d = ImageDraw.Draw(img)
    y = 30
    while y < height - 40:
        if rng.random() < 0.15:
            d.rectangle([40, y, 40 + rng.randint(200, 500), y + 26], fill=(30, 30, 30))
            y += 50
        else:
            d.rectangle([40, y, 40 + rng.randint(150, 820), y + 9], fill=(rng.randint(60, 140),) * 3)
            y += rng.choice([18, 18, 18, 34])
    return img


class Screen:
    """A window 900 x 800 at (100, 50) showing the page from ``top`` down, under a title bar
    that doesn't scroll."""

    def __init__(self) -> None:
        self.page = page()
        self.top = 600
        self.view = (100, 50, 900, 800)
        self.bar = 60

    def glance(self, rect):
        x, y, w, h = rect
        shot = Image.new("RGB", (900, 800), (20, 20, 24))
        shot.paste(self.page.crop((0, self.top, 900, self.top + 800 - self.bar)), (0, self.bar))
        return shot.crop((x - 100, y - 50, x - 100 + w, y - 50 + h))


def mark(y: int = 400, kind: str = "circle") -> dict:
    return {"id": "ann_1", "kind": kind, "rect": [300, y, 180, 24], "ttl_s": 9.0}


async def run(screen: Screen, tops: list[int], ann: dict | None = None) -> list[dict]:
    sent: list[dict] = []

    async def emit(kind: str, **data):
        assert kind == "shift"
        sent.extend(data["moves"])

    f = Follower(screen.glance, emit, period=0.01)
    await f.track([ann or mark()], screen.view)
    assert f.marks, "the mark should be followed"
    for top in tops:
        screen.top = top
        await asyncio.sleep(0.06)
    f.stop()
    return sent


def test_a_mark_moves_with_the_page():
    screen = Screen()
    sent = asyncio.run(run(screen, [640, 700, 760]))
    assert [m["dy"] for m in sent] == [-40, -100, -160]
    assert not any(m["hidden"] for m in sent)


def test_it_comes_back_the_other_way_to_the_pixel():
    screen = Screen()
    sent = asyncio.run(run(screen, [700, 600, 480]))
    assert [m["dy"] for m in sent] == [-100, 0, 120]


def test_scrolled_out_of_view_it_hides_and_returns_when_the_thing_does():
    screen = Screen()
    sent = asyncio.run(run(screen, [700, 1600, 1600, 650]))
    assert sent[0] == {"id": "ann_1", "dx": 0, "dy": -100, "hidden": False}
    assert sent[1]["hidden"] is True
    assert sent[-1] == {"id": "ann_1", "dx": 0, "dy": -50, "hidden": False}


def test_a_small_change_in_place_moves_nothing():
    screen = Screen()

    async def go() -> list[dict]:
        sent: list[dict] = []

        async def emit(kind: str, **data):
            sent.extend(data["moves"])

        f = Follower(screen.glance, emit, period=0.01)
        await f.track([mark()], screen.view)
        # a row elsewhere lights up under the mouse, and a tooltip covers part of the thing
        d = ImageDraw.Draw(screen.page)
        d.rectangle([0, 600 + 500, 900, 600 + 530], fill=(225, 235, 250))
        d.rectangle([380, 600 + 345, 520, 600 + 370], fill=(40, 40, 40))
        await asyncio.sleep(0.08)
        f.stop()
        return sent

    assert asyncio.run(go()) == []


def test_what_is_not_followed():
    assert box_of({"kind": "click", "guide": True, "rect": [1, 2, 3, 4]}) is None
    assert box_of({"kind": "point", "at": [200, 300]}) == (184, 284, 32, 32)
    assert box_of({"kind": "arrow", "at": [10, 500], "to": [300, 100]}) == (-2, 88, 314, 424)
    # a thing that isn't wholly in the window when it is marked
    assert strip_for((300, 900, 100, 30), (100, 50, 900, 800)) is None
    strip, top, end = strip_for((300, 400, 180, 24), (100, 50, 900, 800))
    assert strip == (130, 50, 520, 800) and (top, end) == (302, 422)


def test_a_mark_on_a_blank_part_is_left_alone():
    screen = Screen()
    screen.page = Image.new("RGB", (900, 3000), (250, 249, 246))

    async def go() -> int:
        async def emit(kind: str, **data):
            raise AssertionError("nothing to send")

        f = Follower(screen.glance, emit, period=0.01)
        await f.track([mark()], screen.view)
        return len(f.marks)

    assert asyncio.run(go()) == 0


def test_no_look_to_be_had_means_no_following():
    async def go() -> int:
        async def emit(kind: str, **data):
            raise AssertionError("nothing to send")

        f = Follower(lambda rect: None, emit, period=0.01)
        await f.track([mark()], (100, 50, 900, 800))
        return len(f.marks)

    assert asyncio.run(go()) == 0
    assert follow.find(follow.lines_of(page(200)), follow.lines_of(page(400)), 0) is None
