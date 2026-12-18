"""One-step commands done by a control's name with no model (companion/fastpath.py): "click
Export", "turn off the metronome", "switch to Notepad", "where is Undo". Only when exactly
one control fits, and never for anything that sends, deletes, pays or closes. Nothing real
is touched: a pretend window and pretend windows."""

from __future__ import annotations

import contextlib

import pytest

from pyxi.companion import fastpath
from pyxi.companion.fastpath import Ask, Desk, parse
from pyxi.screen.control import Controls, Live, closeness
from test_answer_card import Scripted, make_brain, say

PRESS = frozenset({"Invoke"})
TICK = frozenset({"Toggle"})
ROW = frozenset({"SelectionItem"})


class Window:
    """Controls that answer as an app would, and what was done to them."""

    def __init__(self, *found: Live, front: bool = True) -> None:
        self.found, self.front = list(found), front
        self.did: list[tuple[str, str]] = []

    @contextlib.contextmanager
    def thread(self):
        yield

    def roots(self, hwnd):
        return [hwnd] if self.front else []

    def search(self, roots, name, role=""):
        if name:
            return [f for f in self.found if closeness(name, f.name) is not None]
        return [f for f in self.found if f.role == role]

    def refresh(self, live):
        return live

    def do(self, live, way):
        self.did.append((live.name, way))
        if way == "toggle":
            live.on = not live.on
        elif way == "select":
            live.on = True

    def in_front(self, hwnd):
        return ""

    def blocked(self, live):
        return False


def button(name, **kw):
    return Live(name, "Button", (100, 100, 80, 30), patterns=PRESS, **kw)


def switch(name, on):
    return Live(name, "Button", (300, 100, 40, 20), patterns=TICK, on=on)


def desk(*found, windows=(), front=True):
    win = Window(*found, front=front)
    focused: list[int] = []
    d = Desk(7, Controls(backend=win), lambda: list(windows), lambda h: focused.append(h) or True)
    return d, win, focused


# ---------------------------------------------------------------- what counts as one step
@pytest.mark.parametrize(
    ("text", "verb", "what"),
    [
        ("Can you turn off the metronome here?", "off", "metronome"),
        ("turn the metronome button on", "on", "metronome"),
        ("Pyxi, click Export.", "click", "Export"),
        ("press the Display tab", "click", "Display"),
        ("hit play", "click", "play"),
        ("switch over to Notepad", "switch", "Notepad"),
        ("go back to Chrome please", "switch", "Chrome"),
        ("where's the undo button?", "where", "undo"),
        ("Where is Track Settings", "where", "Track Settings"),
        ("disable autoplay", "off", "autoplay"),
        ("tick Remember me", "on", "Remember me"),
        ("click Help and support", "click", "Help & support"),
    ],
)
def test_a_one_step_command_is_read_as_its_verb_and_its_control(text, verb, what):
    assert parse(text) == Ask(verb, what)


@pytest.mark.parametrize(
    "text",
    [
        "click that",  # only the screen says which
        "click the second one",
        "click Export and then save it",  # more than one step
        "click Export and Import and Save",
        "click send",  # sends: the model and its confirm card
        "press delete",
        "click Pay now",
        "click Post",
        "close the window",
        "click close",
        "press enter",  # a key, not a control
        "turn off my computer",
        "turn off wifi",
        "what's the weather in Toronto",
        "go to settings",  # a place to go: the model's
        "why did the build fail",
        "click on the big blue button in the top right corner next to the share icon",
    ],
)
def test_anything_more_or_anything_risky_is_left_to_the_model(text):
    assert parse(text) is None


# ---------------------------------------------------------------- finding the one control
async def test_the_one_control_with_that_name_is_pressed():
    d, win, _ = desk(button("Export"), button("Import"))
    done = await fastpath.run(d, Ask("click", "export"))
    assert done is not None and done.tool == "click"
    assert win.did == [("Export", "invoke")]
    assert done.line == "Pressed Export."


async def test_a_name_that_starts_with_the_words_will_do_but_one_that_only_has_them_inside_will_not():
    row = Live("Display. Monitors, brightness, night light", "ListItem", (0, 0, 900, 60), patterns=ROW)
    d, win, _ = desk(row)
    done = await fastpath.run(d, Ask("click", "display"))
    assert done is not None and win.did == [(row.name, "select")]
    assert done.line == "Pressed Display."
    d, win, _ = desk(button("Advanced display settings"))
    assert await fastpath.run(d, Ask("click", "display")) is None
    assert win.did == []


async def test_two_controls_that_fit_as_well_as_each_other_are_left_to_the_model():
    d, win, _ = desk(button("Play"), Live("Play", "Button", (500, 500, 80, 30), patterns=PRESS))
    assert await fastpath.run(d, Ask("click", "play")) is None
    assert win.did == []


async def test_a_control_whose_own_name_is_risky_is_never_pressed_fast():
    d, win, _ = desk(button("Export and delete original"))
    assert await fastpath.run(d, Ask("click", "export")) is None
    assert win.did == []


async def test_a_greyed_out_or_hidden_control_is_left_to_the_model():
    d, _, _ = desk(button("Export", enabled=False))
    assert await fastpath.run(d, Ask("click", "export")) is None
    d, _, _ = desk(button("Export", offscreen=True))
    assert await fastpath.run(d, Ask("click", "export")) is None


async def test_nothing_is_done_in_a_window_that_is_not_in_front():
    d, _, _ = desk(button("Export"), front=False)
    assert await fastpath.run(d, Ask("click", "export")) is None


async def test_a_switch_is_turned_off_and_one_already_off_is_only_said_so():
    metronome = switch("Metronome", on=True)
    d, win, _ = desk(metronome)
    done = await fastpath.run(d, Ask("off", "metronome"))
    assert done is not None and metronome.on is False
    assert done.line == "Metronome's off."
    done = await fastpath.run(d, Ask("off", "metronome"))
    assert done is not None and done.line == "Metronome was already off."
    assert win.did == [("Metronome", "toggle")]


async def test_turning_off_a_plain_button_with_no_switch_in_it_is_left_to_the_model():
    d, win, _ = desk(button("Metronome"))
    assert await fastpath.run(d, Ask("off", "metronome")) is None
    assert win.did == []


async def test_switching_to_an_open_window_brings_it_forward_and_starts_nothing():
    open_now = [(11, "Untitled - Notepad", r"C:\Windows\notepad.exe"), (12, "Inbox - Google Chrome", "chrome.exe")]
    d, _, focused = desk(windows=open_now)
    done = await fastpath.run(d, Ask("switch", "notepad"))
    assert done is not None and done.tool == "focus" and focused == [11]


async def test_switching_to_something_that_is_no_window_presses_the_tab_of_that_name():
    tab = Live("Sound", "TabItem", (0, 0, 80, 30), patterns=ROW)
    d, win, focused = desk(tab)
    done = await fastpath.run(d, Ask("switch", "sound"))
    assert done is not None and win.did == [("Sound", "select")] and focused == []


async def test_where_is_points_at_the_control_and_presses_nothing():
    d, win, _ = desk(Live("Undo", "Button", (40, 50, 30, 30), patterns=PRESS))
    done = await fastpath.run(d, Ask("where", "undo"))
    assert done is not None and done.mark == (40, 50, 30, 30)
    assert win.did == []


async def test_a_search_that_takes_too_long_is_given_up_and_nothing_is_pressed(monkeypatch):
    import time

    d, win, _ = desk(button("Export"))
    real = win.search

    def slow(roots, name, role=""):
        time.sleep(0.4)
        return real(roots, name, role)

    win.search = slow
    monkeypatch.setattr(fastpath, "FIND_S", 0.1)
    assert await fastpath.run(d, Ask("click", "export")) is None
    time.sleep(0.5)  # the search finishes on its own thread, and still presses nothing
    assert win.did == []


async def test_an_and_said_for_an_ampersand_finds_the_control_spelled_either_way():
    d, win, _ = desk(Live("Help & support", "MenuItem", (0, 0, 300, 40), patterns=PRESS))
    assert await fastpath.run(d, parse("click help and support")) is not None
    d, win, _ = desk(Live("Sounds and devices", "MenuItem", (0, 0, 300, 40), patterns=PRESS))
    assert await fastpath.run(d, parse("click sounds and devices")) is not None
    assert win.did == [("Sounds and devices", "invoke")]


# ---------------------------------------------------------------- in a turn
async def test_a_one_step_command_is_done_with_no_model_and_timed(settings):
    llm = Scripted([say("I'd have looked first.")])
    brain, _ = make_brain(settings, llm)
    metronome = switch("Metronome", on=True)
    d, _, _ = desk(metronome)
    brain._desk = lambda: d
    await brain.turn("Can you turn off the metronome here?")
    assert metronome.on is False
    assert llm.prompts == []  # no model call at all
    assert brain.last_speed["first"] == "toggle"
    assert any(c["tool"] == "toggle" for c in brain._calls)


async def test_a_command_the_fast_path_cannot_be_sure_of_goes_to_the_model(settings):
    llm = Scripted([say("Which Play do you mean?")])
    brain, _ = make_brain(settings, llm)
    d, win, _ = desk(button("Play"), Live("Play", "Button", (500, 500, 80, 30), patterns=PRESS))
    brain._desk = lambda: d
    await brain.turn("hit play")
    assert win.did == []
    assert len(llm.prompts) == 1


async def test_a_pretend_screen_never_gets_the_real_desk(settings):
    brain, _ = make_brain(settings)
    assert brain._desk() is None  # tests and replays never press anything on this PC
