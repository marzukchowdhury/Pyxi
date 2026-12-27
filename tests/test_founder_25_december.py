"""What one real testing session found (25 December), each as it happened.

A 3D picture asked to be turned was tilted flat in Paint; full screen went to the wrong window;
sample data was refused as guesses; a table was emptied by the mouse for 46 seconds; and a stats
page's blank cells slid every figure after them into the wrong column."""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest

from pyxi import studio, web, windows
from pyxi.agents import source_fill
from pyxi.companion import artist, filework, wikifacts
from test_draw_picture import Easel, Model, Page
from test_draw_picture import brain as drawing_brain
from test_fast_paths import Typist, desk
from test_operator import Scripted, operator

brain, desk = drawing_brain, desk  # fixtures of those files

# ------------------------------------------------------------------ tables: every column in place
STATS = (
    "<main><table><tr><th>Season</th><th>Club</th><th>Rating</th><th>G</th><th>A</th><th>PK</th><th></th></tr>"
    "<tr><td>2011-12</td><td>Reds</td><td></td><td>50</td><td></td><td>10</td><td></td></tr>"
    "<tr><td>2019-20</td><td>Reds</td><td>8.80</td><td>25</td><td>20</td><td>5</td><td></td></tr></table></main>"
)
SPANS = (
    "<table><tr><th rowspan=2>Club</th><th rowspan=2>Season</th><th colspan=2>League</th><th colspan='2'>Cup</th></tr>"
    "<tr><th>Apps</th><th>Goals</th><th>Apps</th><th>Goals</th></tr>"
    '<tr><td rowspan="3">Reds</td><td>2004-05</td><td>7</td><td>1</td><td colspan="2">\u2014</td></tr>'
    "<tr><td>2005-06</td><td>17</td><td>6</td><td>2</td><td>1</td></tr>"
    "<tr><th>Total</th><td>24</td><td>7</td><td>2</td><td>1</td></tr>"
    "<tr><td>Blues</td><td>2006-07</td><td>26</td><td>14</td><td>2</td><td>2</td></tr></table>"
)


def test_a_blank_cell_keeps_its_column():
    text = web.prose(STATS)
    assert "Season | Club | Rating | G | A | PK" in text  # the column with nothing in it at all is gone
    assert "2011-12 | Reds | - | 50 | - | 10" in text  # ten penalties, never ten assists
    assert "2019-20 | Reds | 8.80 | 25 | 20 | 5" in text
    assert "2011-12 | Reds | - | 50 | - | 10" in web.listing(STATS)


def test_cells_drawn_over_several_rows_and_columns_stand_in_each():
    rows = web.prose(f"<main>{SPANS}</main>").splitlines()
    assert rows[0] == "Club | Season | League Apps | League Goals | Cup Apps | Cup Goals"
    assert rows[1] == "Reds | 2004-05 | 7 | 1 | \u2014 | \u2014"
    assert rows[2] == "Reds | 2005-06 | 17 | 6 | 2 | 1"
    assert rows[3] == "Reds | Total | 24 | 7 | 2 | 1"
    assert rows[4] == "Blues | 2006-07 | 26 | 14 | 2 | 2"


def test_a_table_laid_out_round_another_is_not_a_row():
    page = f"<main><table><tr><td>Menu</td><td>{SPANS}</td></tr></table><p>And here are some words after the table itself.</p></main>"
    text = web.prose(page)
    assert "Reds | 2005-06 | 17 | 6 | 2 | 1" in text and "words after the table" in text


def test_a_title_over_the_whole_table_is_one_cell_and_odd_spans_do_no_harm():
    page = "<main><table><tr><th colspan=9999>Results of the whole long season here</th></tr><tr><td>A</td><td>1</td></tr><tr><td rowspan=0>B</td><td>2</td></tr></table></main>"
    text = web.prose(page)
    assert "A | 1" in text and "B | 2" in text and text.count("Results of the whole") == 1


def test_wikipedia_is_read_as_it_is_drawn():
    page = f'<h2>Career<span class="mw-editsection">[edit]</span></h2><style>.x{{}}</style>{SPANS}<ul><li>Cup: 2005<sup>[1]</sup></li></ul>'
    text = wikifacts._section({"parse": {"text": page}})
    assert "== Career" in text and "Reds | 2004-05 | 7 | 1 | \u2014 | \u2014" in text and "* Cup: 2005" in text and "[1]" not in text
    assert "7 | 1" in wikifacts._section({"parse": {"wikitext": "{|\n|-\n| 7 || 1\n|}"}})


def test_a_season_after_the_club_is_still_the_season():
    lines = ["Club | Season | League Apps | League Assists"] + [f"Reds | {y}-{y % 100 + 1:02d} | 30 | {y % 10 + 11}" for y in range(2011, 2017)]
    cols = source_fill._read_columns("\n".join(lines))
    col = next(c for c in cols if c.stat == source_fill._stat("assists"))
    assert col.values["2013-14"] == "14"


# ------------------------------------------------------------------ a 3D picture, turned
SCENE = "//// the room\nstage({size:9});\n//// the board\nboard();"


class Turning(Page):
    async def turn(self, view):
        self.ran.append(f"turn {sorted(view.items())}")
        return [b"a moment", b"another"] if any("stage(" in r for r in self.ran) else None


@pytest.fixture
def drawn(brain, monkeypatch, tmp_path):
    monkeypatch.setattr(studio, "StudioPage", Turning)
    brain.settings = SimpleNamespace(data_dir=tmp_path / "data")
    brain.model = Model(SCENE)
    brain._ctx = None
    return brain


async def draw(b, **args):
    note = await artist.handle(b, "draw_picture", args)
    if note is None:
        await b._drawing_task
        await asyncio.sleep(0)
    return note


async def test_another_angle_is_the_same_scene_and_asks_no_model(drawn):
    await draw(drawn, what="a chess table", name="Chess table")
    asked = len(drawn.model.asked)
    assert await draw(drawn, what="the chess table", name="Chess table", view={"turn": 0, "height": 45}) is None
    assert len(drawn.model.asked) == asked  # nothing written anew: nothing in it can change
    ran = Turning.pages[-1].ran
    assert ran[:2] == ["stage({size:9});", "board();"] and "('height', 45.0)" in ran[-1]
    assert Easel.made[-1].shown[-1][1] and "from well above" in drawn.said[-1]
    # Turned again, it goes on from there; changed, it isn't turned back.
    await draw(drawn, what="", name="Chess table", view={"turn": 90})
    assert drawn._drawing.view == {"turn": 90.0, "closer": 1.0, "height": 45.0}
    drawn.model = Model("//// the board\nred();")
    await draw(drawn, what="", name="Chess table", change="a red board")
    assert Turning.pages[-1].ran[-2] == "red();" and "('turn', 90.0)" in Turning.pages[-1].ran[-1]


async def test_the_angle_is_wrong_with_nothing_more_shows_more_of_it(drawn):
    await draw(drawn, what="a chess table", name="Chess table")
    await draw(drawn, what="chess table", name="Chess table", view={})
    assert drawn._drawing.view["height"] == 45.0


async def test_a_new_picture_seen_from_above_is_a_new_picture(drawn):
    await draw(drawn, what="a chess table", name="Chess table")
    drawn.model = Model(SCENE)
    await draw(drawn, what="a red sports car", name="Car", view={"height": 80})
    assert "straight from above" in drawn._drawing.what and "car" in drawn._drawing.what


async def test_a_painting_has_no_other_side_and_is_painted_again(drawn):
    drawn.model = Model("//// the sky\nsky('#fff');")
    await draw(drawn, what="a sunset", name="Sunset")
    drawn.model = Model("//// the sky\nsky('#000');")
    await draw(drawn, what="the sunset", name="Sunset", view={"height": 80})
    assert "Show it straight from above" in str(drawn.model.asked[0])


async def test_the_picture_in_front_is_the_one_turned_even_after_a_restart(drawn):
    await draw(drawn, what="a chess table", name="Chess table")
    drawn.model = Model("//// the room\nstage({size:2});\n//// the car\ncar();")
    await draw(drawn, what="a car", name="Car")
    drawn._ctx = SimpleNamespace(window=SimpleNamespace(title="Chess table - Paint", hwnd=5))
    drawn._drawing = None  # Pyxi was restarted
    await draw(drawn, what="chess table", name="Chess table", view={"turn": 180})
    assert "board();" in Turning.pages[-1].ran and "from behind" in drawn.said[-1]


async def test_the_mouse_is_not_sent_to_tilt_a_3d_picture(drawn):
    await draw(drawn, what="a chess table", name="Chess table")
    drawn._ctx = SimpleNamespace(window=SimpleNamespace(title="Chess table - Paint", hwnd=5))
    drawn._calls = [{}]
    words = "Can you rotate it properly so I can see it properly because right now the angle is not correct?"
    note = artist.not_by_mouse(drawn, words)
    assert "not started" in note and "view" in note
    assert artist.not_by_mouse(drawn, words) is None  # said once a turn
    drawn._calls = [{}]
    assert artist.not_by_mouse(drawn, "rotate the picture 90 degrees") is None  # the flat picture itself
    assert artist.not_by_mouse(drawn, "make the brush bigger") is None
    drawn._ctx.window.title = "Holiday - Paint"  # a picture of theirs
    assert artist.not_by_mouse(drawn, words) is None


def test_what_is_kept_of_pictures_stays_small(drawn, tmp_path):
    for i in range(artist.KEPT + 5):
        artist.keep(drawn, tmp_path / f"p{i}.png", studio.Drawing("x", {"a": "b"}))
    assert len(list((tmp_path / "data" / "drawings").glob("*.json"))) == artist.KEPT
    assert artist._kept(drawn, "..\\secret") is None


@pytest.mark.browser
async def test_the_real_kit_walks_round_a_scene_and_not_round_a_painting():
    from pyxi.studio.page import StudioPage

    page = await StudioPage().open()
    try:
        assert not await page.part("sky('#fff', '#abc');")
        assert await page.turn({"height": 45}) is None
        assert not await page.part("stage({size:10, camera:[5,3,9]}); box(4,1,4,'#a33',[0,0,0]); box(30,14,0.3,'#ccc',[0,0,-4]); labels([['Box',[0,0.5,1.9]]]);")
        before = await page.frame()
        assert len(await page.turn({"turn": 180, "height": 40})) == 3
        up = await page._run("() => { const d = camera.getWorldDirection(new THREE.Vector3()); return -Math.asin(d.y) * 180 / Math.PI; }")
        assert abs(up - 40) < 2 and await page.frame() != before
        # The wall that stood behind it is now between: it steps aside.
        assert await page._run("() => { let n = 0; scene.traverse((q) => { if (q.isMesh && !q.visible) n++; }); return n; }") == 1
    finally:
        await page.close()


# ------------------------------------------------------------------ full screen
@pytest.fixture
def sized(desk, monkeypatch):
    b, state = desk
    done = []
    state["exe"], state["max"], state["covers"] = "mspaint.exe", False, False
    monkeypatch.setattr(windows, "exe_of", lambda h: "firefox.exe" if h == 42 else state["exe"])
    monkeypatch.setattr(windows, "open_windows", lambda minimized=False: [(77, "Untitled - Paint", "mspaint.exe"), (42, "News - Mozilla Firefox", "firefox.exe")])
    monkeypatch.setattr(windows, "maximized", lambda h: state["max"])
    monkeypatch.setattr(windows, "covers_screen", lambda h: state["covers"])
    monkeypatch.setattr(windows, "snap", lambda h, how: done.append((h, how)))
    return b, state, done


async def test_full_screen_after_opening_an_app_is_that_app(sized):
    b, _, done = sized
    b._opened_app, b._user_text = ("paint", time.monotonic()), "Make it full screen"
    assert await b._quick_action("keys", "fullscreen") is None
    assert done == [(77, "maximize")] and Typist.pressed == []  # the mouse was over Firefox (42)


async def test_without_an_app_just_opened_it_is_the_window_they_are_in(sized):
    b, _, done = sized
    b._opened_app, b._user_text = ("paint", time.monotonic() - 600), "Make it full screen"
    assert await b._quick_action("keys", "fullscreen") is None
    assert Typist.pressed == ["f11"] and done == []  # a browser: F11 is what people mean
    Typist.pressed = []
    b._opened_app, b._user_text = ("paint", time.monotonic()), "make this page full screen"
    assert await b._quick_action("keys", "fullscreen") is None and Typist.pressed == ["f11"]


async def test_not_the_entire_screen_is_the_window_made_large(sized):
    b, state, done = sized
    b._opened_app, state["covers"] = ("paint", time.monotonic()), True
    b._user_text = "Now make Paint fullscreen, not the entire screen."
    assert await b._quick_action("keys", "fullscreen") is None
    assert Typist.pressed == ["f11"] and done == [(77, "maximize")]  # out of full screen, then large


async def test_minimize_puts_the_window_away_whatever_its_size(sized):
    b, state, done = sized
    state["max"] = True
    assert await b._quick_action("keys", "minimize") is None and done == [(42, "minimize")]


# ------------------------------------------------------------------ a step that made it worse
async def test_a_step_that_made_it_worse_can_be_undone_when_pressed_again():
    box = []
    undo = ("act", {"actions": [{"do": "press", "text": "ctrl+z"}]})
    op = operator(Scripted(("act", {"actions": [{"do": "click", "element_id": 3}]}), undo, undo, ("done", {"ok": False, "summary": "It is as it was."})), box)
    out = await op.run("Rotate the picture so it is level.")
    assert box[0].did.count(("press", "ctrl+z")) == 1
    assert any("press ctrl+z again" in (s.note or "") for s in out.steps)


# ------------------------------------------------------------------ sample data, and clearing cells
ROWS = [["Region", "Units", "Price"]] + [["West", 40 + i, 59 + i] for i in range(8)]


def _asked(words: str, *tools: str) -> SimpleNamespace:
    return SimpleNamespace(_user_text=words, _calls=[{"tool": t} for t in tools])


def test_sample_data_is_not_sent_back_as_guesses(monkeypatch):
    monkeypatch.setattr(filework, "_read_this_turn", lambda *a: "\n\nFrom a page:\nnothing with 1 of 2 these 3 figures")
    assert filework.guessed_table(_asked("give me a sample sales data right now over here"), ROWS) is None
    assert "guesses" in filework.guessed_table(_asked("put the sales by region in here"), ROWS)
    # Real people's figures are looked up, whatever it is called; and "my test scores" are theirs.
    assert "guesses" in filework.guessed_table(_asked("a sample table of two players' real goals", "web_search"), ROWS)
    assert "guesses" in filework.guessed_table(_asked("put my test scores in a table"), ROWS)
    assert "guesses" in filework.guessed_table(_asked("a table, for example by region"), ROWS)


def test_cells_are_emptied_by_ledger_not_by_the_mouse(desk, monkeypatch):
    b, _ = desk
    b._calls = [{}]
    monkeypatch.setattr(b, "_google_in_front", lambda: "this sheet")
    task = "In the open Google Sheets spreadsheet, select the range A1:E7 (click cell A1, then Shift+click cell E7), then press Delete to clear the contents."
    assert "edit_document" in b._cleared_by_ledger(task)
    assert b._cleared_by_ledger(task) is None  # once a turn
    b._calls = [{}]
    assert b._cleared_by_ledger("In Firefox, close the four tabs to the left of the spreadsheet") is None
    assert b._cleared_by_ledger("Delete the chart on this sheet, leave the data") is None
    monkeypatch.setattr(b, "_google_in_front", lambda: None)  # not connected, or another app
    assert b._cleared_by_ledger(task) is None
