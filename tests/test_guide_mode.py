"""Guide mode: Pyxi shows and never does, until they say so."""

from __future__ import annotations

import pytest

from pyxi.companion import fastpath, guidemode, numbers
from pyxi.companion.guidemode import GuideMode
from test_fast_paths import Typist, desk  # noqa: F401  (the fixture)
from test_numbers import el, screen


@pytest.mark.parametrize(
    ("words", "want"),
    [
        ("guide mode", True),
        ("Turn on guide mode please", True),
        ("just show me from now on", True),
        ("Don't click anything, just show me", True),
        ("show me how, don't click anything", True),
        ("guide mode off", False),
        ("you can click again", False),
        ("do things for me again", False),
        ("just show me", None),  # one answer, not the mode
        ("show me the weather", None),
        ("show me how to make a pivot table", None),
    ],
)
def test_the_mode_is_switched_by_its_words_only(words, want):
    assert guidemode.asks(words) is want


def test_it_is_kept_across_restarts(tmp_path):
    GuideMode(tmp_path).set(True)
    assert GuideMode(tmp_path).on
    GuideMode(tmp_path).set(False)
    assert not GuideMode(tmp_path).on


def test_hands_are_refused_and_the_rest_goes_on(tmp_path):
    mode = GuideMode(tmp_path)
    assert mode.refuses("use_computer") is None  # off: nothing refused
    mode.set(True)
    for tool, action in [("use_computer", ""), ("use_tab", ""), ("arrange_windows", ""), ("quick_action", "keys"), ("quick_action", "insert")]:
        note = mode.refuses(tool, action)
        assert note and "guide" in note, (tool, action)
    for tool, action in [("web_search", ""), ("delegate", ""), ("quick_action", "open_url"), ("quick_action", "copy"), ("say", "")]:
        assert mode.refuses(tool, action) is None, (tool, action)


async def test_with_guide_mode_on_the_model_is_turned_away_from_the_mouse(desk):  # noqa: F811
    brain, _state = desk
    brain.guide_mode.set(True)
    note = await brain._act("use_computer", {"task": "click Export"})
    assert note and "guide mode is on" in note
    assert await brain._act("quick_action", {"action": "keys", "value": "zoom in"}) is not None
    assert Typist.pressed == []


async def test_with_guide_mode_on_shortcuts_go_to_the_model(desk, monkeypatch):  # noqa: F811
    brain, _state = desk
    monkeypatch.setattr(brain, "_view_window", lambda: 42)
    brain._calls = []
    brain.guide_mode.set(True)
    assert not await brain._said_keys("scroll down", None)
    assert Typist.pressed == []


async def test_with_guide_mode_on_a_number_is_pointed_at_not_pressed(desk, monkeypatch):  # noqa: F811
    brain, _state = desk
    ctx = screen([el(1, "Bold", "Button", 10, 10), el(2, "Italic", "Button", 80, 10)])

    async def capture(*a, **k):
        return ctx

    pressed: list = []

    async def press(*a):
        pressed.append(a)
        return True

    said: list[str] = []
    monkeypatch.setattr(brain, "_capture", capture)
    monkeypatch.setattr(brain, "_press_numbered", press)
    monkeypatch.setattr(brain, "_speak", lambda text, *a, **k: said.append(text))
    brain._calls = []
    brain.guide_mode.set(True)
    await brain._numbers_turn(numbers.parse("show numbers", False), [])
    assert await brain._numbers_turn(numbers.parse("click 2", True), [])
    assert pressed == [] and said[-1].startswith("That's Italic")
    point = [e for e in brain.hub.history if e["type"] == "annotate"][-1]["annotations"][0]
    assert point["kind"] == "point"


async def test_with_guide_mode_on_the_fast_path_points(desk, monkeypatch):  # noqa: F811
    brain, _state = desk
    seen: list = []

    async def run(desk_, ask):
        seen.append(ask)
        return None

    monkeypatch.setattr(brain, "_desk", lambda: object())
    monkeypatch.setattr(fastpath, "run", run)
    brain._calls = []
    brain.guide_mode.set(True)
    await brain._fast(fastpath.Ask("click", "Export"))
    assert seen == [fastpath.Ask("where", "Export")]
    assert not await brain._fast(fastpath.Ask("switch", "Notepad"))


async def test_saying_it_switches_it_with_no_model(settings):
    from test_brain_and_server import make_brain

    brain, _rec = make_brain(settings)
    await brain.turn("Turn on guide mode")
    assert brain.guide_mode.on and brain._calls[0]["tool"] == "guide_mode"
    await brain.turn("you can click again")
    assert not brain.guide_mode.on
