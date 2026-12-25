"""Booking: saved details, the consent card, Scout's rules, and the hand-over at payment."""

from __future__ import annotations

import asyncio

import httpx

from pyxi import booking
from pyxi.demo_bookings import BookingSite
from test_brain_and_server import make_brain

ALEX = {
    "first_name": "Alex",
    "last_name": "Tester",
    "email": "alex.tester@example.com",
    "phone": "604-555-0100",
}


def test_details_are_saved_cleanly_and_never_hold_id_numbers(tmp_path):
    saved = booking.save(tmp_path, {**ALEX, "health_card": "9876 543 210", "city": "  ", "x": "y"})
    assert saved == ALEX and booking.load(tmp_path) == ALEX
    assert booking.ready(saved) and not booking.ready({"first_name": "Alex"})
    assert booking.shared_labels(saved) == "your name, email and phone"


def test_scout_gets_the_request_the_details_and_the_rules():
    text = booking.brief(
        {"what": "dental cleaning", "when": "Saturday morning"}, ALEX, "Now: Friday"
    )
    assert "Book: dental cleaning" in text and "When: Saturday morning" in text
    assert "Email: alex.tester@example.com" in text
    assert "HANDOVER:" in text and "Never type card numbers" in text


async def test_booking_asks_first_and_starts_a_booking_job(settings):
    brain, rec = make_brain(settings)
    assert "booking details" in (
        await brain._book({"what": "a cleaning"}) or ""
    )  # nothing saved yet
    booking.save(settings.data_dir, ALEX)
    started = {}

    async def fake_start(agent, task, **kw):
        started.update(agent=agent, task=task, **kw)
        return type("J", (), {"id": "job_1"})()

    brain.jobs.start = fake_start  # type: ignore[method-assign]

    async def answer(kind, timeout=300, **data):
        rec.events.append({"type": kind, **data})
        return answer.value

    brain.hub.request = answer  # type: ignore[method-assign]
    answer.value = False
    assert "nothing was booked" in (
        await brain._book({"what": "a cleaning", "where": "Maple Grove Dental"}) or ""
    )
    assert not started
    answer.value = True
    assert (
        await brain._book(
            {
                "what": "a cleaning",
                "where": "Maple Grove Dental",
                "url": "https://maplegrove.example/book",
            }
        )
        or ""
    ).startswith("Started job_1: Scout is booking a cleaning at Maple Grove Dental")
    card = [e for e in rec.events if e["type"] == "confirm"][-1]
    assert card["action"] == "Book a cleaning at Maple Grove Dental"
    assert "never pays" in card["reason"] and "name, email and phone" in card["reason"]
    assert started["agent"] == "scout" and started["kind"] == "booking"
    assert (
        started["start_url"] == "https://maplegrove.example/book"
        and "alex.tester@example.com" in started["task"]
    )


def test_the_final_buttons_need_approval_but_the_first_ones_dont():
    import re

    final = [re.compile(p, re.I) for p in booking.CONFIRM_PATTERNS]
    assert any(p.search("Book appointment") for p in final)
    assert any(p.search("Reserve") for p in final)
    assert all(any(p.search(b) for p in final) for b in ("Hold seats", "Hold my table", "Hold 2 tickets"))
    assert not any(p.search("Hold music") or p.search("Household") for p in final)
    assert not any(p.search("Book online") for p in final)  # just opens the booking page


def test_an_ask_to_book_is_told_from_a_lesson_in_booking():
    for ask in (
        "Two tickets for Starfall tonight. Good seats.",
        "Hey Pyxi, book me a dentist appointment before work",
        "Get me in at the dentist, before nine.",
        "Can you reserve a table for four at eight?",
        "a table for two at Luna",
    ):
        assert booking.asks_to_book(ask), ask
    for other in (
        "Show me how to book two tickets on this page.",
        "How do I reserve a seat here?",
        "Which row is best here?",
        "How much would four tickets cost?",
        "Book club starts at six",
        "I need a table with three columns",
        "What does this booking say?",
        "Teach me to add two seats to my team plan",
    ):
        assert not booking.asks_to_book(other), other


def test_the_practice_sites_book_and_show_tickets_after_paying():
    with BookingSite() as site:
        c = httpx.Client(base_url=site.url, follow_redirects=True)
        page = c.post(
            "/cinema/hold", data={"movie": "dune-3", "time": "19:00", "seat": ["F6", "F7"]}
        ).text
        assert "Pay $33.00" in page and "card number" in page.lower()
        hold = next(iter(site.state.holds))
        assert site.pay()
        assert (
            "Enjoy the show" in c.get(f"/cinema/pay?hold={hold}").text
        )  # a reload shows the tickets


async def test_a_teammate_started_in_an_earlier_round_is_sent_back_once(settings):
    """Live, 6 December: one dentist request became two bookings in two rounds of one turn."""
    brain, _ = make_brain(settings)
    brain._started, brain._started_sent_back = {}, set()
    brain._round_now = 1
    brain._note_started("book", {"what": "a dentist"}, "Started job_1: Scout is booking a dentist")
    brain._note_started("delegate", {"agent": "Ledger"}, "Started job_2: Ledger is on it.")
    assert brain._started_again("book", {"what": "a dentist"}) is None  # same round: both go
    brain._round_now = 2
    note = brain._started_again("book", {"what": "an emergency dentist"}) or ""
    assert note.startswith("book: that was already started")
    assert brain._started_again("book", {"what": "a dentist"}) is None  # asked for twice: it goes
    assert brain._started_again("delegate", {"agent": "scout"}) is None  # another teammate
    assert brain._started_again("delegate", {"agent": "ledger"})
    brain._note_started("errand", {}, "errand: no accounts are connected yet")  # refused
    assert brain._started_again("errand", {}) is None


def test_an_area_is_not_a_business():
    """Live, 24 December: "a haircut near downtown Vancouver" was offered on the site of the
    neighbourhood association, as if Downtown Vancouver cut hair."""
    from pyxi.booking_find import area_in

    asked = "Book me a haircut tomorrow afternoon near downtown Vancouver"
    assert area_in("downtown Vancouver", asked, "Vancouver") == "downtown Vancouver"
    assert area_in("near downtown", "", "Vancouver") == "downtown Vancouver"
    assert area_in("Burnaby", "get me a dentist in Burnaby", "Vancouver") == "Burnaby"
    assert area_in("near me", "", "Vancouver") == "Vancouver" and area_in("near me") == "near me"
    for place, said in (
        ("Maple Grove Dental", "book me a cleaning at Maple Grove Dental"),
        ("Vancouver Barbers", "a haircut at Vancouver Barbers"),
        ("Cineplex, downtown Vancouver", "two tickets in downtown Vancouver"),
        ("", "a haircut"),
    ):
        assert area_in(place, said, "Vancouver") == ""


async def test_no_to_a_booking_is_not_asked_again(settings):
    """Live, 24 December: "Don't" was pressed and the same card came straight back."""
    booking.save(settings.data_dir, {"first_name": "Ana", "email": "ana@example.com"})
    brain, rec = make_brain(settings)
    brain._turn_id = "turn_a"
    args = {"what": "2 tickets", "url": "https://cinema.example.com/"}
    task = asyncio.create_task(brain._book(args))
    while not brain.hub._pending:
        await asyncio.sleep(0.01)
    brain.hub.resolve(next(iter(brain.hub._pending)), False)
    assert "said no" in await task
    assert "already said no" in await brain._book(args)
    assert len(rec.of("confirm")) == 1


def test_tickets_for_no_film_in_particular():
    from pyxi.booking_find import film_unnamed

    for what in ("2 movie tickets", "two seats for a movie tonight around 8", "Movie tickets for 2 people"):
        assert film_unnamed(what), what
    for what in ("2 tickets for Dune: Part Three", "movie tickets for Starfall", "a haircut", "two seats for Hamlet"):
        assert not film_unnamed(what), what


async def test_salons_come_off_the_map_and_the_ones_that_book_online_lead():
    """Live, 24 December: "a haircut near downtown Vancouver" was offered no salon at all."""
    from pyxi import booking_map

    pages = {
        "https://near.example.com/": '<a href="/about">About</a>',
        "https://books.example.com/": '<a class="b" href="/book-now"><span>Book now</span></a>',
        "https://asks.example.com/": '<a href="/contact-us">Book an appointment</a>',
        "https://fresh.example.com/": '<a href="https://www.fresha.com/a/fresh">See our menu</a>',
    }

    async def get(url, limit):
        return pages[url].encode(), "text/html"

    async def spot(area, cc):
        return {"lat": 49.28, "lon": -123.12, "exact": True}

    async def elements(filters, here, radius):
        assert filters == ['["shop"="hairdresser"]']
        names = ("near", "asks", "books", "fresh")
        rows = [{"lat": 49.28 + i / 1000, "lon": -123.12, "tags": {"name": n.title() + " Hair", "website": f"https://{n}.example.com/"}} for i, n in enumerate(names)]
        return [*rows, {"lat": 49.28, "lon": -123.12, "tags": {"name": "No Site Hair"}}]

    got = await booking_map.places("a haircut", "downtown Vancouver", get=get, elements=elements, spot=spot)
    assert [o.name for o in got] == ["Books Hair", "Fresh Hair", "Near Hair", "Asks Hair"]
    assert [o.url for o in got[:2]] == ["https://books.example.com/book-now", "https://www.fresha.com/a/fresh"]
    assert "books online" in got[0].about and "books online" not in got[2].about + got[3].about
    assert await booking_map.places("a passport", "Vancouver", get=get, elements=elements, spot=spot) == []


async def test_a_map_that_fails_leaves_the_search():
    from pyxi import booking_map
    from pyxi.booking_find import Option, together

    async def broken(area, cc):
        raise OSError("down")

    assert await booking_map.places("a haircut", "Vancouver", spot=broken) == []
    a, b = Option("Corner Hair", "corner.example.com", "https://corner.example.com"), Option("Other", "other.example.com", "https://other.example.com")
    assert together([a], [Option("corner hair", "x.example.com", "https://x.example.com"), b]) == [a, b]
