"""Three places' menus are read in one step, so "what should I order there" gets real dishes.

Live, 3 December: "suggest me places to go for breakfast and their best cuisine" got three
names and "I haven't checked their menus or hours yet". Earlier that morning a breakfast card
was sent back three times for figures no page held, and no menu was ever read.
"""

from __future__ import annotations

from types import SimpleNamespace

from pyxi.companion import pages, places
from pyxi.web import Hit

MENUS = {
    "https://jamcafes.com/vancouver/menu": "Page: Menu\nThe Charlie Bowl $18\nRed Velvet Pancakes $16\nChicken and Waffles $21\n" + "x" * 200,
    "https://brekabakery.com/menu": "Page: Menu\nAlmond Croissant $4.50\nBreakfast Sandwich $9\n" + "x" * 200,
}


async def fake_search(query: str, n: int = 6) -> list[Hit]:
    if "Jam Cafe" in query:
        return [
            Hit("Jam Cafe - Yelp", "https://www.yelp.ca/biz/jam-cafe-vancouver", "Reviews"),
            Hit("Menu | Jam Cafe Vancouver", "https://jamcafes.com/vancouver/menu", "Our menu"),
        ]
    if "Breka" in query:
        return [Hit("Breka Bakery & Cafe menu", "https://brekabakery.com/menu", "Menu")]
    return [Hit("Medina Cafe on Instagram", "https://www.instagram.com/medinacafe", "")]


async def fake_read(url: str) -> str:
    return MENUS.get(url, "read_page: that site refused the request.")


async def test_the_menus_are_read_together_and_count_as_read(settings):
    brain = SimpleNamespace(_pages=[], _user_text="what should I order")
    note = await places.read_menus(
        brain, {"places": ["Jam Cafe", "Breka Bakery & Cafe", "Medina Cafe"], "near": "Vancouver"},
        search=fake_search, read=fake_read,
    )
    assert "Red Velvet Pancakes" in note and "Almond Croissant" in note
    assert "## Medina Cafe\n(no menu page could be read)" in note  # Instagram is never tried
    # The menus are pages read this turn: a pick from them passes the card's check.
    card, no = places.build(
        brain,
        {
            "title": "Breakfast near you",
            "places": [
                {"name": "Jam Cafe", "menu_url": "https://jamcafes.com/vancouver/menu", "picks": [{"name": "Red Velvet Pancakes", "price": "$16", "from": "menu"}]},
                {"name": "Medina Cafe"},
            ],
        },
    )
    assert no == "" and card["places"][0]["picks"][0]["name"] == "Red Velvet Pancakes"
    assert pages.reads(brain)[0].url == "https://jamcafes.com/vancouver/menu"


async def test_no_menu_at_all_says_to_send_the_places_without_picks(settings):
    brain = SimpleNamespace(_pages=[])
    note = await places.read_menus(brain, {"places": ["Medina Cafe"], "near": "Vancouver"}, search=fake_search, read=fake_read)
    assert "No menu could be read" in note and pages.reads(brain) == []


def test_the_own_site_menu_page_is_tried_first():
    hits = [
        Hit("Jam Cafe reviews", "https://www.tripadvisor.ca/jam", "Jam Cafe"),
        Hit("Jam Cafe Vancouver", "https://jamcafes.com/", "Jam Cafe"),
        Hit("Menu | Jam Cafe", "https://jamcafes.com/vancouver/menu", ""),
    ]
    assert places._menu_pages("Jam Cafe", hits) == ["https://jamcafes.com/vancouver/menu", "https://jamcafes.com/"]


def test_what_the_menus_say_comes_back_to_the_model():
    # Live, 3 December (evening): read_menus was not a lookup, so the turn ended on "Reading
    # the menus..." and what they said was never read.
    from pyxi.companion.tools import INFO_TOOLS

    assert "read_menus" in INFO_TOOLS and "show_places" not in INFO_TOOLS


def test_a_card_without_dishes_goes_back_when_they_asked_what_to_order():
    from types import SimpleNamespace

    from pyxi.companion.places import _menus_first

    args = {"places": [{"name": "Henry's Kitchen"}, {"name": "Spacca Napoli"}]}
    asked = "Suggest places for dinner and tell me the best thing to order from their menu."
    brain = SimpleNamespace(_user_text=asked, _calls=[{"tool": "web_search"}])
    assert "read_menus" in _menus_first(brain, args)
    brain._calls.append({"tool": "read_menus"})  # read, and nothing came of it: may go as it is
    assert _menus_first(brain, args) == ""
    plain = SimpleNamespace(_user_text="Find me a cafe nearby", _calls=[])
    assert _menus_first(plain, args) == ""
    picked = {"places": [{"name": "Henry's Kitchen", "picks": [{"name": "Lasagna"}]}]}
    assert _menus_first(SimpleNamespace(_user_text=asked, _calls=[]), picked) == ""
