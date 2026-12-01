"""One recorded test session, 1 December: a walk-through that came uninvited, and one that
went the wrong way.

12. Right after another task, Pyxi said it could do that in their own tab next time, and a
    walk-through for adding its browser add-on began at once. The offer's card had been
    answered Allow within about a second of going up, two seconds after Pyxi's hands let go.
13 and 21. Asked for a site's privacy settings, step 1 was "Account menu" with the id of the
    button beside the account picture (its own name is "Menu"): the wrong menu opened. Then
    "scroll down" (framed on the whole window, so the page behind the menu scrolled), "scroll
    down again", and "scroll up" while "Settings & privacy" was on screen.
20. "Stop" answered "Nothing was running" about a walk-through, and a step drawn for one site
    has nothing to end it when the same browser window goes to another.
22b. Letters the screen's text had been misread as ("FARM FRESHE66S&COMBOS") were the words a
    mark was tied to, and a point on a card.

Every name and address here is made up.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from conftest import FakeScreen, fake_context
from pyxi import windows
from pyxi.companion import browsersetup, notes, tabwork
from pyxi.companion.notes import (
    Guide,
    aimed_scroll,
    build_card,
    goal_line,
    misnamed,
    scroll_area,
    scroll_stop,
    settings_page,
    step_rect,
    target_rect,
    two_places,
)
from pyxi.companion.tools import COMPANION_TOOLS
from pyxi.screen import UIElement, WindowInfo
from pyxi.screen.ocr import TextLine, garbled, misread_line
from test_answer_card import settle
from test_audit_guide import GOAL, Scripted, quiet, said, step
from test_brain_and_server import make_brain
from test_browserlink import Cards, _brain

PRIVACY = "open Facebook privacy settings"
CHROME = (browsersetup.BROWSERS["chrome.exe"], r"C:\Program Files\Google\Chrome\Application\chrome.exe")
CLICK = {"task": "On the page in front, press the Add to cart button and stop at the cart."}


def line(text: str, rect: tuple[int, int, int, int], id: int = 50) -> TextLine:
    x, y, w, h = rect
    words = text.split()
    each = w // max(len(words), 1)
    return TextLine(text, rect, [(wd, (x + i * each, y, each - 4, h)) for i, wd in enumerate(words)], id=id)


def marks(rec) -> list[dict]:
    return [a for e in rec.of("annotate") for a in e["annotations"]]


def steps_shown(rec) -> list[int]:
    return [g["step"] for g in rec.of("guide") if g["active"]]


def top_bar():
    """A site's top bar: three small buttons in a row, the account picture last."""
    ctx = fake_context()
    ctx.elements += [
        UIElement(7, "Menu", "Button", (1400, 20, 40, 40), 1, 1),
        UIElement(8, "Notifications", "Button", (1450, 20, 40, 40), 1, 1),
        UIElement(9, "Your profile", "Button", (1500, 20, 40, 40), 1, 1),
    ]
    return ctx


# ====================================================================== 12: nothing starts by itself
@pytest.fixture
def setups(monkeypatch) -> list[str]:
    started: list[str] = []

    async def setup(b: Any, key: str = "") -> None:
        started.append(key)

    monkeypatch.setattr(browsersetup, "setup", setup)
    monkeypatch.setattr(browsersetup, "front", lambda key="", open_windows=None: CHROME)
    return started


async def offer(brain: Any) -> None:
    brain._ctx = fake_context(app="chrome.exe", title="Cart - Shop")
    brain._user_text = "add this to my cart"
    assert await tabwork.before_fetch(brain, "use_computer", CLICK) is None


async def test_the_offer_waits_for_a_calm_moment(settings, monkeypatch, setups):
    """Live it came two seconds after the hands let go, with them still at the page."""
    monkeypatch.setattr(browsersetup, "AFTER_S", 0.2)
    monkeypatch.setattr(browsersetup, "READ_S", 0.0)

    async def held_up(make_busy, make_calm) -> None:
        brain = _brain(settings)
        cards = Cards(brain.hub, answer=None)
        make_busy(brain)
        await offer(brain)
        await asyncio.sleep(0.7)
        assert cards.asked == [] and brain.said == []  # not now
        make_calm(brain)
        for _ in range(40):
            if cards.asked:
                break
            await asyncio.sleep(0.05)
        assert len(cards.asked) == 1 and len(brain.said) == 1
        brain.hub.cancel_all()
        await brain._offer_task

    # A request is being answered (the lock every turn holds).
    lock = asyncio.Lock()
    await lock.acquire()
    await held_up(lambda b: setattr(b, "_lock", lock), lambda b: lock.release())
    # A walk-through is under way.
    await held_up(lambda b: setattr(b, "_guide", object()), lambda b: setattr(b, "_guide", None))
    # They are at the mouse or the keyboard themselves.
    idle = {"s": 0.1}

    def at_it(b) -> None:
        b.screen.input_idle_s = lambda: idle["s"]

    await held_up(at_it, lambda b: idle.update(s=5.0))
    assert setups == []


async def test_a_card_answered_before_it_could_be_read_starts_nothing(settings, monkeypatch, setups):
    """Live, Allow came within about a second of the card going up: a click that was on its
    way to something else. Firefox's question and a walk-through started on it."""
    monkeypatch.setattr(browsersetup, "AFTER_S", 0.0)
    monkeypatch.setattr(browsersetup, "READ_S", 0.4)
    brain = _brain(settings)
    cards = Cards(brain.hub, answer=True)  # the instant it goes up, and again
    await offer(brain)
    await brain._offer_task
    await asyncio.sleep(0.05)
    assert setups == [] and len(cards.asked) == 2 and len(brain.said) == 1
    assert not browsersetup._state(brain).get("declined")  # nor is it a no

    # Read, and then pressed: that is their yes.
    brain = _brain(settings)
    slow = Cards(brain.hub, answer=None)

    async def send(text: str) -> None:
        await Cards.send(slow, text)
        event = slow.events[-1]
        if event["type"] == "confirm":
            asyncio.get_running_loop().call_later(0.6, brain.hub.resolve, event["request_id"], True)

    brain.hub._clients = {"slow": send}
    await offer(brain)
    await brain._offer_task
    await asyncio.sleep(0.05)
    assert setups == ["chrome"] and len(slow.asked) == 1


async def test_a_turn_pyxi_starts_itself_never_begins_a_walk_through(settings):
    llm = Scripted(step(), [("say", {"text": "Ask me when you want to do that."})])
    brain, rec = make_brain(settings, llm=llm)
    await brain.turn("(Routine: show them how to export the report)", synthetic=True)
    assert brain._guide is None and marks(rec) == [] and steps_shown(rec) == []
    assert "a walk-through starts when they ask for one, never by itself" in llm.prompts[1]
    # One they asked for is carried on by Pyxi's own turns, as before.
    llm.turns, llm.default = [step()], step("Dark mode", 3)
    await brain.turn("guide me there")
    await brain.guide_clicked("clicked")
    assert brain._guide is not None and brain._guide.step == 2
    quiet(brain)


# ====================================================================== 13, 21a: the neighbour's id
def test_a_label_that_is_not_the_controls_name_is_caught_when_it_has_neighbours():
    ctx = top_bar()
    note = misnamed(ctx, {"element_id": 7, "label": "Account menu"}, "Account menu")
    assert note and "element 7 is named 'Menu', not 'Account menu'" in note
    assert "'Your profile' [9]" in note and "'Notifications' [8]" in note  # the real names, to pick from
    # Its own name, a name with a telling word of it, or only the kind of thing it is.
    for label in ("Menu", "Menu button", "The menu icon", "Your profile picture"):
        element = 9 if "profile" in label else 7
        assert misnamed(ctx, {"element_id": element, "label": label}, label) is None, label
    # The quote counts as its name too.
    assert misnamed(ctx, {"element_id": 9, "label": "Account", "quote": "Your profile"}, "Account") is None
    # A control with nothing beside it to take it for: the model's own name for it does no harm.
    assert misnamed(fake_context(), {"element_id": 4, "label": "Save as file"}, "Save as file") is None
    # A pane is not one of a row of controls.
    assert misnamed(fake_context(), {"element_id": 1, "label": "The window"}, "The window") is None


async def test_a_step_is_not_marked_on_the_neighbour_of_what_it_names(settings):
    wrong = [("say", {"text": "Click the account menu."}), ("guide", {"goal": PRIVACY, "element_id": 7, "label": "Account menu"})]
    right = [("say", {"text": "Click your profile picture."}), ("guide", {"goal": PRIVACY, "element_id": 9, "label": "Your profile"})]
    llm = Scripted(wrong, right)
    brain, rec = make_brain(settings, llm=llm)
    brain.screen.ctx = top_bar()
    await brain.turn("how do I change my privacy settings here?")
    assert "element 7 is named 'Menu', not 'Account menu'" in llm.prompts[1]
    assert [(m["label"], m["rect"]) for m in marks(rec)] == [("Your profile", [1500, 20, 40, 40])]
    assert steps_shown(rec) == [1]
    quiet(brain)


async def test_told_its_real_name_the_model_may_stand_by_the_control(settings):
    wrong = [("say", {"text": "Click the grid."}), ("guide", {"goal": GOAL, "element_id": 7, "label": "App grid"})]
    llm = Scripted(wrong, wrong)
    brain, rec = make_brain(settings, llm=llm)
    brain.screen.ctx = top_bar()
    await brain.turn("guide me there")
    assert len(llm.prompts) == 2 and [m["rect"] for m in marks(rec)] == [[1400, 20, 40, 40]]
    quiet(brain)


def test_words_that_are_on_screen_twice_do_not_say_which():
    ctx = fake_context()
    ctx.text = [line("Save", (200, 300, 40, 18)), line("Save", (900, 700, 40, 18), 51), line("Export", (730, 660, 54, 18), 52)]
    assert "'Save' is on screen in 2 places" in two_places(ctx, {"quote": "Save"})
    assert two_places(ctx, {"quote": "Export"}) is None
    assert two_places(ctx, {"quote": "Save", "element_id": 4}) is None  # the id says which
    assert two_places(ctx, {"quote": "Save", "box": [880, 690, 80, 40]}) is None  # so does a box


# ====================================================================== 13, 21b: a scroll is bounded
PANEL = UIElement(20, "Menu", "Group", (900, 100, 400, 700), 1, 1)
IN_PANEL = [("say", {"text": "Scroll down in the menu."}), ("guide", {"goal": PRIVACY, "action": "scroll", "direction": "down", "element_id": 20, "label": "Menu panel"})]


def test_a_scroll_that_only_names_the_list_has_nothing_to_look_for():
    ctx = fake_context()
    ctx.elements.append(PANEL)
    assert not aimed_scroll(ctx, {"element_id": 20}, "Menu panel")  # the thing that scrolls
    assert not aimed_scroll(ctx, {}, "Menu panel") and not aimed_scroll(ctx, {}, "the page")
    assert aimed_scroll(ctx, {"element_id": 20, "quote": "Recovery"}, "Menu panel")  # says what for
    assert aimed_scroll(ctx, {"element_id": 3}, "Dark mode") and aimed_scroll(ctx, {}, "Recovery")


def test_which_scroll_may_follow_a_scroll():
    def was(**more) -> Guide:
        return Guide(goal=GOAL, label="Recovery", rect=(0, 0, 10, 10), action="scroll", way="down", **more)

    assert scroll_stop(None, "down", shown_again=False, found=False) == ""
    assert scroll_stop(Guide(goal=GOAL, label="Export", rect=(0, 0, 1, 1)), "down", shown_again=False, found=False) == ""
    assert scroll_stop(was(aimed=True), "down", shown_again=False, found=False) == ""  # once more
    assert scroll_stop(was(aimed=True, again=True), "down", shown_again=False, found=False) == "more"
    assert scroll_stop(was(), "down", shown_again=False, found=False) == "more"  # nothing to look for
    assert scroll_stop(was(), "down", shown_again=True, found=False) == ""  # "where is it?"
    assert scroll_stop(was(), "down", shown_again=False, found=True) == ""  # that one worked: a new one
    for kind in (was(aimed=True), was(), was(aimed=True, again=True)):
        assert scroll_stop(kind, "up", shown_again=True, found=True) == "back"  # never


def test_a_scroll_in_a_panel_is_framed_on_the_panel():
    """Live it was framed on the whole window, and they scrolled the page behind the menu."""
    ctx = fake_context()
    ctx.elements.append(PANEL)
    assert scroll_area(ctx, 20, PANEL.rect) == (900, 100, 400, 700)
    assert scroll_area(ctx, None, (900, 100, 400, 700)) == (900, 100, 400, 700)  # given as a box
    assert scroll_area(ctx, None, (900, 100, 400, 2000)) == (900, 100, 400, 800)  # the part on screen
    assert scroll_area(ctx, None, (0, 0, 1600, 900)) == (0, 0, 1600, 900)


async def test_a_scroll_with_nothing_to_look_for_is_not_asked_twice(settings):
    again = [("say", {"text": "Scroll down in the menu again."}), ("guide", {"goal": PRIVACY, "action": "scroll", "direction": "down", "box": [900, 100, 400, 700], "label": "Menu list"})]
    llm = Scripted(IN_PANEL, again, [("say", {"text": "I can't see it in this menu, shall I open the page itself?"})])
    brain, rec = make_brain(settings, llm=llm)
    brain.screen.ctx.elements.append(PANEL)
    brain.screen.foreground_title = lambda: "Settings - App"
    await brain.turn("how do I change my privacy settings here?")
    assert marks(rec)[-1]["rect"] == [900, 100, 400, 700]
    assert brain._guide.way == "down" and not brain._guide.aimed and brain._guide.words == ""
    await brain.guide_clicked("seen")
    note = llm.prompts[2]
    assert "they scrolled down already and it did not come into view" in note and "Don't call guide" in note
    # And the way out: the page has an address of its own.
    assert "https://www.facebook.com/settings/?tab=privacy" in note and "quick_action open_url" in note
    assert steps_shown(rec) == [1] and brain._guide is None and rec.of("guide")[-1]["active"] is False
    assert "Say one sentence only" in note and "In that same sentence" in note  # a second one goes unsaid
    assert said(rec)[-1] == "I can't see it in this menu, shall I open the page itself?"


async def test_a_scroll_is_never_asked_back_the_other_way(settings):
    def scroll(way: str) -> list:
        return [("say", {"text": f"Scroll {way} to Recovery."}), ("guide", {"goal": GOAL, "action": "scroll", "direction": way, "label": "Recovery", "quote": "Recovery"})]

    # By Pyxi's own next step...
    llm = Scripted(scroll("down"), scroll("up"))
    brain, rec = make_brain(settings, llm=llm)
    brain.screen.foreground_title = lambda: "Settings - App"
    await brain.turn("guide me there")
    await brain.guide_clicked("seen")
    assert "no more scrolling is asked for and never back the other way" in llm.prompts[2]
    assert steps_shown(rec) == [1] and brain._guide is None
    # ...or when they say it isn't there.
    llm = Scripted(scroll("down"), scroll("up"))
    brain, rec = make_brain(settings, llm=llm)
    brain.screen.foreground_title = lambda: "Settings - App"
    await brain.turn("guide me there")
    await brain.turn("I scrolled and I can't see the dark mode thing")
    assert "never back the other way" in llm.prompts[2] and steps_shown(rec) == [1]
    quiet(brain)


async def test_a_second_scroll_under_another_name_is_still_the_second(settings):
    def scroll(label: str) -> list:
        return [("say", {"text": "Scroll down."}), ("guide", {"goal": GOAL, "action": "scroll", "direction": "down", "label": label, "quote": label})]

    llm = Scripted(scroll("Recovery"), scroll("Recovery options"), scroll("Advanced recovery"))
    brain, rec = make_brain(settings, llm=llm)
    brain.screen.foreground_title = lambda: "Settings - App"
    await brain.turn("guide me there")
    await brain.guide_clicked("seen")
    assert brain._guide is not None and brain._guide.again  # once more, as it always could
    await brain.guide_clicked("seen")
    assert "did not come into view" in llm.prompts[3] and brain._guide is None
    assert len(steps_shown(rec)) == 2


# ====================================================================== 13, 21c: it is on screen
def test_a_line_made_of_the_goals_words():
    lines = [line("Privacy", (20, 880, 60, 14)), line("Settings & privacy", (1000, 336, 170, 18), 51), line("Help & support", (1000, 372, 120, 18), 52)]
    assert goal_line(PRIVACY, lines) == "Settings & privacy"
    assert goal_line(PRIVACY, lines[:1]) == ""  # one word is in every footer
    assert goal_line("turn on dark mode", lines) == ""
    assert goal_line(PRIVACY, lines, skip=["settings & privacy"]) == ""  # clicked already
    assert goal_line(PRIVACY, lines, view=(0, 0, 1600, 340)) == ""  # half under the edge


async def test_a_scroll_is_not_given_for_what_is_on_screen(settings):
    """Live: "scroll up inside the menu", with "Settings & privacy" in plain view."""
    up = [("say", {"text": "Scroll up inside the menu."}), ("guide", {"goal": PRIVACY, "action": "scroll", "direction": "up", "label": "Menu panel"})]
    click = [("say", {"text": "Click Settings & privacy."}), ("guide", {"goal": PRIVACY, "quote": "Settings & privacy", "label": "Settings & privacy"})]
    llm = Scripted(up, click)
    brain, rec = make_brain(settings, llm=llm)
    brain.screen.ctx.text = [line("Settings & privacy", (1000, 336, 170, 18), 51), line("Help & support", (1000, 372, 120, 18), 52)]
    await brain.turn("how do I change my privacy settings here?")
    assert "'Settings & privacy' is on screen now, so there is nothing to scroll for" in llm.prompts[1]
    [mark] = marks(rec)
    assert mark["label"] == "Settings & privacy" and mark["action"] == "click"
    assert abs(mark["rect"][0] - 1000) <= 4 and mark["rect"][1] == 336
    quiet(brain)


async def test_the_words_a_scroll_was_for_are_not_scrolled_to_when_in_view(settings):
    scroll = [("say", {"text": "Scroll down to Recovery."}), ("guide", {"goal": GOAL, "action": "scroll", "direction": "down", "label": "Recovery", "quote": "Recovery"})]
    llm = Scripted(scroll, scroll)  # it insists: told once, then it is the model's call
    brain, rec = make_brain(settings, llm=llm)
    brain.screen.ctx.text = [line("Recovery", (470, 600, 90, 18))]
    await brain.turn("guide me there")
    assert "'Recovery' is on screen now" in llm.prompts[1]
    assert len(marks(rec)) == 1 and marks(rec)[0]["action"] == "scroll"
    quiet(brain)


class Readable(FakeScreen):
    """A pretend screen whose words can be read off one part of it (ScreenReader.words_in)."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: list[TextLine] = []

    def words_in(self, rect):
        return list(self.lines)


async def test_the_next_step_is_told_what_is_on_screen_now(settings):
    llm = Scripted(step(), default=step("Dark mode", 3))
    brain, _ = make_brain(settings, llm=llm)
    brain.screen = Readable()
    brain.screen.foreground_title = lambda: "Settings - App"
    await brain.turn("guide me there")
    brain.screen.lines = [line("Dark mode", (150, 176, 81, 18), 51), line("Language", (150, 240, 70, 18), 52)]
    await brain.guide_clicked("clicked")
    assert "'Dark mode' is on screen now: if that is where this is heading, the next step points at it" in llm.prompts[1]
    # What they have clicked already is not where to send them.
    assert brain._guide.label == "Dark mode" and await brain._showing_now(brain._guide) == ""
    quiet(brain)


# ====================================================================== 13, 21d: the page has an address
def test_well_known_settings_pages_by_site_and_what_they_are_for():
    assert settings_page(PRIVACY) == "https://www.facebook.com/settings/?tab=privacy"
    assert settings_page("change my YouTube notification settings") == "https://www.youtube.com/account_notifications"
    assert settings_page("open Reddit settings") == "https://www.reddit.com/settings"
    assert settings_page("change my GitHub password") == "https://github.com/settings/security"
    # A site that isn't in the table, or nothing its settings are for.
    assert settings_page("open privacy settings on Friendly") == ""
    assert settings_page("post a photo on Facebook") == ""
    assert settings_page("change the sharing settings of this Google Sheet") == ""
    for pages in notes.SETTINGS_PAGES.values():  # site to what it is for to address
        assert "" in pages and all(a.startswith("https://") for a in pages.values())
    assert "quick_action open_url" in notes.another_way(PRIVACY) and "facebook.com" in notes.another_way(PRIVACY)
    assert "quick_action open_url" in notes.another_way("turn on dark mode")


def test_the_guide_tool_says_an_address_beats_a_hunt():
    text = next(t.description for t in COMPANION_TOOLS if t.name == "guide")
    assert "offer to open it (quick_action open_url) rather than hunt for it through menus" in text
    assert "never back the other way" in text and "`quote` is the words you are scrolling to" in text
    assert chr(0x2014) not in text


# ====================================================================== 20: stop, and leaving
async def test_stop_ends_a_walk_through_and_counts_it_as_running(settings):
    llm = Scripted(default=step())
    brain, rec = make_brain(settings, llm=llm)
    await brain.turn("guide me there")
    assert brain._guide is not None
    message = await brain.stop_everything()
    assert message == "Stopped everything: the walk-through."
    assert brain._guide is None and rec.of("guide")[-1]["active"] is False
    watcher = getattr(brain, "_step_watcher", None)
    await asyncio.sleep(0)
    assert watcher is None or watcher.done()
    quiet(brain)


async def test_stop_said_aloud_mid_walk_through_is_not_nothing_was_running(settings):
    llm = Scripted(default=step())
    brain, rec = make_brain(settings, llm=llm)
    await brain.turn("guide me there")
    await brain.turn("Okay, stop.")
    assert len(llm.prompts) == 1 and brain._guide is None
    assert said(rec)[-1] == "Stopped." and rec.of("guide")[-1]["active"] is False
    assert not any("Nothing was running" in e.get("message", "") for e in rec.of("notice"))


async def test_stop_while_the_next_step_is_being_worked_out_takes_the_mark_down(settings):
    """That turn is cancelled by the stop, and a cancelled turn never reaches the line that
    ends a walk-through with no next step: the step stayed up with nothing behind it."""

    class Hangs(Scripted):
        async def complete(self, **kw):
            if self.prompts:
                self.prompts.append("next")
                await asyncio.sleep(60)
            return await super().complete(**kw)

    llm = Hangs(default=step())
    brain, rec = make_brain(settings, llm=llm)
    brain.screen.foreground_title = lambda: "Settings - App"
    await brain.turn("guide me there")
    brain._spawn(brain.guide_clicked("clicked"))
    for _ in range(60):
        if len(llm.prompts) > 1:
            break
        await asyncio.sleep(0.1)
    assert len(llm.prompts) == 2 and brain._guide is not None
    message = await brain.stop_everything()
    await settle(brain)
    assert "the walk-through" in message
    assert brain._guide is None and rec.of("guide")[-1]["active"] is False


class Browser(FakeScreen):
    """A pretend screen with one browser window, always in front, that goes from site to site."""

    reads_windows = True

    def __init__(self) -> None:
        super().__init__()
        self.site = "social.example"
        self.ctx.window = WindowInfo("Feed - Friendly", "firefox.exe", (0, 0, 1600, 900), 11)

    def window_title(self, hwnd: int) -> str | None:
        return self.ctx.window.title if hwnd == 11 else None

    async def capture(self, pixels: bool = True, **_):
        return await super().capture(pixels)


@pytest.fixture
def browser(monkeypatch) -> Browser:
    screen = Browser()
    monkeypatch.setattr(windows, "available", lambda: True)
    monkeypatch.setattr(windows, "foreground", lambda: 11)
    monkeypatch.setattr(windows, "is_minimized", lambda hwnd: False)
    monkeypatch.setattr(windows, "same_app", lambda a, b: a == b)
    monkeypatch.setattr(windows, "open_windows", lambda minimized=False: [(11, "Feed - Friendly", "firefox.exe")])
    monkeypatch.setattr(browsersetup, "site_of", lambda hwnd: screen.site)
    return screen


async def test_another_site_in_the_same_browser_window_is_leaving(settings, browser):
    """The window is the same one and still in front, so by its windows nobody had left."""
    llm = Scripted(default=step())
    brain, rec = make_brain(settings, llm=llm)
    brain.screen = browser
    await brain.turn("guide me there")
    await settle(brain)
    assert brain._guide.site == "social.example" and not brain._guide_left(brain._guide)
    # The next page of the same site is the walk-through going on.
    browser.site = "accounts.social.example"
    llm.default = step("Dark mode", 3)
    await brain.guide_clicked("moved")
    assert len(llm.prompts) == 2 and brain._guide is not None and brain._guide.step == 2
    await settle(brain)
    # Another tab, another site: it stops there, with one line and no model.
    browser.site = "sheets.example"
    browser.ctx.window = WindowInfo("Budget - Sheets", "firefox.exe", (0, 0, 1600, 900), 11)
    await brain.guide_clicked("moved")
    assert len(llm.prompts) == 2 and brain._guide is None and rec.of("guide")[-1]["active"] is False
    assert " ".join(said(rec)).endswith("Looks like you've left accounts.social.example, so I'll stop here. Say carry on when you want the next step.")
    quiet(brain)


def test_the_site_is_read_off_the_address_bar(monkeypatch):
    for bar, site in (
        (["www.social.example/settings?tab=privacy"], "social.example"),
        (["https://accounts.social.example:8443/login"], "accounts.social.example"),
        (["Search with Friendly or enter address"], ""),
        (["about:addons"], ""),
        ([], ""),
        (["what is a walk-through", "sheets.example/d/1"], "sheets.example"),
    ):
        monkeypatch.setattr(browsersetup, "_bar", lambda hwnd, bar=bar: list(bar))
        assert browsersetup.site_of(11) == site, bar
    assert notes.same_site("social.example", "accounts.social.example")
    assert not notes.same_site("social.example", "sheets.example")


# ====================================================================== 22b: misread letters
def test_letters_the_screen_was_misread_as():
    for text in (
        "FARM FRESHE66S&COMBOS",
        "FRESHE66S",
        "BREAKFA5T PLATES",
        "Sett1ngs",
        "FRESHEGGS&COMBOS",
        "CHICKEN$WAFFLES",
        "FARMFRESHEGGSANDCOMBOSBREAKFASTPLATES",
        "Order the FRESHE66S today",
    ):
        assert garbled(text), text
    for text in (
        "", "Farm Fresh Eggs & Combos", "A40", "Space A40", "WH-1000XM5", "iPhone15Pro", "RTX 4090 Ti",
        "Galaxy S24Ultra", "MP3s", "i18n", "K8s", "B2B", "Wi-Fi 6E", "USB-C", "$1,299.99", "CA$80.7 billion",
        "2026-12-01", "Dec 1, 2026", "8:30 a.m.", "sales2024final.xlsx", "report_v2final.docx", "notes2final.txt",
        r"C:\Users\ada\notes2final.txt", "https://example.com/a1b2c3d4", "ada.lovelace2nd@example.com",
        "AT&T", "H&M", "R&D", "Q&A", "Barnes&Noble", "Settings & privacy", "internationalization",
        "#throwback2friday", "a1b2c3d4e5f6", "sha256sum", "Windows 11 Pro", "3D Secure", "COVID19",
        "Donaudampfschifffahrt", "Antidisestablishmentarianism", "word2vec", "img2threejs", "dabbc9a",
        'stopColor="#ffe08a"', "translate3d(10px,", "\u09ac\u09be\u0982\u09b2\u09be\u09e8\u09e6\u09e6\u09ac\u09be\u09b0",
    ):
        assert not garbled(text), text


def test_a_misread_line_is_not_offered_as_words_to_quote():
    assert misread_line("FARM FRESHE66S&COMBOS") and misread_line("BREAKFA5T")
    assert not misread_line("Farm Fresh Eggs & Combos")
    # One misread word in a long line hides nothing by staying.
    assert not misread_line("Order the FRESHE66S today before noon")


def test_misread_letters_are_never_the_words_a_mark_is_tied_to():
    ctx = fake_context()
    ctx.text = [line("FARM FRESHE66S&COMBOS", (300, 500, 240, 20)), line("Export", (730, 660, 54, 18), 51)]
    bad = {"quote": "FARM FRESHE66S&COMBOS"}
    assert target_rect(ctx, bad) is None and step_rect(ctx, bad) is None  # explain, point, highlight; guide
    assert target_rect(ctx, {**bad, "element_id": 4}) == (700, 650, 120, 40)  # the element, without them
    assert target_rect(ctx, {"quote": "Export"}) is not None
    note = notes.garbled_in({"quote": "FARM FRESHE66S&COMBOS", "label": "Export"})
    assert note and "'FARM FRESHE66S&COMBOS' is not words anyone wrote" in note and "element_id" in note
    assert notes.garbled_in({"quote": "Export", "label": "WH-1000XM5"}) is None


def test_a_misread_point_is_not_shown_on_a_card_nor_said():
    ctx = fake_context()
    ctx.text = [line("Export", (730, 660, 54, 18), 51)]
    card = build_card(ctx, {
        "title": "The menu",
        "items": [
            {"text": "FARM FRESHE66S&COMBOS", "quote": "FARM FRESHE66S&COMBOS"},
            {"text": "Export saves a copy", "say": "BREAKFA5T PLATES are here.", "quote": "Export"},
            {"text": "Dark mode is a switch", "say": "Dark mode is a switch.", "element_id": 3},
        ],
    })
    assert [(it.n, it.text) for it in card.items] == [(1, "Export saves a copy"), (2, "Dark mode is a switch")]
    assert card.items[0].say is None and card.items[0].rect is not None
    assert card.items[1].say == "Dark mode is a switch."


async def test_a_guide_step_with_misread_words_is_sent_back(settings):
    bad = [("say", {"text": "Click the eggs section."}), ("guide", {"goal": GOAL, "quote": "FARM FRESHE66S&COMBOS", "label": "Eggs"})]
    llm = Scripted(bad, step())
    brain, rec = make_brain(settings, llm=llm)
    brain.screen.ctx.text = [line("FARM FRESHE66S&COMBOS", (300, 500, 240, 20))]
    await brain.turn("guide me there")
    assert "'FARM FRESHE66S&COMBOS' is not words anyone wrote" in llm.prompts[1]
    assert [m["label"] for m in marks(rec)] == ["Export"]
    quiet(brain)
