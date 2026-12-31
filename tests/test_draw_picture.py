"""Pictures Pyxi draws (pyxi/studio, companion/artist.py): written in parts, shown as they come,
mended when a part fails, changed one part at a time, and never over a drawing of theirs."""

from __future__ import annotations

import asyncio
import io
import struct
from itertools import pairwise
from types import SimpleNamespace

import pytest
from PIL import Image

from pyxi import studio
from pyxi.companion import artist
from pyxi.studio import canvas
from pyxi.studio.page import SIZE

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

    dib = canvas.as_dib(canvas.blank((4, 3)))
    assert dib[:4] == (40).to_bytes(4, "little") and len(dib) == 40 + 4 * 3 * 3
    assert Image.open(io.BytesIO(canvas.blank((4, 3)))).size == (4, 3)


REAL_EASEL = canvas.Easel


class Paint:
    """Paint as the easel meets it: reads what is offered when told to paste, and saves it."""

    def __init__(self, path, *, boxes=0, saves=True) -> None:
        self.path, self.boxes, self.saves = path, boxes, saves
        self.offered, self.on, self.pressed = None, None, []

    def offer(self, dib) -> bool:
        self.offered = dib
        return True

    def taken(self, wait_s) -> bool:
        return self.on is self.offered

    def ours(self) -> bool:
        return True

    def close(self) -> None: ...

    def press(self, combo, *, mouse_is_theirs=False) -> None:
        assert mouse_is_theirs  # a nudge of the mouse never ends a drawing
        self.pressed.append(combo)
        if combo == "ctrl+v" and not self.boxes:
            self.on = self.offered
        if combo == "ctrl+s" and self.saves:
            size = struct.unpack("<ii", self.on[4:12])
            header = b"BM" + struct.pack("<IHHI", 14 + len(self.on), 0, 0, 54)
            Image.open(io.BytesIO(header + self.on)).resize(size).save(self.path)

    def _esc(self) -> bool:
        return False


def easel_on(paint, monkeypatch):
    easel = REAL_EASEL(paint.path, (32, 18))
    easel.hwnd, easel._hands, easel._handout, easel._theirs = 7, paint, paint, []
    monkeypatch.setattr(easel, "there", lambda: True)
    monkeypatch.setattr(canvas, "_keys_free", lambda s: True)
    monkeypatch.setattr(canvas, "clip_all", lambda: [])
    monkeypatch.setattr(canvas.windows, "foreground", lambda: 7)

    def clear() -> bool:
        had, paint.boxes = paint.boxes > 0, max(0, paint.boxes - 1)
        return had

    monkeypatch.setattr(easel, "_clear_box", clear)
    return easel


def test_a_message_over_the_picture_is_cleared_and_the_stage_goes_on(tmp_path, monkeypatch):
    """Live, 24 December: "can't be inserted into Paint", the board half done behind it, and
    Pyxi said it was finished."""
    paint = Paint(tmp_path / "a.png", boxes=1)
    easel = easel_on(paint, monkeypatch)
    red = Image.new("RGB", (32, 18), "red")
    assert easel.show(red, last=True)
    assert paint.pressed == ["ctrl+v", "ctrl+v", "ctrl+s", "esc"]
    assert canvas.same_picture(paint.path, red) and not canvas.same_picture(paint.path, Image.new("RGB", (32, 18), "blue"))


def test_not_done_until_the_file_is_the_picture(tmp_path, monkeypatch):
    now = [0.0]
    monkeypatch.setattr(canvas.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(canvas.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    paint = Paint(tmp_path / "a.png", saves=False)
    paint.path.write_bytes(canvas.blank((32, 18)))
    assert not easel_on(paint, monkeypatch).show(Image.new("RGB", (32, 18), "red"), last=True)  # the caller writes the file then
    assert paint.pressed.count("ctrl+s") == 3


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

    def show(self, png, *, last=False) -> bool:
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

        def stops_with(self, job, end=None): ...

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


@pytest.mark.browser
async def test_names_stand_clear_of_each_other_and_point_where_told():
    from pyxi.studio.page import StudioPage

    page = await StudioPage().open()
    try:
        many = ", ".join(f'["Part number {i}", [{500 + i * 5}, {300 + i * 4}]]' for i in range(12))
        assert not await page.part(f"window.got = labels([{many}, ['No place'], null]);")
        got = await page._run("() => window.got")
        assert len(got) == 12 and {(g["x"], g["y"]) for g in got} == {(500 + i * 5, 300 + i * 4) for i in range(12)}
        for i, a in enumerate(got):
            x, y, w, h = a["box"]
            assert x >= 0 and y >= 0 and x + w <= SIZE[0] and y + h <= SIZE[1]
            for b in got[i + 1 :]:
                p, q, r, s = b["box"]
                assert x + w <= p or p + r <= x or y + h <= q or q + s <= y
        # A place in a 3D scene is found on the picture.
        assert not await page.part("stage({size:10}); box(4,4,4,'red',[0,0,0]);")
        assert not await page.part("window.got = labels([['Middle', [0,2,0]]]);")
        spot = (await page._run("() => window.got"))[0]
        assert abs(spot["x"] - SIZE[0] / 2) < 120 and abs(spot["y"] - SIZE[1] / 2) < 120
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


def test_a_view_that_moved_glides_and_is_not_drawn_again():
    """Live, 24 December: the chess board was finished, the view shifted a little, and pencil
    lines went all over the pieces."""
    from PIL import ImageDraw

    from pyxi.studio import reveal

    def board(shift: int, *more: tuple[int, int], back: str = "white") -> Image.Image:
        im = Image.new("RGB", (640, 360), back)
        d = ImageDraw.Draw(im)
        for x in range(8):
            for y in range(5):
                d.rectangle([80 + x * 50 + shift, 40 + y * 50 + shift // 2, 104 + x * 50 + shift, 64 + y * 50 + shift // 2], fill="black")
        for x, y in more:
            d.ellipse([x, y, x + 40, y + 40], fill="red")
        return im

    moved = reveal.Strokes(board(0), board(16))
    assert moved.moved and len(list(moved.frames(30))) == reveal.GLIDE
    # Two more things on it, or the whole of it recoloured where it stands: painted, as ever.
    added = reveal.Strokes(board(0), board(0, (500, 40), (500, 200)))
    assert not added.moved and len(list(added.frames(12))) == 12
    night = reveal.Strokes(board(0), board(0, back="skyblue"))
    assert not night.moved and night.lines < 0.002  # and no pencil over lines that are there


# ------------------------------------------------------------------ a person, sketched from a photo
def _photo(size: tuple[int, int] = (600, 700)) -> Image.Image:
    """Nobody: a pale oval with two dark spots on a grey wall."""
    from PIL import ImageDraw

    im = Image.new("RGB", size, (120, 120, 126))
    d = ImageDraw.Draw(im)
    d.ellipse((180, 130, 420, 470), fill=(214, 180, 160))
    for x in (250, 350):
        d.ellipse((x - 14, 270, x + 14, 290), fill=(30, 26, 26))
    d.rectangle((120, 480, 480, 700), fill=(40, 50, 90))
    return im


def test_a_sketch_grows_and_keeps_what_was_drawn(monkeypatch):
    import numpy as np

    from pyxi.studio import faces, pencil

    monkeypatch.setattr(faces, "find", lambda im: [(0.3, 0.2, 0.4, 0.45)])
    pages = [np.asarray(p.convert("L"), dtype=np.int16) for p in pencil.stages(_photo(), (800, 450))]
    assert len(pages) == len(artist._MOMENTS)
    for before, after in pairwise(pages):
        assert (after <= before + 1).all() and after.mean() < before.mean()  # only ever more lead
    red, _, blue = pencil.stages(_photo(), (800, 450))[-1].split()
    assert abs(np.asarray(red, dtype=int) - np.asarray(blue, dtype=int)).max() < 14  # no colour


def test_a_portrait_is_framed_on_the_face_and_a_small_one_is_left_whole():
    from pyxi.studio import pencil

    im = _photo((1000, 1000))
    near, found = pencil.framed(im, [(0.45, 0.2, 0.1, 0.12)])
    assert near.width < 400 and 0.2 < found[0][0] < 0.4
    assert pencil.framed(im, [(0.45, 0.2, 0.02, 0.02)])[0] is im
    assert pencil.framed(im, [])[0] is im


async def test_their_photo_is_sketched_with_no_model(brain, monkeypatch, tmp_path):
    from pyxi.scenes import photo

    brain._attached = photo.load_picture(_photo())
    brain.model = Model()
    assert await artist.handle(brain, "draw_picture", {"what": "a sketch of this photo", "name": "Me", "photo": "attached"}) is None
    await brain._drawing_task
    await asyncio.sleep(0)
    assert brain.settled[0]["ok"] and brain.settled[0]["cost"] == 0 and not brain.model.asked
    assert len(Easel.made[0].shown) > 30 and Easel.made[0].shown[-1][1]


async def test_no_photo_means_asking_for_one(brain, monkeypatch):
    from pyxi.companion import portrait

    note = await artist.handle(brain, "draw_picture", {"what": "my friend", "name": "x", "photo": "attached"})
    assert "nothing was drawn" in note and "photo" in note and not Easel.made

    async def several(client, **k):
        return {"query": {"pages": [{"pageprops": {"disambiguation": ""}}]}}

    monkeypatch.setattr(portrait.wikifacts, "_get", several)
    assert "which one" in await portrait.of_person("John Example")

    async def none(client, **k):
        return {"query": {"pages": [{"title": "x"}]}}

    monkeypatch.setattr(portrait.wikifacts, "_get", none)
    assert "no free photo" in await portrait.of_person("John Example")
