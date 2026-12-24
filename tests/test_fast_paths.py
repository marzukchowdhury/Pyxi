"""Speed: a booking finds the place before Scout is sent (booking_find.py), and what an app
does at one keystroke is done with that key (companion/shortcuts.py)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from pyxi import booking_find
from pyxi.companion import shortcuts
from pyxi.companion.brain import Looked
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
    assert [(o.name, o.site) for o in found.options] == [
        ("Blue Door Hair", "bluedoorhair.example"),
        ("Corner Barbers", "cornerbarbers.example"),
        ("Best 10 hair salons in town", "bookly.example"),
        ("Fringe & Co", "fringe.example"),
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
    assert booking_find.query_for("haircut", "", "Vancouver") == "haircut Vancouver online booking"
    assert booking_find.second_query("haircut", "Vancouver") == "haircut Vancouver"
    assert booking_find.query_for("dental cleaning", "Maple Grove Dental", "Vancouver") == "Maple Grove Dental Vancouver dental cleaning online booking"
    assert booking_find.query_for("table for 2", "Lupo, Vancouver", "Vancouver") == "Lupo, Vancouver table online booking"
    assert booking_find.query_for("haircut") == "haircut near me online booking"


def test_no_search_is_led_with_the_word_book():
    """Asked "book a dentist cleaning online in Toronto", the fallback search engine answered
    with Google Books and a bookshop, every time: nine live requests in fifteen found nothing
    to book on."""
    asks = ["a haircut", "a chiropractor appointment", "movie tickets for tonight", "a table for two", "an oil change", "a flight to New York", "a hotel room"]
    for what in asks:
        for city in ("Toronto", ""):
            for q in booking_find.queries(what, "", city):
                assert not q.lower().startswith("book"), q
                assert (city or "near me") in q, q
    for q in booking_find.queries("a table", "Lupo", "Vancouver"):
        assert q.startswith("Lupo Vancouver"), q


def test_when_and_how_many_are_left_out_of_the_search():
    assert booking_find.topic("a haircut for Saturday morning") == "haircut"
    assert booking_find.topic("a dentist cleaning at 3pm tomorrow") == "dentist cleaning"
    assert booking_find.topic("a table for two") == "table"
    assert booking_find.topic("an eye exam") == "eye exam"
    assert booking_find.topic("tonight") == "tonight"  # never emptied to nothing


def test_seats_and_tables_are_asked_for_in_their_own_words():
    films = booking_find.queries("movie tickets for tonight", "", "Toronto")
    assert films[0] == "movie theatre Toronto showtimes tickets"
    tables = booking_find.queries("a table for two", "", "Toronto")
    assert tables[0] == "restaurant reservations Toronto"


def a_hit(title: str, url: str, snippet: str = "") -> Hit:
    return Hit(title, url, snippet)


async def test_results_from_elsewhere_and_pages_that_only_explain_are_left_out():
    """What the fallback engine really sent for "eye exam Ottawa": an encyclopedia, a hospital's
    explainer, a journal. And for "massage Vancouver": clinics in another town."""
    answers = [
        a_hit("Eye examination - Wikipedia", "https://en.wikipedia.org/wiki/Eye_examination", "An eye examination is a series of tests."),
        a_hit("Eye Exam: What to Expect", "https://my.clevelandclinic.org/health/diagnostics/eye-exam", "An eye exam checks your vision."),
        a_hit("Eye exam basics", "https://www.somehealthsite.example/eye-exam", "What an eye exam is and why it matters."),
        a_hit("Rideau Optometry | Eye exams in Ottawa", "https://rideauoptometry.example/", "Book your eye exam online."),
        a_hit("Glebe Eye Care - Ottawa", "https://glebeeyecare.example/", "Comprehensive eye exam for the family."),
        a_hit("Eye exam - Valley Vision", "https://valleyvision.example/", "Book an eye exam in Abbotsford today."),
    ]

    async def search(query: str, n: int) -> list[Hit]:
        return answers

    found = await booking_find.find("an eye exam", "", "Ottawa", search=search)
    assert [o.site for o in found.options] == ["rideauoptometry.example", "glebeeyecare.example"]


async def test_the_search_is_put_another_way_only_when_the_first_finds_too_little():
    asked: list[str] = []
    thin = [a_hit("Oil prices today", "https://oilmarkets.example/", "Crude oil change this week.")]
    good = [
        a_hit("Oil Change in Calgary - Quick Lube", "https://quicklube.example/calgary", "Book online."),
        a_hit("Calgary Oil Change | North Hill Auto", "https://northhillauto.example/", "Appointments and walk-ins."),
        a_hit("Oil change Calgary - Bow Tire", "https://bowtire.example/", "Schedule your oil change."),
    ]

    async def search(query: str, n: int) -> list[Hit]:
        asked.append(query)
        return thin if len(asked) == 1 else good

    found = await booking_find.find("an oil change", "", "Calgary", search=search)
    assert asked == ["oil change Calgary online booking", "oil change Calgary"]  # the third was not needed
    assert [o.site for o in found.options] == ["quicklube.example", "northhillauto.example", "bowtire.example"]
    assert found.query == "oil change Calgary online booking"

    asked.clear()

    async def plenty(query: str, n: int) -> list[Hit]:
        asked.append(query)
        return good

    await booking_find.find("an oil change", "", "Calgary", search=plenty)
    assert len(asked) == 1


async def test_a_named_place_is_found_on_its_own_page():
    async def search(query: str, n: int) -> list[Hit]:
        assert query.startswith("Corner Barbers")
        return RESULTS

    found = await booking_find.find("a haircut for Saturday", "Corner Barbers", "Vancouver", search=search)
    assert found.direct is not None and found.direct.site == "cornerbarbers.example"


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

    async def no_map(what, area, **k):  # never the real one from a test
        return []

    monkeypatch.setattr("pyxi.booking_map.places", no_map)
    return brain, rec, started


async def test_with_no_place_named_they_choose_first_and_scout_waits(booker, monkeypatch):
    from test_mailwatch import until

    brain, rec, started = booker

    async def search(what, where="", city="", search=None):
        return booking_find.pick(RESULTS)

    monkeypatch.setattr(booking_find, "find", search)
    note = await brain._book({"what": "a haircut", "when": "Saturday morning"})
    assert note.startswith("book: not started yet") and started == []  # no browser yet
    assert isinstance(note, Looked)  # not kept as "refused": the next turn would not book then
    card = (await until(rec, "booking"))[0]["card"]
    assert card["title"] == "Pick a place for your haircut" and card["when"] == "Saturday morning"
    first = card["items"][0]
    assert first["name"] == "Blue Door Hair" and first["book_url"] == "https://www.bluedoorhair.example/book" and "maps_url" in first
    # They choose: the booking starts on that page, with no second search.
    monkeypatch.setattr(booking_find, "find", None)  # calling it now would fail
    # By its name, as the card's own button asks for it...
    assert (await brain._book({"what": "a haircut", "where": "Corner Barbers, 12 Elm Street", "when": "Saturday morning"}) or "").startswith("Started job_1")
    assert started.pop()["start_url"] == "https://cornerbarbers.example/"
    # ...or by its page.
    assert (await brain._book({"what": "a haircut", "when": "Saturday morning", "url": "https://cornerbarbers.example/"}) or "").startswith("Started job_1: Scout is booking")
    assert started == [{"agent": "scout", "start_url": "https://cornerbarbers.example/", "kind": "booking"}]


async def test_book_here_starts_that_booking_with_no_model_asked(booker, monkeypatch):
    """Live, 24 December: the button's request went to the model, which said it couldn't."""
    brain, rec, started = booker

    async def search(what, where="", city="", search=None):
        return booking_find.pick(RESULTS)

    monkeypatch.setattr(booking_find, "find", search)
    await brain._book({"what": "a haircut", "when": "Fri 25 Dec 2026, afternoon (tomorrow)"})
    ask = rec.of("booking")[0]["card"]["items"][1]["ask"]
    assert ask == "Book a haircut at Corner Barbers, Fri 25 Dec 2026, afternoon."

    async def never(*a, **k):
        raise AssertionError("the model was asked")

    monkeypatch.setattr(brain.llm, "complete", never)
    await brain.turn(ask)
    assert started == [{"agent": "scout", "start_url": "https://cornerbarbers.example/", "kind": "booking"}]
    assert "Corner Barbers" in rec.of("say")[-1]["text"]
    # They say no on its Allow card: nothing starts, and that is what they hear.
    started.clear()

    async def no(*a, **k):
        return False

    monkeypatch.setattr(brain.hub, "request", no)
    await brain.turn(ask)
    assert started == [] and "Nothing was booked" in rec.of("say")[-1]["text"]


def test_book_here_in_words():
    from pyxi.companion.bookcards import ask_of

    assert ask_of("a trim", "Fri 25 Dec 2026, afternoon (12:00 to 5:00 PM), Vancouver time", "", "Lanes", "") == "Book a trim at Lanes, Fri 25 Dec 2026, afternoon."
    assert ask_of("bowling", "", "4", "Lanes", "") == "Book bowling at Lanes for 4 people."
    assert ask_of("", "Saturday at 3 pm", "1", "Corner Hair", "12 Elm Street") == "Book an appointment at Corner Hair, 12 Elm Street, Saturday at 3 pm."


async def test_a_named_place_starts_at_once_on_its_own_site(booker, monkeypatch):
    brain, _rec, started = booker

    async def search(what, where="", city="", search=None):
        return booking_find.pick(RESULTS, where)

    monkeypatch.setattr(booking_find, "find", search)
    assert (await brain._book({"what": "a haircut", "where": "Corner Barbers"}) or "").startswith("Started job_1: Scout is booking")
    assert started == [{"agent": "scout", "start_url": "https://cornerbarbers.example/", "kind": "booking"}]


async def test_a_search_that_finds_nothing_books_the_old_way(booker, monkeypatch):
    brain, _rec, started = booker

    async def search(what, where="", city="", search=None):
        return booking_find.Found()

    monkeypatch.setattr(booking_find, "find", search)
    assert (await brain._book({"what": "a haircut"}) or "").startswith("Started job_1: Scout is booking")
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


# ---------------------------------------------------------------------------- thinking
def test_the_conversation_model_answers_without_thinking_first(monkeypatch):
    """On the founder's PC a reply whose words and actions came to 60 tokens wrote 300 to 2,500
    more in thought before its first word, at about 5 ms each: most of the wait."""
    from pyxi.companion.brain import make_chat_llm, thinking_for
    from pyxi.config import PyxiSettings

    monkeypatch.delenv("PYXI_THINKING", raising=False)
    assert PyxiSettings().thinking == "off"
    assert thinking_for("off") == {"enabled": False}
    assert thinking_for("low") == {"effort": "low"}
    assert thinking_for("default") is None  # left to the model
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    llm = make_chat_llm(PyxiSettings(model="anthropic/claude-haiku-5.5"))
    assert llm.reasoning == {"enabled": False}
    monkeypatch.setenv("PYXI_THINKING", "default")
    assert make_chat_llm(PyxiSettings(model="anthropic/claude-haiku-5.5")).reasoning is None
