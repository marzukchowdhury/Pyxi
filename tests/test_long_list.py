"""The whole of a long list, in the background (companion/longlist.py), and three faults seen
in the same recording of 27 December: marks drawn on the wrong rows, a pick dropped from a card
without a word, and a bookmark in plain view that "didn't open"."""

from __future__ import annotations

import time
import types

import pytest
from PIL import Image

from pyxi.companion import answers, longlist
from pyxi.companion.brain import bookmark_named, open_request, where_kept
from pyxi.companion.longlist import Entry, Listing
from pyxi.companion.notes import build_answer, step_rect, target_rect
from pyxi.screen import ScreenContext, UIElement, WindowInfo
from test_audit_pointer import line
from test_brain_and_server import make_brain

URL = "https://list.example.com/projects"


def rows(n: int, start: int = 0) -> list[dict]:
    return [
        {"id": i, "name": f"team{i}/project-{i}", "description": f"Tool number {i} for spreadsheets and charts", "stars": i, "url": f"https://code.example.com/{i}", "added": "2026-01-02"}
        for i in range(start, start + n)
    ]


# ------------------------------------------------------------------ reading
def test_the_list_is_found_in_what_the_page_was_sent():
    page = " ".join(f"project-{i}" for i in range(60))
    menu = [{"title": f"Menu {i}", "href": f"/{i}"} for i in range(6)]
    got = longlist.from_data([(URL + "/menu.json", menu), (URL + "/data.json", {"meta": {}, "rows": rows(3000)})], page)
    assert len(got) == 3000 and got[7].name == "team7/project-7" and got[7].url == "https://code.example.com/7"
    assert "spreadsheets" in got[7].text and "2026-01-02" not in got[7].text


def test_pages_of_one_list_are_put_together_and_repeats_are_not_counted_twice():
    page = " ".join(f"project-{i}" for i in range(60))
    sent = [(f"{URL}/api?page=1", rows(50)), (f"{URL}/api?page=2", rows(50, 50)), (f"{URL}/api?page=2", rows(50, 50))]
    assert len(longlist.from_data(sent, page)) == 100


def test_data_that_is_not_what_the_page_shows_is_not_the_list():
    assert longlist.from_data([(URL + "/other.json", rows(500))], "Nothing of the kind is on this page") == []


def test_the_count_that_is_said_is_the_count_that_was_read():
    some = [Entry(str(i), "") for i in range(800)]
    assert Listing(some, 800, True).counted() == "all 800"
    assert Listing(some, 5966, False).counted() == "the first 800 of about 5,966"
    assert Listing(some, 0, True).counted() == "800 entries"  # the page never said how many
    assert longlist.total_said("Projects\n5,966 repos, updated today\n") == 5966
    assert longlist.total_said("100 papers everyone who works with databases should read before they start on a new one\n") == 0


def test_the_closest_are_weighed_over_the_whole_list():
    entries = [Entry(f"p{i}", "A tool for spreadsheets") for i in range(5000)]
    entries[4321] = Entry("whisperer", "Speech to text for a voice assistant")
    near = longlist.closest(entries, "projects for building a voice assistant", ["speech to text"])
    assert near[0].name == "whisperer" and len(near) <= longlist.CLOSELY


def test_an_entry_with_no_address_gets_the_one_the_page_links_its_rows_by():
    entries = [Entry(f"team{i}/project-{i}", "x", "https://own.example.com" if i == 3 else "") for i in range(50)] + [Entry("A name in words", "x")]
    page = [f"https://code.example.com/team{i}/project-{i}?from=list" for i in range(8)] + ["https://list.example.com/about"]
    got = longlist.with_addresses(entries, page)
    assert got[40].url == "https://code.example.com/team40/project-40" and got[3].url == "https://own.example.com"
    assert got[-1].url == ""
    asked = [f"https://list.example.com/?page=team{i}%2Fproject-{i}" for i in range(8)]
    assert longlist.with_addresses(entries, asked)[40].url == "https://list.example.com/?page=team40/project-40"
    # Too few of them, or none: an address is never guessed.
    assert longlist.with_addresses(entries, page[:3])[40].url == "" and longlist.with_addresses(entries, [])[40].url == ""


# ------------------------------------------------------------------ choosing
async def _chosen(monkeypatch, reply, near):
    from pyxi.companion import shopper

    async def ask(llm, system, text, spent):
        return reply

    monkeypatch.setattr(shopper, "_ask", ask)
    return await longlist.choose(None, "voice", near, 8, [])


async def test_names_and_links_come_from_the_list_never_from_the_model(monkeypatch):
    near = [Entry("one", "a", "https://code.example.com/1"), Entry("two", "b", "https://code.example.com/2")]
    picks = await _chosen(
        monkeypatch,
        {"picks": [{"id": 2, "why": "Fits — well.", "url": "https://evil.example"}, {"id": 2, "why": "again"}, {"id": 0}, {"id": 99}, {"id": "x"}, {}]},
        near,
    )
    assert [(e.name, e.url, why) for e, why in picks] == [("two", "https://code.example.com/2", "Fits, well")]
    with pytest.raises(RuntimeError):
        await _chosen(monkeypatch, None, near)


# ------------------------------------------------------------------ the job
def _set_up(settings, monkeypatch, listing, picks):
    brain, rec = make_brain(settings)

    async def public(url):
        return "10.0.0" not in url

    async def no_browser(b):
        return types.SimpleNamespace(close=_nothing)

    async def read(browser, url, status):
        return listing

    async def choose(llm, need, near, want, spent):
        return picks

    monkeypatch.setattr(answers, "_public", public)
    monkeypatch.setattr(longlist, "_open", no_browser)
    monkeypatch.setattr(longlist, "read_list", read)
    monkeypatch.setattr(longlist, "choose", choose)
    said: list[str] = []

    async def say(text, **kw):
        said.append(text)

    brain._say_when_free = say
    return brain, rec, said


async def _nothing():
    return None


async def test_the_short_list_comes_up_on_a_card_with_the_true_count(settings, monkeypatch):
    entries = [Entry(f"team/p{i}", "voice assistant part", f"https://code.example.com/{i}") for i in range(5966)]
    brain, rec, said = _set_up(settings, monkeypatch, Listing(entries, 5966, True), [(entries[3], "Turns speech into text"), (entries[9], "Wake words")])
    note = await longlist.handle(brain, "go_through_list", {"need": "useful for a voice assistant", "url": URL})
    assert note is None or "not started" not in note
    await brain._longlist_task
    [shown] = rec.of("answer")
    assert shown["card"]["facts"] == ["team/p3: Turns speech into text", "team/p9: Wake words"]
    assert "all 5,966" in shown["card"]["title"]
    assert [s["url"] for s in shown["card"]["sources"]] == ["https://code.example.com/3", "https://code.example.com/9"]
    import asyncio

    await asyncio.sleep(0)
    assert said and said[0].startswith("I went through all 5,966")


async def test_a_list_it_cant_read_is_said_as_that(settings, monkeypatch):
    brain, rec, said = _set_up(settings, monkeypatch, Listing([Entry("a", "b")], 0, False), [])
    await longlist.handle(brain, "go_through_list", {"need": "useful for a voice assistant", "url": URL})
    await brain._longlist_task
    import asyncio

    await asyncio.sleep(0)
    assert not rec.of("answer") and "couldn't read the list" in said[0]


async def test_it_does_not_start_without_a_page_or_on_a_private_one(settings, monkeypatch):
    brain, _, _ = _set_up(settings, monkeypatch, Listing(), [])
    assert "not started" in await longlist.handle(brain, "go_through_list", {"need": "useful for voice", "url": "http://10.0.0.5/list"})

    async def none(b, given):
        return ""

    monkeypatch.setattr(longlist, "_page_address", none)
    assert "not started" in await longlist.handle(brain, "go_through_list", {"need": "useful for voice"})


# ------------------------------------------------------------------ told beside their words
def _in(app: str):
    return types.SimpleNamespace(_ctx=types.SimpleNamespace(window=WindowInfo("A list", app, (0, 0, 9, 9), 7)))


def test_all_of_a_list_on_a_page_is_told_from_everything_else():
    for asked in (
        "can you go through all of them, take your time and let me know",
        "Go through all the repos and tell me which suit my project",
        "check every one of these and pick the best",
        "look through the whole list",
    ):
        assert longlist.for_turn(_in("chrome.exe"), asked), asked
    for asked in ("go through all my emails", "go through all of the unread messages", "close all the tabs", "what is this page about?", "which of these three is best?", ""):
        assert not longlist.for_turn(_in("chrome.exe"), asked), asked
    assert not longlist.for_turn(_in("EXCEL.EXE"), "go through all of them")
    assert not longlist.for_turn(types.SimpleNamespace(), "go through all of them")


# ------------------------------------------------------------------ marks go to the words
LINES = ["Photoshop plugin that removes a background", "OpenUltron assistant that answers by voice", "Tiny database for the browser"]


def screen(names=LINES, text=LINES) -> ScreenContext:
    els = [UIElement(i + 1, n, "ListItem", (100, 200 + 60 * i, 800, 50), 1, 1) for i, n in enumerate(names)]
    words = [line(t, (110, 210 + 60 * i, 700, 24), 50 + i) for i, t in enumerate(text)]
    return ScreenContext(time.time(), WindowInfo("List - Chrome", "chrome.exe", (0, 0, 1600, 900), 7), els, Image.new("RGB", (1600, 900)), text=words)


def test_a_row_quoted_with_another_rows_id_is_marked_where_its_words_are():
    for mark in (target_rect, step_rect):
        got = mark(screen(), {"element_id": 1, "quote": "OpenUltron assistant that answers by voice"})
        assert got and 260 <= got[1] <= 310, (mark.__name__, got)
    assert 260 <= target_rect(screen(), {"element_id": 1, "quote": "OpenUltron"})[1] <= 310


def test_words_that_are_nowhere_on_screen_are_not_marked_on_another_row():
    assert target_rect(screen(), {"element_id": 1, "quote": "Speech recognition toolkit for phones"}) is None


def test_the_right_control_keeps_its_mark():
    """Its words not read by OCR, or a word that is on screen elsewhere too: it stays put."""
    ctx = screen(names=["Save", "Save as", "Close"], text=["", "Save it somewhere else", ""])
    assert target_rect(ctx, {"element_id": 1, "quote": "Save"})[1] in range(200, 251)
    assert target_rect(ctx, {"element_id": 3, "quote": "x"}) == (100, 320, 800, 50)
    assert target_rect(ctx, {"element_id": 3}) == (100, 320, 800, 50)


def test_no_pick_on_an_answer_card_is_dropped():
    card = build_answer({"title": "Voice projects", "facts": [f"Project {i} hears you" for i in range(1, 6)]})
    assert len(card.facts) == 5


# ------------------------------------------------------------------ bookmarks
def bar() -> ScreenContext:
    names = [("Back", 10, 40), ("Work", 60, 80), ("Starwire", 150, 80), ("News", 240, 80), ("Recipes", 330, 80)]
    els = [UIElement(i, n, "Button", (x, 90, 70, 28), 1, 1) for i, (n, x, _) in enumerate(names, 1)]
    els.append(UIElement(20, "Starwire", "Hyperlink", (300, 600, 90, 20), 1, 1))  # the same name, on the page
    return ScreenContext(time.time(), WindowInfo("New Tab - Chrome", "chrome.exe", (0, 0, 1600, 900), 7), els, Image.new("RGB", (1600, 900)))


def test_a_bookmark_is_found_by_its_name_or_near_it():
    for heard in ("Starwire", "starwire", "Star Wire", "Starwyre"):
        assert bookmark_named(bar(), heard).id == 3, heard
    assert bookmark_named(bar(), "Calendar") is None and bookmark_named(bar(), "") is None


def test_where_a_thing_is_kept_is_not_part_of_its_name():
    assert where_kept("Starwire from my bookmarks") == ("Starwire", "bookmarks")
    assert where_kept("Recipes in the bookmarks bar") == ("Recipes", "bookmarks")
    assert where_kept("Steam on my desktop") == ("Steam", "")
    assert where_kept("my bookmarks") == ("my bookmarks", "") and where_kept("Remote Desktop") == ("Remote Desktop", "")
    assert where_kept(open_request("Can you open Starwire from my bookmarks?")) == ("Starwire", "bookmarks")


async def test_a_bookmark_is_pressed_and_not_looked_for_as_a_program(settings, monkeypatch):
    from pyxi import hands
    from pyxi.companion import brain as brain_mod
    from pyxi.screen import press

    brain, _ = make_brain(settings)
    brain._ctx, brain._user_text = bar(), "Can you open Starwire from my bookmarks?"
    pressed: list[str] = []

    async def program(name):
        pytest.fail(f"looked for a program called {name}")

    monkeypatch.setattr(brain_mod, "open_app", program)
    monkeypatch.setattr(hands, "acted", lambda *a, **k: None)
    monkeypatch.setattr(press, "press", lambda t: pressed.append(t.name) or types.SimpleNamespace(how="invoke"))
    assert await brain._open_bookmark("Starwire") is None and pressed == ["Starwire"]
    assert "no bookmark called" in await brain._open_bookmark("Calendar")
    monkeypatch.setattr(press, "press", lambda t: None)
    assert "didn't take the press" in await brain._open_bookmark("Starwire")
