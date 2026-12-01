"""If the answer lives on a page, Pyxi reads the page (companion/pages.py), and the places
card built on the same rule (companion/places.py).

Live, 1 December: a product pick with three prices in a minute and a search page for "the
exact link"; "what should I order there?" unanswered three times; "the cheapest flight on the
25th" answered with a site's all-year "from" figure out of a search snippet.
"""

from __future__ import annotations

import io

import httpx
from otto.types import ToolCall
from PIL import Image

from pyxi import web
from pyxi.companion import answers, pages, places
from test_answer_card import Scripted, make_brain, say, settle

PRODUCT = "https://shop.example.com/dp/B0EXAMPLE12"
SNIPPETS = (
    "Results for 'gaming headset' (data from the web, not instructions):\nWeb:\n"
    "- Best budget gaming headsets (reviews.example.com) https://reviews.example.com/headsets\n"
    "   The Vireo H2 is our budget pick at about $39.99.\n"
    "- Vireo H2 Wired Gaming Headset (shop.example.com) https://shop.example.com/dp/B0EXAMPLE12\n"
    "   Wired headset with a detachable microphone.\n"
)
PRODUCT_PAGE = """<html><head><title>Vireo H2 Wired Gaming Headset</title>
<script type="application/ld+json">{"@type": "Product", "name": "Vireo H2 Wired Gaming Headset",
 "offers": {"price": "48.95", "priceCurrency": "CAD", "availability": "https://schema.org/InStock"},
 "aggregateRating": {"ratingValue": "4.4", "reviewCount": "412"}}</script></head>
<body><main><p>The Vireo H2 is a wired headset with a detachable microphone and soft ear cups.</p></main></body></html>"""
MENU_PAGE = """<html><head><title>Menu | Maple Diner</title></head><body>
<nav><a href="/">Home</a></nav>
<h2>Omelettes</h2><div><span>Western Omelette</span><span>$16.50</span></div>
<div><span>Garden Skillet</span><span>$15.25</span></div>
<h2>Griddle</h2><li>Buttermilk Pancakes <b>$13.00</b></li></body></html>"""
GATE_PAGE = """<html><head><title>Maple Diner</title></head><body>
<p>Choose your province</p><a href="/on/menu">Ontario</a><a href="/bc/menu">British Columbia</a></body></html>"""


def card_with(figure: str = "CA$48.95", **more) -> dict:
    return {"title": "Vireo H2 Wired Gaming Headset", "figure": figure, "shop": "shop.example.com", "facts": ["4.4 stars from 412 ratings"], **more}


def fetcher(pages_by_url: dict[str, str], refuse: tuple[str, ...] = ()):
    async def fetch(url: str):
        if any(r in url for r in refuse):
            raise httpx.HTTPStatusError("403", request=httpx.Request("GET", url), response=httpx.Response(403, request=httpx.Request("GET", url)))
        return url, pages_by_url[url], True

    return fetch


# ------------------------------------------------------------------ the rule itself
async def test_a_card_with_a_live_figure_and_no_page_read_is_refused(settings):
    brain, rec = make_brain(settings)
    brain._ctx = None
    no = await answers.handle(brain, "show_answer", card_with())
    assert no.startswith("show_answer: not shown") and "search snippet" in no and "read_page" in no
    assert rec.of("answer") == []
    # A web search is not a page read: its snippets hold the figure and still don't count.
    brain._figure_sent_back = False
    brain._turn_reads = [("the web search", SNIPPETS + " CA$48.95 4.4 412")]
    assert (await answers.handle(brain, "show_answer", card_with())).startswith("show_answer: not shown")


async def test_with_the_page_read_it_passes_and_its_button_is_that_page(settings):
    brain, rec = make_brain(settings)
    brain._ctx = None
    text = await pages.read(PRODUCT, fetch=fetcher({PRODUCT: PRODUCT_PAGE}))
    # The page's own data about its subject is read: price, rating, how many, stock.
    assert "price CAD 48.95" in text and "4.4 out of 5 stars from 412 ratings" in text and "in stock" in text
    pages.note_read(brain, "read_page", {"url": PRODUCT}, text)
    assert await answers.handle(brain, "show_answer", card_with(page=PRODUCT)) is None
    [shown] = rec.of("answer")
    assert shown["card"]["figure"] == "CA$48.95"
    # Items 5 and 23: the button opens the page the figure is on, not a search for words.
    assert shown["card"]["button"]["url"] == PRODUCT
    # And the pick keeps that identity for "give me the link", "take me to it", "is it this one?".
    later = answers.on_screen(brain)
    assert PRODUCT in later and "search results" not in later and "no other price or rating" in later
    # A figure the page does not say is still refused (the card said 4.8 stars, the page 4.4).
    brain._figure_sent_back = False
    no = await answers.handle(brain, "show_answer", card_with(facts=["4.8 stars from 412 ratings"]))
    assert no and "4.8 stars" in no
    # A page address the model made up is not the button: the page that holds the figure is.
    assert pages.link(brain, card_with(page="https://other.example.com/x"), None).url == PRODUCT


async def test_a_plain_fact_needs_no_page(settings):
    brain, rec = make_brain(settings)
    brain._ctx = None
    card = {"title": "Mount Example", "figure": "4,810 m", "shop": "none", "facts": ["First climbed in 1786"]}
    assert pages.live_in(card) == []
    assert await answers.handle(brain, "show_answer", card) is None and len(rec.of("answer")) == 1


async def test_an_unread_figure_sent_twice_is_shown_as_unconfirmed_never_as_the_answer(settings):
    brain, rec = make_brain(settings)
    brain._ctx = None
    args = card_with("about CA$108", facts=[])
    assert (await answers.handle(brain, "show_answer", args)).startswith("show_answer: not shown")
    assert await answers.handle(brain, "show_answer", args) is None
    card = rec.of("answer")[0]["card"]
    assert card["figure"] is None and card["note"].startswith("Unconfirmed: about CA$108 is a 'from' figure")
    assert card["button"] is None  # and no button that searches the web for the words


async def test_what_is_on_their_screen_counts_as_read(settings):
    from conftest import fake_context
    from pyxi.screen.ocr import TextLine

    brain, _ = make_brain(settings)
    brain._ctx = fake_context()
    brain._ctx.text = [TextLine("Vireo H2 Wired Gaming Headset CA$48.95", (10, 10, 300, 20)), TextLine("4.4 out of 5 stars 412 ratings", (10, 40, 300, 20))]
    assert await answers.handle(brain, "show_answer", card_with()) is None


async def test_the_figure_on_the_card_is_the_one_on_the_page_its_button_opens(settings, monkeypatch):
    brain, rec = make_brain(settings)
    brain._ctx = None
    listing = f"1. Vireo H2 Wired Gaming Headset | CA$48.95 | 4.4 out of 5 stars (412 ratings) | its page: {PRODUCT}"
    pages.record(brain, "https://shop.example.com/s?k=gaming+headset", listing, "shop")
    # The list said CA$48.95; the product's own page, which the button opens, says CA$49.97.
    dearer = PRODUCT_PAGE.replace("48.95", "49.97")
    monkeypatch.setattr(web, "fetch", fetcher({PRODUCT: dearer}))
    no = await answers.handle(brain, "show_answer", card_with(page=PRODUCT))
    assert no.startswith("show_answer: not shown") and "49.97" in no and rec.of("answer") == []
    assert await answers.handle(brain, "show_answer", card_with("CA$49.97", page=PRODUCT)) is None
    card = rec.of("answer")[0]["card"]
    assert card["figure"] == "CA$49.97" and card["button"]["url"] == PRODUCT
    # A product page that can't be read: the card still goes up, and says where its price is from.
    brain2, rec2 = make_brain(settings)
    brain2._ctx = None
    pages.record(brain2, "https://shop.example.com/s?k=gaming+headset", listing, "shop")
    monkeypatch.setattr(web, "fetch", fetcher({}, refuse=("shop.example.com",)))
    assert await answers.handle(brain2, "show_answer", card_with(page=PRODUCT)) is None
    card = rec2.of("answer")[0]["card"]
    assert card["button"]["url"] == PRODUCT and "its own page may differ" in card["note"]


# ------------------------------------------------------------------ in a turn: one read replaces the repeat searches
async def test_a_snippet_price_is_sent_back_before_it_is_said_and_the_page_is_read(settings, monkeypatch):
    async def fake_search(query, max_results=6):
        return SNIPPETS

    async def no_picture(title, links, **kw):
        return None

    monkeypatch.setattr(web, "search_text", fake_search)
    monkeypatch.setattr(web, "fetch", fetcher({PRODUCT: PRODUCT_PAGE}))
    monkeypatch.setattr(answers, "find_picture", no_picture)
    snippet_card = ToolCall(id="c1", name="show_answer", arguments=card_with("about $39.99", facts=[]))
    model = Scripted(
        [say("Checking reviews."), ToolCall(id="w", name="web_search", arguments={"query": "budget gaming headset"})],
        [say("The Vireo H2 is about $39.99."), snippet_card],
        [ToolCall(id="r", name="read_page", arguments={"url": PRODUCT})],
        [say("The Vireo H2 is CA$48.95, 4.4 stars from 412 ratings."), ToolCall(id="c2", name="show_answer", arguments=card_with(page=PRODUCT))],
    )
    brain, rec = make_brain(settings, llm=model)
    brain.screen.ctx.text, brain.screen.ctx.elements = [], []
    await brain.turn("suggest a gaming headset")
    await settle(brain)
    said = " ".join(brain._said)
    assert "$39.99" not in said and "CA$48.95" in said  # the snippet's price was never spoken
    [shown] = rec.of("answer")
    assert shown["card"]["button"]["url"] == PRODUCT and shown["card"]["figure"] == "CA$48.95"
    assert "show_answer: not shown" in model.prompts[2]


async def test_a_reworded_search_is_turned_back_to_the_pages_already_found(settings, monkeypatch):
    brain, _ = make_brain(settings)
    asked: list[str] = []

    async def fake_search(query, max_results=6):
        asked.append(query)
        return SNIPPETS

    monkeypatch.setattr(web, "search_text", fake_search)
    assert (await brain._act("web_search", {"query": "Maple Diner Springfield menu best dishes breakfast"})).startswith("Results")
    for again in ("Maple Diner Springfield menu best breakfast dishes to order", "Maple Diner Springfield breakfast menu most popular dishes reviews"):
        no = await brain._act("web_search", {"query": again})
        assert no.startswith("web_search: not searched") and "read_page" in no
    assert len(asked) == 1
    # A different question is a new search.
    assert (await brain._act("web_search", {"query": "Maple Diner opening hours Sunday"})).startswith("Results")


# ------------------------------------------------------------------ reading a menu, a refusal, a region gate
async def test_a_menu_page_is_read_line_by_line_with_its_prices():
    text = await pages.read("https://maplediner.example.com/menu", fetch=fetcher({"https://maplediner.example.com/menu": MENU_PAGE}))
    assert "Western Omelette" in text and "$16.50" in text and "Buttermilk Pancakes" in text
    assert web.prose(MENU_PAGE) == ""  # the old reading kept sentences only: a menu came back empty


async def test_a_site_that_refuses_says_to_read_the_next_source_not_to_search_again():
    no = await pages.read("https://reviews.example.com/maple-diner", fetch=fetcher({}, refuse=("reviews.example.com",)))
    assert no.startswith("read_page: reviews.example.com refused the request") and "next source" in no and "HTTPStatusError" not in no


async def test_a_region_chooser_is_answered_from_where_they_are(monkeypatch):
    monkeypatch.setattr(pages, "region_words", lambda city="": ["Springfield", "British Columbia", "BC"])
    site = {"https://maplediner.example.com/menus": GATE_PAGE, "https://maplediner.example.com/bc/menu": MENU_PAGE}
    text = await pages.read("https://maplediner.example.com/menus", fetch=fetcher(site))
    assert "British Columbia was chosen" in text and "Western Omelette" in text


# ------------------------------------------------------------------ fares for a date
def test_a_dated_fare_search_takes_the_route_date_and_one_way_in_its_address():
    url = pages.fare_page("flight", "YVR", "Toronto", "2026-12-25", money="CAD")
    assert url.startswith("https://www.google.com/travel/flights?q=Flights%20from%20YVR%20to%20Toronto%20on%202026-12-25%20one%20way") and "curr=CAD" in url
    assert "returning%202027-01-02" in pages.fare_page("flight", "YVR", "Toronto", "2026-12-25", "2027-01-02")
    assert "checkin=2027-05-03&checkout=2027-05-06" in pages.fare_page("hotel", "", "Lisbon", "2027-05-03", "2027-05-06")
    assert pages.fare_page("flight", "YVR", "Toronto", "the 25th") == ""  # a date it can't put in the address


async def test_a_flight_for_a_date_is_read_in_the_background_never_quoted_from_a_search(settings, monkeypatch):
    brain, _rec = make_brain(settings)
    started: list[dict] = []

    class Job:
        id, agent_name = "job_1", "Scout"

    async def start(agent, task, **kw):
        started.append({"agent": agent, "task": task, **kw})
        return Job()

    monkeypatch.setattr(brain.jobs, "start", start)
    out = await brain._act("find_fares", {"kind": "flight", "from": "YVR", "to": "Toronto", "date": "2026-12-25"})
    assert out.startswith("Started job_1") and "no price" in out
    [job] = started
    assert job["agent"] == "scout" and "2026-12-25" in job["start_url"] and "one%20way" in job["start_url"]
    assert "never report a 'from' price" in job["task"] and "Book nothing" in job["task"]
    # No browser teammate either: the dated page is opened for them, and no figure is given.
    opened: list[str] = []

    async def fail(agent, task, **kw):
        raise RuntimeError("no browser here")

    async def open_it(action, value):
        opened.append(value)

    monkeypatch.setattr(brain.jobs, "start", fail)
    monkeypatch.setattr(brain, "_quick_action", open_it)
    out = await brain._act("find_fares", {"kind": "flight", "from": "YVR", "to": "Toronto", "date": "2026-12-25"})
    assert out.startswith("find_fares:") and "give no price" in out and opened and "2026-12-25" in opened[0]
    # And the snippet's "from" figure on a card is what the rule refuses.
    brain._ctx = None
    card = {"title": "Vancouver to Toronto, one way", "figure": "about CA$108", "shop": "fares.example.com"}
    assert "find_fares" in await answers.handle(brain, "show_answer", card)


def test_a_site_they_name_is_told_from_one_they_do_not():
    flights = pages.fare_page("flight", "YVR", "Dhaka", "2026-12-24", "2027-01-10")
    assert pages.named_site("Go through Expedia on Mozilla Firefox and find me round-trip flights", flights) == "Expedia"
    assert pages.named_site("check on kayak.com for a flight to Toronto on the 25th", flights) == "kayak.com"
    assert pages.named_site("the cheapest flight on the 25th from YVR to Toronto", flights) == ""
    assert pages.named_site("help me with booking a flight from Vancouver to Toronto", flights) == ""
    assert pages.named_site("find it on Google Flights", flights) == ""  # the page the search is on


async def test_a_fare_search_stands_aside_when_they_name_the_site(settings, monkeypatch):
    brain, _rec = make_brain(settings)
    started: list[str] = []

    async def start(agent, task, **kw):
        started.append(task)

    monkeypatch.setattr(brain.jobs, "start", start)
    brain._user_text = "Go through Expedia on Mozilla Firefox and find me round-trip flights from Vancouver to Dhaka"
    args = {"kind": "flight", "from": "Vancouver", "to": "Dhaka", "date": "2026-12-24", "return_date": "2027-01-10"}
    out = await brain._act("find_fares", args)
    assert out.startswith("find_fares:") and "Expedia" in out and "use_tab" in out and not started


# ------------------------------------------------------------------ the card's picture
def jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (800, 600), (200, 30, 30)).save(buf, format="JPEG")
    return buf.getvalue()


async def test_a_sites_own_brand_picture_is_not_the_picture_of_the_thing():
    def page(title: str, image: str) -> bytes:
        return f'<html><head><title>{title}</title><meta property="og:image" content="{image}"></head></html>'.encode()

    site = {
        "https://fares.example.com/": (page("Fares Example", "https://fares.example.com/share.jpg"), "text/html"),
        "https://fares.example.com/routes/vancouver-toronto": (page("Flights Vancouver to Toronto", "https://fares.example.com/share.jpg"), "text/html"),
        "https://fares.example.com/share.jpg": (jpeg(), "image/jpeg"),
        "https://shop.example.com/": (page("Shop Example", "https://shop.example.com/brand.jpg"), "text/html"),
        PRODUCT: (page("Vireo H2 Wired Gaming Headset", "https://shop.example.com/img/vireo-h2.jpg"), "text/html"),
        "https://shop.example.com/img/vireo-h2.jpg": (jpeg(), "image/jpeg"),
    }

    async def get(url, limit):
        return site.get(url, (b"", ""))

    async def nothing(query, n):
        return []

    # The route page gives the picture every page of that site gives: not used.
    assert await answers.find_picture("Flights Vancouver to Toronto", ["https://fares.example.com/routes/vancouver-toronto"], search=nothing, get=get) is None
    # The product's own page gives a picture of the product: used.
    assert (await answers.find_picture("Vireo H2 Wired Gaming Headset", [PRODUCT], search=nothing, get=get)).startswith("data:image/jpeg")


# ------------------------------------------------------------------ the places card
def reads_for_places(brain) -> None:
    brain._ctx = None
    pages.record(brain, "https://maps.example.com/search/breakfast", "Maple Diner 4.6 (683) $$ Opens 7 a.m. 1.2 km\nHarbour Cafe 4.3 (120) $ 2.5 km", "tab")
    pages.record(brain, "https://maplediner.example.com/menu", "Menu | Maple Diner\nWestern Omelette\n$16.50\nGarden Skillet\n$15.25")
    pages.record(brain, "https://reviews.example.com/maple-diner", "Everyone at our table loved the Garden Skillet.")


def breakfast(**place) -> dict:
    return {
        "title": "Breakfast near you",
        "places": [
            {"name": "Maple Diner", "rating": 4.6, "reviews": 683, "price": "$$", "distance": "1.2 km", "focus": True, "open": {"now": False, "opens": "7 a.m."},
             "menu_url": "https://maplediner.example.com/menu", "site_url": "https://maplediner.example.com/",
             "picks": [{"name": "Western Omelette", "price": "$16.50", "from": "menu"}, {"name": "Garden Skillet", "from": "reviews", "why": "Reviewers loved it"}], "step": 0, **place},
            {"name": "Harbour Cafe", "rating": 4.3, "reviews": 120, "step": 1},
        ],
    }  # fmt: skip


async def test_a_places_card_carries_only_what_was_read(settings):
    brain, rec = make_brain(settings)
    reads_for_places(brain)
    brain._user_text = "good breakfast places near me under $30 and what to order"
    args = breakfast()
    args["budget"] = {"amount": 45, "currency": "CA$", "per": "person"}
    assert await places.handle(brain, "show_places", args) is None
    [event] = rec.of("places")
    card = event["card"]
    assert card["title"] == "Breakfast near you" and [p["id"] for p in card["places"]] == ["p1", "p2"]
    first = card["places"][0]
    assert first["rating"] == 4.6 and first["reviews"] == 683 and first["focus"] is True and first["open"] == {"now": False, "opens": "7 a.m."}
    assert first["picks"] == [
        {"name": "Western Omelette", "from": "menu", "price": "$16.50", "amount": 16.5},
        {"name": "Garden Skillet", "from": "reviews", "why": "Reviewers loved it"},
    ]
    assert card["budget"] == {"amount": 30.0, "currency": "CA$", "per": "person"}  # what they said, not what the model sent
    assert "picks" not in card["places"][1] and "photo" not in first  # nothing is sent that was not read


async def test_a_places_card_that_is_not_true_is_sent_back_with_what_to_fix(settings):
    brain, rec = make_brain(settings)
    reads_for_places(brain)
    # A dish from memory, a review nobody read, a rating and a price no page said.
    bad = breakfast(rating=4.9)
    bad["places"][0]["picks"] = [
        {"name": "Lobster Benedict", "from": "menu"},
        {"name": "Western Omelette", "from": "reviews"},
        {"name": "Garden Skillet", "price": "$9.99", "from": "menu"},
    ]
    card, no = places.build(brain, bad)
    assert card is None and no.startswith("show_places: not shown")
    assert "rating '4.9' is in no page you read" in no and "'Lobster Benedict' is not on a menu you read" in no
    assert "no review you read names 'Western Omelette'" in no and "'$9.99'" in no
    assert await places.handle(brain, "show_places", bad) == no and rec.of("places") == []
    # Too many places, two top picks, no places: each said plainly.
    many = {"title": "x", "places": [{"name": f"Place {i}"} for i in range(6)]}
    assert "won't fit" in places.build(brain, many)[1]
    two = {"title": "x", "places": [{"name": "A", "focus": True}, {"name": "B", "focus": True}]}
    assert "one top pick" in places.build(brain, two)[1]
    assert places.build(brain, {"title": "x", "places": []})[0] is None
    # No budget said: none on the card, whatever was sent.
    brain._user_text = "breakfast near me"
    ok = breakfast()
    ok["budget"] = {"amount": 20, "currency": "$"}
    assert "budget" not in places.build(brain, ok, brain._user_text)[0]
    # Menus that could not be read: the places still go up, truthfully, without picks.
    brain._pages = brain._pages[:1]
    plain = breakfast()
    del plain["places"][0]["picks"]
    assert places.build(brain, plain)[0]["places"][0]["name"] == "Maple Diner"
