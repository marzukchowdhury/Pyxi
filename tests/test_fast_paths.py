"""Speed: a booking finds the place before Scout is sent (booking_find.py), and what an app
does at one keystroke is done with that key (companion/shortcuts.py)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from pyxi import booking_find
from pyxi.companion import shortcuts
from pyxi.web import Hit


# ---------------------------------------------------------------------------- shortcuts
def test_everyday_shortcuts_are_read_from_what_was_asked():
    assert shortcuts.parse("zoom in") == ("zoom in", ["ctrl+="])
    assert shortcuts.parse("Zoom in a bit") == ("zoom in", ["ctrl+="])
    assert shortcuts.parse("zoom in 3") == ("zoom in", ["ctrl+="] * 3)
    assert shortcuts.parse("undo twice") == ("undo", ["ctrl+z"] * 2)
    assert shortcuts.parse("page down 40") == ("page down", ["pagedown"] * shortcuts.MAX_REPEAT)
    assert shortcuts.parse("scroll to the bottom") == ("bottom", ["ctrl+end"])
    assert shortcuts.parse("full screen") == ("fullscreen", ["f11"])
    assert shortcuts.parse("save 5") == ("save", ["ctrl+s"])  # saving five times is saving once
    assert shortcuts.parse("snap_left") == ("snap left", ["win+left"])


def test_nothing_that_closes_deletes_or_sends_is_a_shortcut():
    for said in ("close window", "alt+f4", "delete", "send", "ctrl+w", "sign out", "empty the bin", ""):
        assert shortcuts.parse(said) is None, said
    pressed = {k for keys in shortcuts.KEYS.values() for k in keys}
    assert not pressed & {"alt+f4", "ctrl+w", "delete", "shift+delete", "ctrl+enter", "win+l"}


class Typist:
    pressed: list[str] = []

    def press(self, key: str) -> None:
        Typist.pressed.append(key)


@pytest.fixture
def desk(settings, monkeypatch):
    """A brain with a window in front and a keyboard that only writes down what it pressed."""
    from pyxi import hands, windows
    from test_mailwatch import connected

    brain, _rec, _ = connected(settings, [])
    Typist.pressed = []
    state = {"front": 77}
    monkeypatch.setattr(windows, "available", lambda: True)
    monkeypatch.setattr(hands, "available", lambda: True)
    monkeypatch.setattr(hands, "Hands", Typist)
    monkeypatch.setattr(windows, "focus", lambda hwnd: state.update(front=hwnd))
    monkeypatch.setattr(windows, "foreground", lambda: state["front"])
    monkeypatch.setattr(brain, "_named_window", lambda text, default: None)
    brain._ctx = SimpleNamespace(window=SimpleNamespace(hwnd=42, title="Report - Notes", process="notes.exe"))
    return brain, state


async def test_a_shortcut_is_pressed_in_their_window_and_nowhere_else(desk):
    brain, state = desk
    assert await brain._quick_action("keys", "zoom in 2") is None
    assert Typist.pressed == ["ctrl+=", "ctrl+="] and state["front"] == 42  # their window, brought forward
    # Not one of the shortcuts: nothing is pressed, and the model is sent to the mouse.
    Typist.pressed = []
    note = await brain._quick_action("keys", "close window")
    assert Typist.pressed == [] and "use_computer" in note


async def test_keys_stop_when_another_window_takes_the_front(desk, monkeypatch):
    from pyxi import windows

    brain, _state = desk
    monkeypatch.setattr(windows, "focus", lambda hwnd: None)  # Windows keeps the focus where it was
    note = await brain._quick_action("keys", "save")
    assert Typist.pressed == [] and "nothing was pressed" in note


# ---------------------------------------------------------------------------- booking
def hits(*rows: tuple[str, str]) -> list[Hit]:
    return [Hit(title, url, "Book online in minutes.") for title, url in rows]


RESULTS = hits(
    ("Hair salon - Wikipedia", "https://en.wikipedia.org/wiki/Hair_salon"),
    ("Blue Door Hair | Book online", "https://www.bluedoorhair.example/book"),
    ("Book Your Haircut Online - Corner Barbers", "https://cornerbarbers.example/"),
    ("Corner Barbers", "https://cornerbarbers.example/about"),  # the same site again
    ("Best 10 hair salons in town - Bookly", "https://www.bookly.example/vancouver/hair"),
    ("How to cut hair - video", "https://www.youtube.com/watch?v=x"),
    ("Old Mill Cuts", "http://oldmill.example/"),  # not https: never opened
    ("Fringe & Co - Appointments", "https://fringe.example/appointments"),
    ("Scissor Sisters Salon", "https://scissors.example/"),
)


def test_places_are_picked_from_a_search_and_the_rest_left_out():
    found = booking_find.pick(RESULTS)
    assert found.direct is None
    assert booking_find.lines(found) == [
        "1. Blue Door Hair (bluedoorhair.example)",
        "2. Corner Barbers (cornerbarbers.example)",
        "3. Best 10 hair salons in town (bookly.example)",
        "4. Fringe & Co (fringe.example)",
    ]
    note = booking_find.note("a haircut", found)
    assert note.startswith("book: not started yet") and "https://cornerbarbers.example/" in note
    assert "call book again" in note and "Nothing is booked yet" in note


def test_a_place_they_named_is_gone_to_directly():
    found = booking_find.pick(RESULTS, "Corner Barbers")
    assert found.direct is not None and found.direct.url == "https://cornerbarbers.example/"
    # A place that isn't among the results is not guessed at.
    assert booking_find.pick(RESULTS, "Maple Grove Dental").direct is None
    # Nor is one matched by a word they share with everybody ("hair").
    assert booking_find.pick(RESULTS, "Golden Hair Studio").direct is None


def test_the_search_names_the_thing_and_the_town():
    assert booking_find.query_for("haircut", "", "Vancouver") == "book haircut online in Vancouver"
    assert booking_find.second_query("haircut", "Vancouver") == "haircut Vancouver online booking"
    assert booking_find.query_for("dental cleaning", "Maple Grove Dental", "Vancouver") == "Maple Grove Dental Vancouver book online dental cleaning"
    assert booking_find.query_for("table for 2", "Lupo, Vancouver", "Vancouver") == "Lupo, Vancouver book online table for 2"
    assert booking_find.query_for("haircut") == "book haircut online near me"


async def test_a_search_that_fails_or_finds_nothing_changes_nothing():
    async def broken(query: str, n: int) -> list[Hit]:
        raise RuntimeError("no network")

    found = await booking_find.find("haircut", "", "Vancouver", search=broken)
    assert found.direct is None and found.options == []

    async def off_topic(query: str, n: int) -> list[Hit]:
        return hits(("Google Books", "https://books.google.example/"), ("Book Outlet", "https://bookoutlet.example/"))

    found = await booking_find.find("chiropractor appointment", "", "Vancouver", search=off_topic)
    assert found.options == []  # bookshops are not chiropractors


@pytest.fixture
def booker(settings, monkeypatch):
    from pyxi import booking
    from test_mailwatch import connected

    brain, rec, _ = connected(settings, [])
    monkeypatch.setattr(booking, "load", lambda data_dir: {"first_name": "Sam", "last_name": "Lee", "email": "sam@example.com"})
    monkeypatch.setattr(booking, "ready", lambda profile: True)

    async def city() -> str:
        return "Vancouver"

    monkeypatch.setattr(brain, "_home_city", city)
    started: list[dict] = []

    async def start(agent, task, **kw):
        started.append({"agent": agent, **kw})
        return SimpleNamespace(id="job_1", agent_name="Scout")

    async def yes(*a, **kw):
        return True

    monkeypatch.setattr(brain.jobs, "start", start)
    monkeypatch.setattr(brain.hub, "request", yes)
    monkeypatch.setattr(brain, "_within_limits", yes)
    return brain, rec, started


async def test_with_no_place_named_they_choose_first_and_scout_waits(booker, monkeypatch):
    from test_mailwatch import until

    brain, rec, started = booker

    async def search(what, where="", city="", search=None):
        return booking_find.pick(RESULTS)

    monkeypatch.setattr(booking_find, "find", search)
    note = await brain._book({"what": "a haircut", "when": "Saturday morning"})
    assert note.startswith("book: not started yet") and started == []  # no browser yet
    [card] = await until(rec, "job_ready")
    assert card["title"] == "Where to book a haircut" and card["changes"][0].startswith("1. Blue Door Hair")
    # They choose: the booking starts on that page, with no second search.
    monkeypatch.setattr(booking_find, "find", None)  # calling it now would fail
    assert await brain._book({"what": "a haircut", "when": "Saturday morning", "url": "https://cornerbarbers.example/"}) is None
    assert started == [{"agent": "scout", "start_url": "https://cornerbarbers.example/", "kind": "booking"}]


async def test_a_named_place_starts_at_once_on_its_own_site(booker, monkeypatch):
    brain, _rec, started = booker

    async def search(what, where="", city="", search=None):
        return booking_find.pick(RESULTS, where)

    monkeypatch.setattr(booking_find, "find", search)
    assert await brain._book({"what": "a haircut", "where": "Corner Barbers"}) is None
    assert started == [{"agent": "scout", "start_url": "https://cornerbarbers.example/", "kind": "booking"}]


async def test_a_search_that_finds_nothing_books_the_old_way(booker, monkeypatch):
    brain, _rec, started = booker

    async def search(what, where="", city="", search=None):
        return booking_find.Found()

    monkeypatch.setattr(booking_find, "find", search)
    assert await brain._book({"what": "a haircut"}) is None
    assert started == [{"agent": "scout", "start_url": None, "kind": "booking"}]


async def test_a_key_that_changes_their_work_asks_first(desk, monkeypatch):
    brain, _state = desk
    asked: list[dict] = []
    answer = {"ok": False}

    async def card(kind, **kw):
        asked.append(kw)
        return answer["ok"]

    monkeypatch.setattr(brain.hub, "request", card)
    monkeypatch.setattr(brain, "_hands_always", lambda: False)
    # Looking only: pressed at once, no card.
    assert await brain._quick_action("keys", "zoom in") is None and asked == []
    # Changing: a card first, and "no" presses nothing.
    Typist.pressed = []
    note = await brain._quick_action("keys", "paste")
    assert len(asked) == 1 and "ctrl+v" in asked[0]["action"] and asked[0]["always"] == "Always allow"
    assert Typist.pressed == [] and "nothing was pressed" in note
    answer["ok"] = True
    assert await brain._quick_action("keys", "save") is None and Typist.pressed == ["ctrl+s"]
    # With "Always allow" standing there is no card, until Pyxi has read outside content.
    asked.clear()
    monkeypatch.setattr(brain, "_hands_always", lambda: True)
    assert await brain._quick_action("keys", "undo") is None and asked == []
    brain._turn_reads = [("a web page", "text")]
    assert await brain._quick_action("keys", "cut") is None
    assert len(asked) == 1 and "just read a web page" in asked[0]["reason"] and "always" not in asked[0]
    # A routine never presses one: nobody asked just now.
    brain._synthetic = True
    Typist.pressed = []
    assert "only pressed when they ask" in await brain._quick_action("keys", "paste") and Typist.pressed == []


async def test_no_key_goes_to_a_window_they_keep_private(desk, monkeypatch):
    from pyxi import windows

    brain, _state = desk
    monkeypatch.setattr(windows, "open_windows", lambda minimized=False: [(42, "Vault - Passwords", "vault.exe")])
    monkeypatch.setattr(brain.screen, "is_excluded", lambda w: w.title.startswith("Vault"), raising=False)
    note = await brain._quick_action("keys", "zoom in")
    assert Typist.pressed == [] and "private apps" in note
