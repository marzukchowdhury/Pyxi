"""Asked to go to something on screen, Pyxi presses it (companion/pressit.py).

Live, 27 December, on a social site: "Can you go to my profile?" got a pointer on the name and
"Clicking it for you", twice, and nothing was ever clicked.
"""

from __future__ import annotations

import pytest
from PIL import Image

from conftest import fake_context
from pyxi.companion import pressit
from pyxi.companion.brain import undone_promise
from pyxi.screen import UIElement
from test_audit_pointer import Scripted, line
from test_brain_and_server import make_brain

SAYS = "Your profile's the top item in the sidebar. Clicking it for you."


@pytest.fixture
def site(settings, monkeypatch):
    """A page with a sidebar; what is pressed is written down, and the page changes when it is."""

    def make(*turns, takes=("click",), changes=True, front=42):
        brain, _rec = make_brain(settings, llm=(llm := Scripted(*turns)))
        ctx = fake_context()
        ctx.elements = [
            UIElement(1, "Alex Morgan", "Hyperlink", (10, 90, 200, 30)),
            UIElement(2, "Marketplace", "Hyperlink", (10, 130, 200, 30)),
            UIElement(3, "Delete account", "Button", (10, 170, 200, 30)),
            UIElement(4, "Dark mode", "CheckBox", (10, 210, 200, 30)),
            UIElement(5, "Follow", "Button", (10, 250, 200, 30)),
            UIElement(6, "Account", "Button", (900, 10, 40, 40)),
            UIElement(7, "Settings and privacy", "Hyperlink", (900, 60, 200, 30)),
        ]
        ctx.text = [line("Alex Morgan", (44, 96, 90, 14), 60)]
        ctx.window.hwnd = 42
        brain.prompts = llm.prompts
        pressed: list[tuple[str, str]] = []

        looked = [0]  # how many presses the last look had seen

        async def capture(*a, **k):
            looked[0] = len(pressed)
            return ctx

        async def press(hwnd, item, verb):
            pressed.append((item.name, item.role))
            return verb in takes

        async def view(rect):
            return Image.new("RGB", (60, 60), "black" if changes and len(pressed) > looked[0] else "white")

        monkeypatch.setattr(brain, "_capture", capture)
        monkeypatch.setattr(brain, "_press_numbered", press)
        monkeypatch.setattr(brain, "_view_of", view)
        monkeypatch.setattr(brain, "_view_window", lambda: front)
        return brain, pressed

    return make


def point(**args):
    return ("point", {"label": "Your profile", **args})


@pytest.mark.parametrize(
    "words",
    [
        "Can you go to my Facebook profile for me?",
        "Can you go to my Facebook profile? Please.",
        "Pyxi, open my profile",
        "take me to my profile please",
        "click on my name",
        "Okay, now go back to the inbox",
        "just open Dana's email",
        "could you please switch to the Reels tab",
    ],
)
def test_words_that_ask_for_a_press(words):
    assert pressit.asks(words), words


@pytest.mark.parametrize(
    "words",
    [
        "Where is my profile?",
        "How do I go to my profile?",
        "Show me where to click",
        "What is this?",
        "Can you explain how to open my profile?",
        "Which one should I click?",
        "Point at the profile link",
        "Don't click it, just tell me about my profile",
        "Is this good to go to?",
        "",
    ],
)
def test_words_that_do_not(words):
    assert not pressit.asks(words), words


def test_what_pyxi_says_about_pressing():
    assert pressit.says([SAYS]) == "Clicking it for you."
    for said in ("I'll open it now.", "Sure, opening your profile.", "Let me click that."):
        assert pressit.says([said]), said
    for said in ("Clicking it opens the menu.", "You can click it here.", "Want me to open it?", "It's right here.", "I can't open that one."):
        assert not pressit.says([said]), said


async def test_go_to_my_profile_is_a_press(site):
    for words, args in (("Can you go to my profile for me?", {"quote": "Alex Morgan"}), ("Can you go to my profile? Please.", {"element_id": 1})):
        brain, pressed = site([("say", {"text": SAYS}), point(**args)])
        await brain.turn(words)
        assert pressed == [("Alex Morgan", "Hyperlink")], words
        calls = brain.turns.recent(1)[0]["tool_calls"]
        assert [c["tool"] for c in calls] == ["say", "point", "click"]
        assert len(brain.prompts) == 1  # one round: nothing more to say or do


async def test_where_is_it_is_only_shown(site):
    for words in ("Where is my profile?", "How do I get to my profile?", "What is this?"):
        brain, pressed = site([("say", {"text": "Right here."}), point(element_id=1, press=True)])
        await brain.turn(words)
        assert pressed == [], words


async def test_in_guide_mode_it_is_only_shown(site):
    brain, pressed = site([("say", {"text": "Click your name here."}), point(element_id=1)])
    brain.guide_mode.set(True)
    await brain.turn("go to my profile")
    assert pressed == []


async def test_what_can_not_be_taken_back_keeps_its_card(site):
    for n, words in ((3, "click delete account"), (5, "press follow")):
        brain, pressed = site([("say", {"text": "Clicking it."}), point(element_id=n)], [("say", {"text": "That one needs your OK."})])
        await brain.turn(words)
        assert pressed == [], words
        assert "NOT pressed" in brain.prompts[1], words


async def test_a_link_that_took_the_press_and_did_nothing_is_clicked(site):
    brain, pressed = site([("say", {"text": SAYS}), point(element_id=1)], changes=False)
    await brain.turn("go to my profile")
    assert pressed == [("Alex Morgan", "Hyperlink"), ("Alex Morgan", "ScreenText")]
    # A switch is never pressed twice: that would turn it back.
    brain, pressed = site([("say", {"text": "Okay."}), point(element_id=4)], changes=False)
    await brain.turn("press dark mode in the sidebar for me, it is the fourth")
    assert pressed == [("Dark mode", "CheckBox")]


async def test_a_press_that_fails_is_heard_about(site):
    brain, pressed = site([("say", {"text": SAYS}), point(element_id=1)], [("say", {"text": "I couldn't click it."})], takes=())
    await brain.turn("go to my profile")
    assert len(pressed) == 1 and "NOT pressed" in brain.prompts[1]
    assert not any(c["tool"] == "click" for c in brain.turns.recent(1)[0]["tool_calls"])


async def test_more_than_getting_there_goes_on(site):
    brain, pressed = site([("say", {"text": SAYS}), point(element_id=1)], [("say", {"text": "Here's your latest photo."})])
    await brain.turn("go to my profile and find my latest photo")
    assert pressed == [("Alex Morgan", "Hyperlink")]
    assert "pressed 'Alex Morgan' for them" in brain.prompts[1]


async def test_two_things_pointed_out_press_once(site):
    brain, pressed = site([("say", {"text": SAYS}), point(element_id=1), point(element_id=2)])
    await brain.turn("go to my profile")
    assert pressed == [("Alex Morgan", "Hyperlink")]


def test_a_pointer_is_not_a_promise_kept():
    calls = [{"tool": "say"}, {"tool": "point", "arguments": {"element_id": 1}}]
    assert undone_promise([SAYS], calls, "Can you go to my profile?") == ("Clicking it for you.", False)
    assert undone_promise([SAYS], [*calls, {"tool": "click"}], "Can you go to my profile?") is None
    assert undone_promise(["It's right here."], calls, "Can you go to my profile?") is None
    assert undone_promise(["I'll put a ring round it."], [{"tool": "circle"}], "Mark the total for me") is None
    assert undone_promise(["Clicking it for you."], calls, "Where is my profile?") is None


@pytest.mark.parametrize(
    ("words", "place"),
    [
        ("Can you go to settings of my Facebook account?", "settings"),
        ("Okay, now can you open Settings of my Facebook account?", "settings"),
        ("Yo, can can you go to my profile, Facebook profile?", "profile"),
        ("Pyxi, uh can you go to my Facebook profile for me?", "profile"),
        ("go back to the home page", "home"),
        ("open Dana's email", "email"),
        ("what is this?", ""),
    ],
)
def test_the_place_they_named(words, place):
    assert pressit._place(words) == place


async def test_a_menu_on_the_way_is_not_the_place(site):
    """Live: "open Settings of my account" opened the account menu and stopped there."""
    brain, pressed = site(
        [("say", {"text": "Opening your account menu, Settings is in there."}), point(element_id=6, label="Account menu", press=True)],
        [("look_again", {"seconds": 0.5})],
        [point(element_id=7, label="Settings and privacy", press=True)],
    )
    await brain.turn("Okay, now can you open Settings of my Facebook account?")
    assert [n for n, _ in pressed] == ["Account", "Settings and privacy"]
    assert "They asked for 'settings'" in brain.prompts[1]
    assert len(brain.prompts) == 3  # there: nothing more to do


async def test_no_second_press_without_a_look(site):
    for n in (6, 7):
        brain, pressed = site(
            [point(element_id=6, label="Account menu", press=True)], [point(element_id=n, label="Settings", press=True)], [("say", {"text": "One moment."})]
        )
        await brain.turn("open Settings of my account")
        assert [name for name, _ in pressed] == ["Account"]
        assert "pressed a moment ago" in brain.prompts[2]


async def test_the_way_there_has_an_end(site):
    step = [("look_again", {"seconds": 0.5}), point(element_id=6, label="Account menu", press=True)]
    brain, pressed = site([point(element_id=6, label="Account menu", press=True)], *[list(step) for _ in range(6)], [("say", {"text": "I can't find it."})])
    await brain.turn("open Settings of my account")
    assert len(pressed) <= pressit.MOST


async def test_a_window_that_came_over_it_is_not_clicked(site):
    """Live: a new window opened between the look and the press, and the click landed in it."""
    brain, pressed = site([("say", {"text": SAYS}), point(element_id=1)], [("say", {"text": "Something opened over it."})], front=77)
    await brain.turn("go to my profile")
    assert pressed == [] and "the screen changed after you looked" in brain.prompts[1]


async def test_another_page_at_that_spot_is_not_clicked(site, monkeypatch):
    brain, pressed = site([("say", {"text": SAYS}), point(element_id=1)], [("say", {"text": "The page changed."})])

    async def view(rect):
        return Image.new("RGB", (200, 30), "black")

    monkeypatch.setattr(brain, "_view_of", view)
    await brain.turn("go to my profile")
    assert pressed == [] and "isn't there any more" in brain.prompts[1]


async def test_open_the_link_that_is_there_is_a_press(site, settings):
    """Not "call open_app with 'my profile'"."""
    brain, pressed = site([("say", {"text": "Opening it."}), point(element_id=1, press=True)])
    await brain.turn("open my profile")
    assert pressed == [("Alex Morgan", "Hyperlink")]
    ctx = fake_context(app="explorer.exe", title="Program Manager")
    assert not pressit.opens(brain, {"press": True}, ctx)  # an icon on the desktop: opened by name
