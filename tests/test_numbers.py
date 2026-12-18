"""'Show numbers', then 'click 3', with no model."""

from __future__ import annotations

import pytest

from pyxi.companion import numbers
from pyxi.screen.context import ScreenContext, UIElement, WindowInfo
from test_fast_paths import Typist, desk  # noqa: F401  (the fixture)


@pytest.mark.parametrize(
    ("words", "showing", "want"),
    [
        ("show numbers", False, ("show", 0, "click")),
        ("Show me the numbers on this page", False, ("show", 0, "click")),
        ("number the buttons", False, ("show", 0, "click")),
        ("hide numbers", True, ("hide", 0, "click")),
        ("click 3", True, ("pick", 3, "click")),
        ("Pyxi, click number twelve please.", True, ("pick", 12, "click")),
        ("7", True, ("pick", 7, "click")),
        ("twenty-one", True, ("pick", 21, "click")),
        ("double click 4", True, ("pick", 4, "double")),
        ("right-click seven", True, ("pick", 7, "right")),
    ],
)
def test_numbers_are_read_from_the_words(words, showing, want):
    ask = numbers.parse(words, showing)
    assert ask is not None and (ask.kind, ask.n, ask.verb) == want


@pytest.mark.parametrize("words", ["click 3", "7", "hide numbers"])
def test_a_number_means_nothing_with_no_numbers_on_screen(words):
    assert numbers.parse(words, False) is None


@pytest.mark.parametrize("words", ["for", "to", "click Export", "3 more", "open 5 tabs of news"])
def test_other_words_are_not_numbers(words):
    assert numbers.parse(words, True) is None


def el(i, name, role, x, y, w=60, h=24, **more):
    return UIElement(i, name, role, (x, y, w, h), **more)


def test_controls_are_numbered_in_reading_order_once_each():
    found = numbers.numbered(
        [
            el(1, "Save", "Button", 300, 10),
            el(2, "File", "MenuItem", 10, 12),  # the same row as Save, further left
            el(3, "Save", "Text", 302, 12),  # the words on the Save button: no second number
            el(4, "Password", "Edit", 10, 80, is_password=True),
            el(5, "Export", "Button", 10, 120, enabled=False),
            el(6, "Body", "Document", 0, 0, 1900, 1000),  # the whole page
            el(7, "Search", "Edit", 10, 160),
            el(8, "Outside", "Button", 3000, 160),  # outside the window
            el(9, "Save copy", "Button", 302, 13),  # the same spot as Save
        ],
        window=(0, 0, 1920, 1080),
    )
    assert [e.id for e in found] == [2, 1, 7]


def screen(elements):
    return ScreenContext(0.0, WindowInfo("Report - Notes", "notes.exe", (0, 0, 1200, 800), 42), elements)


@pytest.fixture
def numbered(desk, monkeypatch):  # noqa: F811
    brain, _state = desk
    controls = [el(1, "Bold", "Button", 10, 10), el(2, "Italic", "Button", 80, 10), el(3, "Send", "Button", 150, 10)]
    shown = {"ctx": screen(controls)}

    async def capture(*a, **k):
        return shown["ctx"]

    monkeypatch.setattr(brain, "_capture", capture)
    pressed: list[tuple] = []

    async def press(hwnd, item, verb):
        pressed.append((hwnd, item.name, verb))
        return True

    monkeypatch.setattr(brain, "_press_numbered", press)
    said: list[str] = []
    monkeypatch.setattr(brain, "_speak", lambda text, *a, **k: said.append(text))
    brain._calls = []
    return brain, pressed, said, shown


async def test_show_numbers_then_click_one(numbered, monkeypatch):
    brain, pressed, said, _ = numbered
    assert await brain._numbers_turn(numbers.parse("show numbers", False), [])
    assert said == ["3 numbers. Say one to press it."] and brain._numbers_on()
    marks = [e for e in brain.hub.history if e["type"] == "annotate"][-1]["annotations"]
    assert [(m["kind"], m["label"]) for m in marks] == [("number", "1"), ("number", "2"), ("number", "3")]
    monkeypatch.setattr("asyncio.sleep", _no_wait)
    assert await brain._numbers_turn(numbers.parse("click 2", True), [])
    assert pressed == [(42, "Italic", "click")]
    assert brain._numbers_on()  # read again after the press, still on


async def _no_wait(*_a, **_k):
    return None


async def test_a_number_that_can_send_goes_to_the_model_by_name(numbered):
    brain, pressed, _said, _ = numbered
    await brain._numbers_turn(numbers.parse("show numbers", False), [])
    notes: list[str] = []
    assert not await brain._numbers_turn(numbers.parse("click 3", True), notes)
    assert pressed == [] and '"Send"' in notes[0] and "card" in notes[0]


async def test_no_such_number_and_hide(numbered):
    brain, pressed, said, _ = numbered
    await brain._numbers_turn(numbers.parse("show numbers", False), [])
    assert await brain._numbers_turn(numbers.parse("click 9", True), [])
    assert said[-1] == "There's no 9 on screen." and pressed == []
    assert await brain._numbers_turn(numbers.parse("hide numbers", True), [])
    assert not brain._numbers_on() and said[-1] == "Numbers off."


async def test_no_numbers_in_a_private_app(numbered):
    brain, _pressed, said, shown = numbered
    shown["ctx"].excluded = "private"
    assert await brain._numbers_turn(numbers.parse("show numbers", False), [])
    assert not brain._numbers_on() and "private" in said[-1]


async def test_number_words_wait_for_the_final_words(numbered):
    brain, *_ = numbered
    assert brain._to_model("show numbers") is False
    await brain._numbers_turn(numbers.parse("show numbers", False), [])
    assert brain._to_model("click 2") is False
