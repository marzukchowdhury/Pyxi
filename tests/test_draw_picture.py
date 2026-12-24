"""Pictures Pyxi draws (pyxi/studio, companion/artist.py): written in parts, shown as they come,
mended when a part fails, changed one part at a time, and never over a drawing of theirs."""

from __future__ import annotations

import asyncio
import io
from types import SimpleNamespace

import pytest

from pyxi import studio
from pyxi.companion import artist
from pyxi.studio import canvas

PICTURE = "//// the sky\nsky('#fff');\n//// the house\nhouse();\n//// the sun\nsun();"


class Page:
    """The private page, without a browser: remembers what ran, and fails what it is told to."""

    bad: dict[str, int] = {}
    pages: list[Page] = []

    def __init__(self) -> None:
        self.ran: list[str] = []
        self.closed = False
        Page.pages.append(self)

    async def open(self) -> Page:
        return self

    async def fresh(self) -> None:
        self.ran = []

    async def part(self, code: str) -> str:
        if Page.bad.get(code, 0) > 0:
            Page.bad[code] -= 1
            return "x is not defined"
        self.ran.append(code)
        return ""

    async def frame(self) -> bytes:
        return "|".join(self.ran).encode()

    async def steps(self) -> list:
        return []

    async def close(self) -> None:
        self.closed = True


class Model:
    def __init__(self, *answers: str) -> None:
        self.answers, self.asked = list(answers), []

    async def complete(self, *, system: str, messages: list, max_tokens: int, on_text=None):
        self.asked.append(messages)
        text = self.answers.pop(0) if self.answers else "GOOD"
        if on_text:
            for i in range(20, len(text), 20):
                await on_text(text[:i])
                await asyncio.sleep(0)
        return SimpleNamespace(text=text, usage=SimpleNamespace(cost_usd=0.01))


@pytest.fixture(autouse=True)
def page(monkeypatch):
    Page.bad, Page.pages = {}, []
    monkeypatch.setattr(studio, "StudioPage", Page)
    monkeypatch.setattr(studio, "small", lambda png: b"jpg")


def test_only_finished_parts_are_taken_from_what_has_arrived():
    assert studio.split(PICTURE[:40], whole=False) == [("the sky", "sky('#fff');")]
    assert [n for n, _ in studio.split(PICTURE, whole=True)] == ["the sky", "the house", "the sun"]
    assert studio.split("```js\n" + PICTURE + "\n```", whole=True)[-1] == ("the sun", "sun();")
    assert studio.split("GOOD.", whole=True) == []


async def test_the_picture_is_shown_as_its_parts_come():
    seen: list[tuple[bytes, str]] = []

    async def show(png: bytes, part: str) -> None:
        seen.append((png, part))

    pic = await studio.draw(Model(PICTURE), "a house", show)
    assert seen[0] == (b"sky('#fff');", "the sky")
    assert pic.png == b"sky('#fff');|house();|sun();"
    assert Page.pages[0].closed


async def test_a_part_that_fails_is_written_again():
    Page.bad = {"house();": 9}

    async def show(png: bytes, part: str) -> None: ...

    model = Model(PICTURE, "//// the house\nhouse(1);")
    pic = await studio.draw(model, "a house", show)
    assert pic.png == b"sky('#fff');|house(1);|sun();"
    assert "x is not defined" in str(model.asked[1][-1])


async def test_a_second_look_that_breaks_the_picture_is_not_kept():
    Page.bad = {"broken();": 9}

    async def show(png: bytes, part: str) -> None: ...

    pic = await studio.draw(Model(PICTURE, "//// the sun\nbroken();"), "a house", show)
    assert pic.parts["the sun"] == "sun();" and pic.png.endswith(b"sun();")


async def test_a_change_keeps_every_other_part():
    last = studio.Drawing("a house", {"the sky": "sky();", "the house": "house();"}, b"")

    async def show(png: bytes, part: str) -> None: ...

    pic = await studio.draw(Model("//// the house\nhouse('red');"), "a house", show, change="red roof", last=last)
    assert pic.png == b"sky();|house('red');"
    assert last.parts["the house"] == "house();"  # the picture before it is as it was


async def test_a_picture_nobody_could_write_is_an_error():
    async def show(png: bytes, part: str) -> None: ...

    with pytest.raises(studio.StudioError):
        await studio.draw(Model(""), "a house", show)
    assert Page.pages[0].closed


def test_a_new_file_never_lands_on_one_that_is_there(tmp_path, monkeypatch):
    monkeypatch.setattr(canvas, "folder", lambda: tmp_path / "Drawings")
    first = canvas.new_file("chess board: ../..\\x")
    first.write_bytes(b"theirs")
    second = canvas.new_file("chess board: ../..\\x")
    assert first.parent == second.parent == tmp_path / "Drawings"
    assert first != second and first.read_bytes() == b"theirs"
    assert canvas.new_file("con").stem != "con"


def test_the_clipboard_picture_is_a_plain_bitmap():
    from PIL import Image

    dib = canvas.as_dib(canvas.blank((4, 3)))
    assert dib[:4] == (40).to_bytes(4, "little") and len(dib) == 40 + 4 * 3 * 3
    assert Image.open(io.BytesIO(canvas.blank((4, 3)))).size == (4, 3)


class Easel:
    made: list[Easel] = []
    fails = False

    def __init__(self, path, size) -> None:
        self.path, self.shown, self.back = path, [], False
        Easel.made.append(self)

    def open(self) -> bool:
        return True

    def esc(self) -> bool:
        return False

    def there(self) -> bool:
        return not Easel.fails

    def show(self, png, *, last=False, quick=False) -> bool:
        if Easel.fails:
            return False
        self.shown.append((png, last))
        return True

    def done(self) -> None:
        self.back = True


@pytest.fixture
def brain(tmp_path, monkeypatch):
    Easel.made, Easel.fails = [], False
    monkeypatch.setattr(canvas, "folder", lambda: tmp_path)
    monkeypatch.setattr(canvas, "available", lambda: True)
    monkeypatch.setattr(canvas, "Easel", Easel)
    said, settled = [], []

    class Jobs:
        async def track(self, agent, task):
            return SimpleNamespace(id="1", task=task)

        async def settle(self, job, **k):
            settled.append(k)

    class Hub:
        async def emit(self, *a, **k): ...

        async def remember(self, *a, **k): ...

    async def say(line, **k):
        said.append(line)

    b = SimpleNamespace(
        jobs=Jobs(), hub=Hub(), _bg=set(), history=[], _lock=asyncio.Lock(), said=said, settled=settled,
        turns=SimpleNamespace(add_spend=lambda *a: None), _say_when_free=say,
        _spawn=lambda c: asyncio.ensure_future(c), _paste_target=lambda: 7,
    )  # fmt: skip
    b.model = Model(PICTURE)
    monkeypatch.setattr(artist, "_artist", lambda _: b.model)
    return b


async def test_drawing_ends_on_the_canvas_and_can_be_changed(brain):
    assert await artist.handle(brain, "draw_picture", {"what": "a house", "name": "House"}) is None
    assert "still drawing" in await artist.handle(brain, "draw_picture", {"what": "x", "name": "x"})
    await brain._drawing_task
    await asyncio.sleep(0)
    easel = Easel.made[0]
    assert easel.shown[-1] == (b"sky('#fff');|house();|sun();", True) and easel.back
    assert brain.settled[0]["ok"] and brain.said == ["There you go."]
    brain.model = Model("//// the sun\nmoon();")
    await artist.handle(brain, "draw_picture", {"what": "", "name": "House", "change": "a moon"})
    await brain._drawing_task
    assert Easel.made[1].shown[-1][0].endswith(b"moon();")


async def test_a_closed_paint_still_leaves_them_the_picture(brain, monkeypatch, tmp_path):
    Easel.fails = True
    opened = []
    monkeypatch.setattr(artist, "_open", opened.append)
    await artist.handle(brain, "draw_picture", {"what": "a house", "name": "House"})
    await brain._drawing_task
    assert opened == [tmp_path / "House.png"] and opened[0].read_bytes().endswith(b"sun();")


async def test_stop_ends_it_and_gives_the_clipboard_back(brain):
    async def forever(*, on_text=None, **k):
        await on_text("//// the sky")
        await asyncio.sleep(60)

    brain.model = SimpleNamespace(complete=forever)
    await artist.handle(brain, "draw_picture", {"what": "a house", "name": "House"})
    await asyncio.sleep(0.2)
    artist.stop(brain)
    with pytest.raises(asyncio.CancelledError):
        await brain._drawing_task
    assert Easel.made[0].back and not brain.settled[0]["ok"] and brain.said == []


async def test_a_drawing_that_never_starts_leaves_nothing_behind(brain, tmp_path):
    async def refused(**k):
        raise RuntimeError("Error code: 429 - You've used your trial's allowance. Choose a plan to keep going.")

    brain.model = SimpleNamespace(complete=refused)
    await artist.handle(brain, "draw_picture", {"what": "a house", "name": "House"})
    await brain._drawing_task
    await asyncio.sleep(0)
    assert not Easel.made and not list(tmp_path.iterdir())
    assert "allowance" in brain.said[0]


@pytest.mark.browser
async def test_the_kit_draws_and_the_page_is_cut_off():
    from pyxi.studio.page import StudioPage

    page = await StudioPage().open()
    try:
        assert not await page.part("stage({size:10,floor:'#889'}); chessboard([0,0,0]); const top = 3;")
        assert not await page.part("const top = 4; car([6,0,0]); tree(4,[-7,0,0]); extrude(undefined, 1, 'red');")
        assert "is not defined" in await page.part("nothing_here();")
        assert (await page.frame())[:4] == b"\x89PNG"
        assert await page._run("() => fetch('https://example.com').then(() => 'open', () => 'shut')") == "shut"
    finally:
        await page.close()


def _png(colour: str, box: tuple[int, int, int, int] | None = None) -> bytes:
    from PIL import Image, ImageDraw

    im = Image.new("RGB", (320, 180), "white")
    if box:
        ImageDraw.Draw(im).rectangle(box, fill=colour)
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def test_what_is_new_is_painted_in_and_nothing_else_is_touched():
    """Founder, 24 December: "I want to see Pyxi making it"."""
    import numpy as np

    from pyxi.studio import reveal

    before, after = reveal.opened(_png("red")), reveal.opened(_png("red", (100, 60, 220, 140)))
    frames = [np.asarray(f) for f in reveal.Strokes(before, after).frames(8)]
    red = [int((f[60:140, 100:220] == (255, 0, 0)).all(axis=2).sum()) for f in frames]
    assert len(frames) == 8 and red[1] < red[4] < red[7]
    assert (frames[-1] == np.asarray(after)).all()  # the tools are never in the picture itself
    assert (frames[4][:, :60] == 255).all()
    assert [len(list(reveal.Strokes(after, after).frames(8)))] == [1]


async def test_the_player_shows_every_stage_and_ends_on_the_picture():
    from pyxi.studio import reveal

    shown = []
    easel = SimpleNamespace(show=lambda im, **k: shown.append(im) or True)
    opening = asyncio.get_running_loop().create_future()
    p = reveal.Performer(easel, opening)
    p.add(_png("red", (10, 10, 90, 90)))
    p.add(b"not a picture")
    p.add(_png("red", (10, 10, 200, 90)))
    opening.set_result(True)
    await p.finish()
    assert len(shown) > 6 and shown.count(b"not a picture") == 1
    assert shown[-1].getpixel((150, 50)) == (255, 0, 0)


@pytest.mark.browser
async def test_a_part_comes_with_the_moments_inside_it():
    from pyxi.studio.page import StudioPage

    page = await StudioPage().open()
    try:
        assert not await page.part("stage({size:10,floor:'#889'}); chessboard([0,0,0]);")
        board = await page.steps()
        assert len(board) >= 3 and all(jpeg[:2] == b"\xff\xd8" for _, jpeg in board) and not any(moved for moved, _ in board)
        assert not await page.part("for (let i = 0; i < 40; i++) { c.fillStyle = 'red'; c.fillRect(i * 30, 20, 20, 20); }")
        assert len(await page.steps()) == 4 and await page.steps() == []
    finally:
        await page.close()
