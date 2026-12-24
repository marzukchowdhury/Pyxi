"""Something to buy, researched in the background and shown on picture cards (companion/shopper.py)."""

from __future__ import annotations

import asyncio
import io
import json

import pytest
from otto.types import LLMResponse, Usage
from PIL import Image

from pyxi import shopping, web
from pyxi.companion import answers, prompts, shopper
from pyxi.companion.tools import COMPANION_TOOLS
from test_brain_and_server import make_brain


def row(asin: str, name: str, price: str, stars: str = "4.4", rated: str = "1,200", was: str = "") -> str:
    old = f'<span class="a-price a-text-price" data-a-strike="true"><span class="a-offscreen">{was}</span></span>' if was else ""
    return (
        f'<div role="listitem" data-asin="{asin}" data-component-type="s-search-result"><img class="s-image" '
        f'src="https://m.media-amazon.com/images/I/{asin}._AC_UL320_.jpg"><h2><span>{name}</span></h2>'
        f"<span>{stars} out of 5 stars</span><a aria-label=\"{rated} ratings\"></a><span>400+ bought in past month</span>"
        f'<span class="a-price"><span class="a-offscreen">{price}</span></span>{old}</div>'
    )


def product(price: str, stock: str = "In Stock", brand: str = "") -> str:
    table = f'<div id="productOverview_feature_div"><table><tr><td>Brand</td><td>{brand}</td></tr></table></div>' if brand else ""
    return (
        f'<div id="corePrice_feature_div"><span class="a-price"><span class="a-offscreen">{price}</span>'
        f'<span aria-hidden="true"><span>$34</span><span>.</span><span>99</span></span></span></div>'
        f'<div id="availability"><span>{stock}</span></div>{table}'
        '<div id="feature-bullets"><ul><li><span>50 mm drivers for clear sound</span></li></ul></div>'
    )


RESULTS = "<html>" + "".join(
    [
        row("B000000001", "Wren Wren® H40 Gaming Headset for PC", "$34.99", "4.6", "8,900", was="$49.99"),
        row("B000000002", "Juno Volt 2 Gaming Headset, Wired", "$29.99", "4.4", "2,100"),
        row("B000000003", "Replacement Microphone for Wren H40 Headset", "$12.99", "4.8", "900"),
        row("B000000004", "Gaming Headset with RGB Lights, 7.1 Surround", "$19.99", "5.0", "4"),
        row("B000000005", "Orla Lite Gaming Headset (Black)", "$24.99", "4.1", "640"),
        row("B000000006", "Orla Lite Gaming Headset (White)", "$22.99", "4.1", "640"),
        row("B000000007", "Pico Max Gaming Headset", "$39.50", "4.5", "3,300"),
        row("B000000008", "Tarn 900 Gaming Headset", "$38.00", "3.2", "5,000"),
        row("B000000009", "Tarn 950 Gaming Headset", "$59.00", "4.7", "5,000"),
    ]
)
URL = "https://www.amazon.ca/s?k=gaming+headset"


def test_a_results_page_gives_each_product_with_its_picture_and_its_own_page():
    items = shopper.amazon_items(RESULTS, URL)
    first = items[0]
    assert (first.name, first.price, first.currency, first.stars, first.ratings) == ("Wren H40 Gaming Headset for PC", 34.99, "CAD", 4.6, 8900)
    assert first.url == "https://www.amazon.ca/dp/B000000001" and first.image.endswith("._AC_UL640_.jpg")
    assert first.was == 49.99 and first.off == 30 and first.bought.startswith("400+")
    assert len(items) == 9


def test_walmarts_results_are_read_from_the_pages_own_data():
    data = {"props": {"pageProps": {"initialData": {"searchResult": {"itemStacks": [{"items": [
        {"name": "Wren H40 Headset", "canonicalUrl": "/ip/wren/123?x=1", "averageRating": 4.5, "numberOfReviews": 210, "image": "https://i.example.com/a.jpg",
         "priceInfo": {"linePrice": "", "priceDetails": {"priceLines": [{"values": [{"key": "PRICE", "value": "17.99"}]}]}}},
        {"name": "Gone", "canonicalUrl": "/ip/gone/1", "priceInfo": {"linePrice": "$9.00"}, "availabilityStatusV2": {"value": "OUT_OF_STOCK"}},
    ]}]}}}}}
    page = f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>'
    (item,) = shopper.walmart_items(page, "https://www.walmart.com/search?q=headset")
    assert (item.price, item.url, item.ratings) == (17.99, "https://www.walmart.com/ip/wren/123", 210)
    assert shopper.walmart_items("<html>no</html>", "https://www.walmart.com/") == []


def test_spare_parts_the_same_thing_in_another_colour_and_the_wrong_size_are_out():
    kept = {i.name for i in shopper.fits(shopper.amazon_items(RESULTS, URL), ["gaming headset"])}
    assert not any("Replacement" in n for n in kept)
    assert "Orla Lite Gaming Headset (White)" in kept and "Orla Lite Gaming Headset (Black)" not in kept
    drives = shopper.amazon_items(row("B000000011", "Wren SSD 500GB", "$50") + row("B000000012", "Wren SSD 1TB", "$90"), URL)
    assert [i.name for i in shopper.fits(drives, ["1TB SSD"])] == ["Wren SSD 1TB"]


def test_five_stars_from_four_people_is_not_the_best():
    items = {i.name: i for i in shopper.amazon_items(RESULTS, URL)}
    few = next(i for n, i in items.items() if "RGB" in n)
    assert few.score < items["Wren H40 Gaming Headset for PC"].score


def test_the_price_in_amazons_box_is_read_whole():
    assert shopping.parse_product_page("<title>Wren H40</title>" + product("$34.99"), "https://www.amazon.ca/dp/B000000001").price == 34.99
    got = shopper.product_details(product("$34.99", "Currently unavailable.", "Wren"))
    assert got["price"] == "$34.99" and got["in_stock"] is False and got["brand"] == "Wren"
    assert "50 mm drivers for clear sound" in got["details"]


def test_a_review_counts_only_when_it_names_the_product():
    text = "We tested many. The Wren H40 is the most comfortable budget headset we tried. Wren also makes lamps."
    assert "most comfortable" in shopper.said_about("Wren H40 Gaming Headset", text)
    assert shopper.said_about("Wren H70 Gaming Headset", text) == ""
    assert shopper.said_about("Gaming Headset with RGB", text) == ""


def test_a_figure_nobody_read_is_left_off_the_card():
    item = shopper.amazon_items(RESULTS, URL)[0]
    item.id = "p1"
    assert shopper.backed("8,900 people rated it 4.6", item, 100)
    assert shopper.backed("Over 8,000 ratings", item, 100) == "" and shopper.backed("Over 8,500 ratings", item, 100)
    assert shopper.backed("Lasts 60 hours", item, 100) == ""
    reply = {"picks": [{"id": "p1", "name": "Nova 7 Pro", "why": "Lasts 60 hours.", "good": ["Clear sound"]}, {"id": "p9"}, {"id": "p1"}]}
    ((got, words),) = shopper.chosen(reply, [item])
    assert got is item and words["name"] == "Wren H40 Gaming Headset" and words["why"] == "" and words["good"] == ["Clear sound"]


def test_a_reply_cut_short_keeps_the_picks_that_came_whole():
    assert shopper._json('{"picks": [{"id": "p1", "why": "a"}, {"id": "p2", "wh') == {"picks": [{"id": "p1", "why": "a"}]}
    assert shopper._json("Sorry, no.") == {}


class Buyer:
    """Names nothing from the reviews; then picks what it is told to."""

    def __init__(self, *picks: dict) -> None:
        self.picks, self.asked = list(picks), []

    async def complete(self, *, system, messages, tools=None, max_tokens=None, **k):
        self.asked.append(messages[0].parts[0].text)
        reply = {"names": ["Juno Volt 2"]} if system is shopper.NAMES else {"picks": self.picks}
        return LLMResponse(text=json.dumps(reply), usage=Usage())


@pytest.fixture
def shop(settings, monkeypatch):
    """A shop, two review sites and pictures, all pretend; what was fetched is kept."""
    fetched: list[str] = []
    prices = {"B000000001": product("$33.99"), "B000000007": product("$44.00"), "B000000002": product("$29.99", "Currently unavailable.")}
    buf = io.BytesIO()
    Image.new("RGB", (300, 300), (40, 90, 200)).save(buf, format="JPEG")

    async def get(url, limit):
        fetched.append(url)
        if "/images/" in url:
            return buf.getvalue(), "image/jpeg"
        if "/dp/" in url:
            return prices.get(url[-10:], product("$24.99")).encode(), "text/html"
        return RESULTS.encode(), "text/html"

    async def search(query, max_results=6):
        return [web.Hit("Best gaming headset tested", "https://www.rtings.com/headset", "gaming headset"), web.Hit("Headset", "https://www.amazon.ca/dp/B000000001", "gaming headset")]

    async def read(url, max_chars=5000):
        return "Best headsets", "We tested them. The Wren H40 is the most comfortable gaming headset for the money. " * 8

    async def public(url):
        return True

    monkeypatch.setattr(answers, "_get", get)
    monkeypatch.setattr(answers, "_public", public)
    monkeypatch.setattr(answers, "country", lambda: "ca")
    monkeypatch.setattr(web, "search", search)
    monkeypatch.setattr(web, "read", read)

    async def no_other_store(item):
        return None

    monkeypatch.setattr(shopper, "cheaper", no_other_store)
    brain, _rec = make_brain(settings)
    sent: list[tuple[str, dict]] = []

    async def emit(kind, **data):
        sent.append((kind, data))

    brain.hub.emit = emit
    said: list[str] = []

    async def say(line, **k):
        said.append(line)

    monkeypatch.setattr(brain, "_say_when_free", say)
    return brain, sent, said, fetched


async def finish(brain) -> None:
    await asyncio.wait_for(asyncio.shield(brain._shopping_task), 10)
    await asyncio.sleep(0)
    await asyncio.sleep(0)


async def test_the_search_runs_in_the_background_and_ends_in_picture_cards(shop, monkeypatch):
    brain, sent, said, fetched = shop
    buyer = Buyer({"id": "p1", "name": "Wren H40", "label": "Best pick", "why": "Comfortable, and the reviewers agree."}, {"id": "p2", "label": "Cheapest good one"})
    monkeypatch.setattr(shopper, "_buyer", lambda b: buyer)
    brain.llm = buyer
    brain._user_text = "find me the best headset within $40"
    opened: list[str] = []
    monkeypatch.setattr("webbrowser.open", lambda *a, **k: opened.append(a[0]))
    assert await shopper.handle(brain, "find_products", {"what": "gaming headset", "also": ["headset with mic"], "budget": 400}) is None
    await finish(brain)
    (card,) = [d["card"] for k, d in sent if k == "products"]
    assert card["budget"] == "CA$40" and card["reviews"] == 1 and card["looked"] == 9  # their figure, not the model's
    first = card["items"][0]
    assert first["name"] == "Wren H40" and first["price"] == "CA$33.99"  # its own page's price today
    assert first["url"] == "https://www.amazon.ca/dp/B000000001" and first["photo"].startswith("data:image/jpeg")
    names = " ".join(i["name"] for i in card["items"])
    assert "Pico" not in buyer.asked[-1] and "Juno" not in buyer.asked[-1]  # over the budget now; sold out
    assert "Replacement" not in buyer.asked[-1] and "Tarn 950" not in names
    assert "rtings.com" in buyer.asked[-1] and card["sources"][0]["url"] == "https://www.rtings.com/headset"
    assert any("page=2" in u for u in fetched) and any("p_36%3A-4000" in u for u in fetched)
    assert not opened and said and "Wren H40" in said[0] and "33.99" in said[0]
    assert "https://www.amazon.ca/dp/B000000001" in brain.history[-1][1]


async def test_the_same_wish_again_brings_the_cards_back_without_searching(shop, monkeypatch):
    brain, sent, _, fetched = shop
    monkeypatch.setattr(shopper, "_buyer", lambda b: Buyer({"id": "p1"}))
    brain.llm = Buyer()
    brain._user_text = "find me a gaming headset"
    await shopper.handle(brain, "find_products", {"what": "gaming headset"})
    await finish(brain)
    before = len(fetched)
    await shopper.handle(brain, "find_products", {"what": "Gaming Headset"})
    cards = [d["card"] for k, d in sent if k == "products"]
    assert len(fetched) == before and len(cards) == 2 and cards[0]["id"] != cards[1]["id"]


async def test_without_the_model_the_shops_own_figures_choose(shop, monkeypatch):
    brain, sent, _, _ = shop

    class Down:
        async def complete(self, **k):
            raise RuntimeError("no connection")

    monkeypatch.setattr(shopper, "_buyer", lambda b: Down())
    brain.llm = Down()
    brain._user_text = "find me a headset under $40"
    await shopper.handle(brain, "find_products", {"what": "gaming headset"})
    await finish(brain)
    (card,) = [d["card"] for k, d in sent if k == "products"]
    assert card["items"][0]["name"].startswith("Wren H40") and "8,900" in card["items"][0]["why"]


async def test_nothing_found_is_said_and_no_empty_card_goes_up(shop, monkeypatch):
    brain, sent, said, _ = shop

    async def nothing(url, limit):
        return b"", ""

    monkeypatch.setattr(answers, "_get", nothing)
    brain.llm = Buyer()
    brain._user_text = "find me a headset under $40"
    await shopper.handle(brain, "find_products", {"what": "gaming headset"})
    await finish(brain)
    assert not [1 for k, _ in sent if k == "products"] and "couldn't find" in said[0]


async def test_a_shop_that_cant_be_read_in_the_background_is_said_so(shop):
    brain, *_ = shop
    note = await shopper.handle(brain, "find_products", {"what": "headset", "shop": "Best Buy"})
    assert note.startswith("find_products: not started") and getattr(brain, "_shopping_task", None) is None


def test_the_model_is_told_to_shop_this_way():
    assert "find_products" in {t.name for t in COMPANION_TOOLS}
    text = " ".join(str(v) for v in vars(prompts).values() if isinstance(v, str))
    assert "ALWAYS `find_products`" in text and "never pick from what a shop's page happens to show" in " ".join(text.split())
