"""Three things from the live test of 1 December:

* a link or a song asked for "here", "on this window", "in a new tab" opens as a new tab in
  the browser window the person is in, with no mouse;
* "this screen", "where my mouse is", "the one I'm hovering on" mean the screen under the
  pointer;
* a word or two that asks for nothing ("Pyxi, get.", a mishearing of "are you done yet?") is
  never started as a job.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from pyxi import media, windows
from pyxi.companion import instant
from test_answer_card import Scripted, make_brain, say, settle

FIREFOX = r"C:\Program Files\Mozilla Firefox\firefox.exe"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"


@pytest.fixture
def two_browsers(monkeypatch):
    """Edge in front on another screen, Firefox (window 20) where the person is."""
    open_now = [(10, "Docs - Microsoft Edge", "msedge.exe"), (20, "Inbox - Mozilla Firefox", "firefox.exe"), (30, "Notes", "notepad.exe")]
    exes = {10: EDGE, 20: FIREFOX, 30: r"C:\Windows\notepad.exe"}
    monkeypatch.setattr(windows, "available", lambda: True)
    monkeypatch.setattr(windows, "open_windows", lambda minimized=False: open_now)
    monkeypatch.setattr(windows, "exe_of", lambda hwnd: exes.get(hwnd, ""))
    opened: list[tuple[str, str, int | None]] = []
    monkeypatch.setattr(windows, "open_in", lambda exe, url, window=None: opened.append((exe, url, window)))
    return opened


# ------------------------------------------------------------------ item 9
def test_here_and_this_window_are_the_browser_window_they_are_in(two_browsers):
    assert windows.browser_window(20) == (FIREFOX, 20)  # the window they are in, when it is a browser
    assert windows.browser_window(30) == (EDGE, 10)  # not in a browser: the browser window nearest the front
    assert windows.browser_window(30, FIREFOX) == (FIREFOX, 20)  # the browser they named
    for words in ("open YouTube on Firefox on this window", "open it here", "in a new tab please", "open that in this browser"):
        assert windows.HERE.search(words), words
    assert not windows.HERE.search("open YouTube") and not windows.HERE.search("where is the tab key")


async def test_a_link_asked_for_here_opens_as_a_tab_in_the_window_they_are_in(settings, two_browsers, monkeypatch):
    brain, rec = make_brain(settings)
    brain._ctx = SimpleNamespace(window=SimpleNamespace(hwnd=20, title="Inbox - Mozilla Firefox", process="firefox.exe"), text=[], elements=[])
    brain._user_text = "open YouTube on this window"
    brain._opened_urls = set()
    assert await brain._quick_action("open_url", "https://www.youtube.com/") is None
    # Their default browser's own choice of window is not asked: the tab goes where they are.
    assert two_browsers == [(FIREFOX, "https://www.youtube.com/", 20)] and rec.of("action") == []
    # Asked from another app, with "in a new tab": the browser window nearest the front.
    two_browsers.clear()
    brain._ctx = SimpleNamespace(window=SimpleNamespace(hwnd=30, title="Notes", process="notepad.exe"), text=[], elements=[])
    brain._user_text = "open example.com in a new tab"
    assert await brain._quick_action("open_url", "https://example.com/") is None
    assert two_browsers == [(EDGE, "https://example.com/", 10)]
    # Asked from another app with no such words: as before, the app's ordinary way.
    two_browsers.clear()
    brain._user_text = "open example.org"
    await brain._quick_action("open_url", "https://example.org/")
    assert two_browsers == [] and [e["value"] for e in rec.of("action")] == ["https://example.org/"]


async def test_a_named_song_in_the_browser_plays_from_its_own_page_with_no_mouse(settings, two_browsers, monkeypatch):
    async def found(query):
        return "abc123XYZ_0", "Violet Hour (Official Audio)"

    monkeypatch.setattr(media, "find_video", found)
    took_mouse: list[str] = []
    monkeypatch.setattr(media, "play", lambda *a, **k: took_mouse.append("own player"))
    brain, _ = make_brain(settings)
    brain._ctx = SimpleNamespace(window=SimpleNamespace(hwnd=20, title="Inbox - Mozilla Firefox", process="firefox.exe"), text=[], elements=[])
    brain._user_text = "In Firefox, open a new tab of YouTube and play the Violet Hour song."
    monkeypatch.setattr(windows, "browser_for", lambda words, like=None: FIREFOX)
    assert await brain._play_music({"query": "Violet Hour", "app": "youtube"}) is None
    await settle(brain)
    assert two_browsers == [(FIREFOX, "https://www.youtube.com/watch?v=abc123XYZ_0", 20)]  # the video itself, as a tab there
    assert took_mouse == [] and brain._operator is None


# ------------------------------------------------------------------ item 10
def test_words_that_mean_the_screen_under_the_pointer():
    for words in (
        "Make sure it's on the screen that I'm hovering into.",
        "put it on the screen I'm hovering on",
        "what's on this screen?",
        "open it where my mouse is",
        "the monitor under my cursor",
    ):
        assert windows.POINTER_SCREEN.search(words), words
    for words in ("what's on my left screen?", "share my screen", "the hover colour of this button"):
        assert not windows.POINTER_SCREEN.search(words), words


async def test_the_screen_they_are_hovering_on_is_the_one_looked_at(settings, monkeypatch):
    from pyxi.companion import brain as brain_mod

    brain, _ = make_brain(settings)
    left = {"n": 1, "name": "left", "rect": (0, 0, 1920, 1080), "primary": True}
    right = {"n": 2, "name": "right", "rect": (1920, 0, 1920, 1080), "primary": False}
    monkeypatch.setattr(windows, "available", lambda: True)
    monkeypatch.setattr(windows, "screens", lambda: [left, right])
    monkeypatch.setattr(brain_mod.uia, "cursor_pos", lambda: (300, 400))  # the pointer is on the left screen
    looks: list[dict] = []

    async def capture(follow_mouse=True, hwnd=None):
        looks.append({"follow_mouse": follow_mouse, "hwnd": hwnd})
        return brain.screen.ctx

    monkeypatch.setattr(brain, "_capture", capture)
    brain._user_text = "Insert a bar chart over here. Make sure it's on the screen that I'm hovering into."
    # Live, the model asked for "right": the other monitor.
    out = await brain._act("look_again", {"screen": "right", "seconds": 0.5})
    assert looks == [{"follow_mouse": True, "hwnd": None}] and brain._shown_screen == "left" and out.startswith("look_again: this is the screen now")
    assert windows.pointer_screen((2500, 10)) is right
    # A screen they name is still the screen they name.
    looks.clear()
    brain._user_text = "what's on my right screen?"
    monkeypatch.setattr(windows, "open_windows", lambda minimized=False: [])
    assert "nothing is open on the right screen" in await brain._act("look_again", {"screen": "right", "seconds": 0.5})


# ------------------------------------------------------------------ item 11
def test_one_or_two_words_that_ask_for_nothing():
    for words in ("Pyxi, get.", "The.", "and to", "Hey Pyxi, uh", "of the"):
        assert instant.noise(words), words
    for words in ("stop", "yes", "Pyxi, go.", "done", "open Gmail", "what's the weather", "Are you done yet?", "get it", ""):
        assert not instant.noise(words), words


async def test_a_mishearing_is_never_started_as_a_job(settings):
    llm = Scripted([say("Working out the monthly totals from every row now.")])
    brain, _ = make_brain(settings, llm=llm)
    brain._heard_text = "Pyxi, get."
    await brain.turn("Pyxi, get.")
    await settle(brain)
    assert llm.prompts == []  # no model call, so nothing was started
    assert brain._said == ["Sorry, say that again?"]
    # While a teammate is working, it is taken as "are you done?".
    brain.jobs.jobs["j1"] = SimpleNamespace(status="running", role="documents", agent_name="Ledger", created_at=0.0, ended_at=None, outputs=[], brief=lambda: "")
    brain._heard_text = "Pyxi, get."
    await brain.turn("Pyxi, get.")
    assert brain._said == ["Not yet. Ledger is still working on it."] and llm.prompts == []
    # Typed, the same two words go to the model like anything else.
    brain.jobs.jobs.clear()
    brain._heard_text = ""
    await brain.turn("Pyxi, get.")
    assert len(llm.prompts) == 1
