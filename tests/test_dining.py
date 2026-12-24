"""Somewhere to eat, found in the background (companion/dining.py) with real menus
(companion/menus.py). No network: every page here is made up."""

from __future__ import annotations

import asyncio
import types
from datetime import datetime

import pytest

from pyxi.companion import dining, menus
from pyxi.companion.dining import Dish, Place

EVE = datetime(2026, 11, 17, 19, 0)  # a Tuesday


# ------------------------------------------------------------------------------ reading a menu


def _menu(text: str, how: str = "page") -> list[tuple[str, str, str]]:
    return [(d.name, d.price, d.about) for d in dining.dishes_of(menus.Menu("x", text=text, how=how), None)]


def test_a_price_belongs_to_its_own_dish_however_the_page_is_laid_out():
    on_one_line = "RAMEN\nTonkotsu Ramen ........ $17.50\nMiso Ramen 16"
    assert [d[:2] for d in _menu(on_one_line)] == [("Tonkotsu Ramen", "$17.50"), ("Miso Ramen", "$16")]
    between = "Salads\nGarden Salad\nleaves, carrot, ginger dressing\n$9\nBlack Cod\nmiso, lime, sake glaze\n$28"
    assert _menu(between) == [("Garden Salad", "$9", "leaves, carrot, ginger dressing"), ("Black Cod", "$28", "miso, lime, sake glaze")]
    after = "Garden Salad\n$9\nleaves, carrot, ginger dressing\nBlack Cod\n$28\nmiso, lime, sake glaze"
    assert _menu(after) == _menu(between)


def test_a_second_size_a_drink_and_a_lone_price_are_not_dishes():
    got = _menu("Udon\nsmall $9\nHouse Sake $12\n$40\nLychee Martini $15\nKatsu Curry\n$19\n$24")
    assert ("Katsu Curry", "$19", "") in got and all("Sake" not in d[0] and "Martini" not in d[0] for d in got)
    assert all(d[1] not in ("$40", "$24") for d in got)


def test_a_name_is_a_name_not_the_whole_recipe():
    got = _menu("Risotto, pumpkin, tarragon, oyster mushrooms $25\nSQUASH RAVIOLI $24\nFish, Chips $19")
    assert got == [("Risotto", "$25", "pumpkin, tarragon, oyster mushrooms"), ("Squash Ravioli", "$24", ""), ("Fish, Chips", "$19", "")]


def test_a_blur_and_a_flat_logo_are_not_photographs():
    from PIL import Image, ImageFilter

    def shot(img):
        import base64
        import io

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()

    noise = Image.effect_noise((40, 30), 160).resize((360, 270)).convert("RGB")
    logo = Image.new("RGB", (360, 270), "white")
    logo.paste((200, 0, 0), (20, 20, 120, 120))
    assert dining._photo_like(shot(noise))
    assert not dining._photo_like(shot(noise.filter(ImageFilter.GaussianBlur(40))))
    assert not dining._photo_like(shot(logo))


def test_a_pdf_whose_prices_stand_apart_is_read_as_a_picture_instead():
    assert menus.in_order("\n".join(f"Dish number {c} {n}.50" for n, c in enumerate("abcdefgh", 10)))
    assert not menus.in_order("\n".join(f"{n}.50\nDish {c}" for n, c in enumerate("abcdefgh", 10)))


def test_dishes_kept_as_data_for_a_script_are_found():
    page = "<script>window.x=" + "[" + ",".join(f'{{"name":"Bowl {c}","id":3,"price":{1200 + n}}}' for n, c in enumerate("abcdefg")) + "]</script>"
    assert "Bowl a $12.00" in menus.words_of(page)


def test_the_links_followed_are_theirs_or_an_ordering_page():
    page = """<a href="/food/">Food</a><a href="/drinks/">Drink menu</a><a href="/files/dinner.pdf"><img alt="Dinner"></a>
    <a href="https://news.example.com/food-and-drink/story">Food</a><a href="https://order.example.net/shop/1">Order</a>
    <a href="https://www.opentable.ca/r/kaze">Reserve</a>"""
    links = menus.links_of(page, "https://www.kaze.example/")
    got = menus.worth_opening(links, "https://www.kaze.example/")
    assert set(got) == {"https://www.kaze.example/food/", "https://www.kaze.example/files/dinner.pdf", "https://order.example.net/shop/1"}
    assert menus.booking_link(links) == "https://www.opentable.ca/r/kaze"


def _site(pages: dict[str, str]):
    asked: list[str] = []

    async def get(url: str, limit: int):
        asked.append(url)
        return (pages[url].encode(), "text/html") if url in pages else (b"", "")

    async def nothing(q: str, n: int):
        return []

    return get, nothing, asked


class NoBrowser:
    def __init__(self) -> None:
        self.opened: list[str] = []

    async def open(self, url: str):
        self.opened.append(url)
        return "", ""


async def test_the_menu_a_link_away_is_found():
    get, none, _ = _site({
        "https://kaze.example/": '<p>Welcome</p><a href="/menu">Our menu</a>',
        "https://kaze.example/menu": "".join(f"<p>Bowl {c}</p><p>${n}.50</p>" for n, c in enumerate("abcdefg", 11)),
    })
    m = await menus.find("Kaze", "https://kaze.example/", "Vancouver", llm=None, spent=[], browser=None, get=get, search=none)
    assert (m.url, m.how) == ("https://kaze.example/menu", "page") and "Bowl a" in m.text


async def test_an_address_someone_else_has_now_is_not_theirs():
    get, none, asked = _site({"https://kaze.example/": "<p>Best Casino and Pokies. Slots! Casino bonus $10 $20 $30 $40 $50 $60 $70</p><a href='/menu'>menu</a>"})
    m = await menus.find("Kaze", "https://kaze.example/", "Vancouver", llm=None, spent=[], browser=None, get=get, search=none)
    assert m.taken and not m.text and not m.site and asked == ["https://kaze.example/"]


async def test_a_site_that_asks_whether_a_person_is_there_is_left_alone():
    get, none, _ = _site({"https://kaze.example/": "<script src='/cdn-cgi/challenge-platform/x.js'></script>Just a moment..."})
    browser = NoBrowser()
    m = await menus.find("Kaze", "https://kaze.example/", "Vancouver", llm=None, spent=[], browser=browser, get=get, search=none)
    assert not m.text and browser.opened == [] and "turned away" in m.tried


async def test_the_unseen_browser_never_asks_for_this_pc(monkeypatch):
    done: list[str] = []

    async def public(url: str) -> bool:
        return "192.168" not in url

    monkeypatch.setattr(menus.answers, "_public", public)

    def route(url: str):
        async def go():
            done.append("went " + url)

        async def stop():
            done.append("stopped " + url)

        return types.SimpleNamespace(request=types.SimpleNamespace(url=url, resource_type="fetch"), continue_=go, abort=stop)

    b = menus.Unseen()
    await b._only_public(route("http://192.168.0.1/admin"))
    await b._only_public(route("https://kaze.example/api"))
    assert done == ["stopped http://192.168.0.1/admin", "went https://kaze.example/api"]


# ------------------------------------------------------------------------------ hours and times


@pytest.mark.parametrize(
    ("hours", "want"),
    [
        ("Mo-Su 11:30-21:00", "21:00"),
        ("Mo-Fr 11:30-14:30,17:00-22:00; Sa,Su 12:00-23:00", "22:00"),
        ("Mo-Su 17:00-01:00; Tu off", ""),
        ("Fr-Mo 11:00-22:00", ""),
        ("Mo-Su 11:00-19:15", ""),  # about to close
        ("24/7", "24:00"),
        ("Mo-Su 11:00-22:00; PH off", "22:00"),
        ("sunrise-sunset", None),
        ("by appointment", None),
        ("", None),
    ],
)
def test_open_at_the_time_they_want(hours, want):
    assert dining.open_until(hours, EVE) == want


def test_last_nights_hours_run_past_midnight():
    assert dining.open_until("Mo 17:00-02:00", datetime(2026, 11, 17, 0, 30)) == "02:00"
    assert (dining.clock("22:00"), dining.clock("02:30"), dining.clock("24:00")) == ("10 pm", "2:30 am", "12 am")


def test_when_they_want_to_eat():
    now = datetime(2026, 11, 17, 15, 0)
    assert dining.eating_at("2026-11-18T18:30", "", now) == datetime(2026, 11, 18, 18, 30)
    assert dining.eating_at("", "dinner today please", now).hour == 19
    assert dining.eating_at("2026-11-17T12:00", "somewhere for lunch", now) == now  # gone already
    assert dining.eating_at("nonsense", "I'm hungry", now) == now


# ------------------------------------------------------------------------------ who is praised


def test_only_a_place_that_is_named_is_praised():
    text = "A good sushi night needs ginger. We loved Miku for its aburi, and Kisa Tanto is worth the wait."
    assert dining.said_about("Good Sushi Bar", text) == ""
    assert dining.said_about("Ginger Sushi", text) == ""
    assert dining.said_about("Miku", text).startswith("Miku for its aburi")
    assert dining.said_about("Kisa Tanto Restaurant", text).startswith("Kisa Tanto")
    assert dining.said_about("Miku", "a miku of things") == ""


async def test_a_site_is_theirs_only_when_it_says_so():
    pages = {
        "https://lighthousesushi.example/": "<title>Lighthouse Sushi</title><p>Sushi in Vancouver</p>",
        "https://oldmillplumkitchen.ca/": "<title>Oldmill Plum Kitchen</title><p>Home cooking in Vancouver since 2001</p>",
    }
    get, _, _ = _site(pages)

    async def search(q: str, n: int):
        return [types.SimpleNamespace(url="https://lighthousesushi.example/", title="", snippet="")]

    assert await dining._site_of("Lighthouse Indian Kitchen", "Vancouver", "ca", search=search, get=get) == ""
    assert await dining._site_of("Oldmill Plum Kitchen", "Vancouver", "ca", search=search, get=get) == "https://oldmillplumkitchen.ca/"
    assert await dining._site_of("Oldmill Plum Kitchen", "Toronto", "ca", search=search, get=get) == ""


def test_what_they_say_and_what_the_map_calls_it():
    assert "ramen" in dining.kinds("Japanese") and dining.kinds("dinner") == "" and dining.kinds("ethiopian food") == "ethiopian"
    assert dining.kinds("biryani", "Indian, Pakistani") == "biryani|indian|pakistani"
    assert dining.kinds("hot pot", 'chinese"];out;') == "pot|hot|chinese_out".replace("pot|hot", "hot|pot")
    assert dining.kinds("dinner", "japanese") == ""


# ------------------------------------------------------------------------------ choosing


def _place(**over) -> Place:
    p = Place(name="Kaze", site="https://kaze.example/", dishes=[Dish("Black Cod", "$24", 24.0, "miso glaze"), Dish("Miso Soup", "$5", 5.0), Dish("Uni Bowl", "$29", 29.0)], **over)
    p.id = "r1"
    p.menu = menus.Menu("Kaze", url="https://kaze.example/menu", how="page", text="x")
    return p


def _pick(*dishes, **over):
    return {"picks": [{"id": "r1", "label": "Best pick", "why": "Known for its cod.", "dishes": [{"name": n, "price": p} for n, p in dishes], **over}]}


def test_a_meal_is_what_the_menu_lists_and_fits_the_budget():
    got = dining.chosen(_pick(("Black Cod", "$24"), ("Uni Bowl", "$29"), ("Miso Soup", "$5")), [_place()], 30)
    assert [m["dish"].name for m in got[0]["meal"]] == ["Black Cod", "Miso Soup"] and got[0]["total"] == 29


def test_a_dish_or_price_the_menu_does_not_have_is_dropped():
    assert dining.chosen(_pick(("Wagyu Steak", "$24")), [_place()], 30) == []
    assert dining.chosen(_pick(("Black Cod", "$12")), [_place()], 30) == []


def test_a_figure_nobody_read_takes_the_line_off():
    got = dining.chosen(_pick(("Black Cod", "$24"), why="Rated 4.8 by 900 people."), [_place()], 30)
    assert got[0]["why"] == ""


def _wish(**over):
    return {"what": "japanese", "near": "", "budget": 30.0, "people": 0, "at": EVE, "needs": "", "said": "", **over}


def _card(place: Place, reply, **over):
    picks = dining.chosen(reply, [place], 30)
    return dining.card_of(_wish(**over), {"city": "Vancouver", "cc": "ca", "lat": 0, "lon": 0}, picks, looked=40, menus_read=6, guides_read=[], now=datetime(2026, 11, 17, 12, 0))


def test_the_card_and_the_question_that_goes_with_it():
    place = _place(phone="+1 604 555 0100", till="10 pm", book_url="https://www.opentable.ca/r/kaze")
    card = _card(place, _pick(("Black Cod", "$24"), ("Miso Soup", "$5")))
    item = card["items"][0]
    assert item["total"] == "$29" and item["menu_url"] == "https://kaze.example/menu" and "distance" not in item
    said = dining.spoken(card)
    assert "Kaze for the Black Cod and Miso Soup, $29 before tax and tip" in said and said.endswith("Want me to book you a table?")
    note = dining.remembered(_wish(), card)
    assert "opentable.ca/r/kaze" in note and "ask that first" in note and "find_food again" in note


def test_a_place_with_no_menu_online_is_said_to_have_none():
    place = _place(phone="+1 604 555 0100")
    place.dishes, place.site, place.menu = [], "", menus.Menu("Kaze")
    card = _card(place, _pick())
    item = card["items"][0]
    assert item["no_menu"] and "dishes" not in item and "menu_url" not in item and item["maps_url"].startswith("https://www.google.com/maps/")
    said = dining.spoken(card)
    assert "Their menu isn't online" in said and "their number is on the card" in said and "book" not in said


async def test_the_photos_come_after_the_card_and_only_while_it_is_up(monkeypatch):
    card = _card(_place(), _pick(("Black Cod", "$24")))
    sent = []

    async def emit(kind, **kw):
        sent.append((kind, kw["card"]["items"][0].get("photo")))

    async def found(pick, llm, spent):
        return {"": "data:image/jpeg;base64,xx"}

    monkeypatch.setattr(dining, "pictures", found)
    b = types.SimpleNamespace(llm=None, hub=types.SimpleNamespace(emit=emit), turns=types.SimpleNamespace(add_spend=lambda *a: None), _dining=("k", card, 0))
    await dining.add_pictures(b, card, [{}])
    assert sent == [("dining", "data:image/jpeg;base64,xx")]
    b._dining = ("other", {}, 0)
    await dining.add_pictures(b, card, [{}])
    assert len(sent) == 1


async def test_a_photo_of_the_menu_is_never_the_food(monkeypatch):
    place = _place()
    place.menu.home = '<img src="/a.jpg"><img src="/b.jpg"><img src="/logo.png">'

    async def shrunk(url):
        return f"data:{url}"

    class Llm:
        async def complete(self, **kw):
            return types.SimpleNamespace(text='{"writing": [1], "food": [1, 2], "room": []}', usage=None)

    monkeypatch.setattr(dining, "_shrunk", shrunk)
    monkeypatch.setattr(dining, "_photo_like", lambda s: True)
    monkeypatch.setattr(dining, "_sheet", lambda s: b"x")
    got = await dining.pictures({"place": place, "meal": []}, Llm(), [])
    assert got == {"": "data:https://kaze.example/b.jpg"}
    # The first one is captioned with the dish, and is a photo of the menu all the same.
    place.menu.html = '<img src="/a.jpg" alt="Black Cod">'
    got = await dining.pictures({"place": place, "meal": [{"dish": place.dishes[0], "why": ""}]}, Llm(), [])
    assert got == {"": "data:https://kaze.example/b.jpg"}


def test_holidays_are_flagged():
    assert dining.holiday(datetime(2026, 12, 25)) and not dining.holiday(EVE)


# ------------------------------------------------------------------------------ the tool


def _brain(said: str = "", profile=None, monkeypatch=None):
    from pyxi import booking

    if monkeypatch is not None:
        monkeypatch.setattr(booking, "load", lambda _d: profile or {})

    async def city():
        return "Vancouver"

    return types.SimpleNamespace(_user_text=said, _home_city=city, settings=types.SimpleNamespace(data_dir=None), _bg=set())


async def test_only_an_area_is_ever_looked_up(monkeypatch):
    assert await dining._where(_brain(profile={"postal_code": "V6B 1A1", "city": "Vancouver"}, monkeypatch=monkeypatch), "") == ("V6B, Vancouver", True)
    assert await dining._where(_brain(profile={"postal_code": "SW1A 1AA"}, monkeypatch=monkeypatch), "") == ("SW1A", True)
    assert await dining._where(_brain(monkeypatch=monkeypatch), "") == ("Vancouver", False)
    assert await dining._where(_brain(monkeypatch=monkeypatch), "Kitsilano") == ("Kitsilano", True)


async def test_their_own_town_filled_in_means_near_them(monkeypatch):
    at_home = {"postal_code": "V6B 1A1", "city": "Vancouver"}
    assert await dining._where(_brain("ramen near me", at_home, monkeypatch), "Vancouver, BC") == ("V6B, Vancouver", True)
    assert await dining._where(_brain("ramen in Vancouver", at_home, monkeypatch), "Vancouver") == ("Vancouver", True)
    assert await dining._where(_brain("ramen in Calgary", at_home, monkeypatch), "Calgary") == ("Calgary", True)


@pytest.mark.parametrize(
    ("what", "said", "ours"),
    [
        ("japanese", "I want dinner today in a Japanese restaurant, something good near me", True),
        ("restaurant", "somewhere nice for the two of us", True),
        ("miso ramen", "How do I make a good miso ramen at home?", False),
        ("breakfast", "Which of these is the best one for breakfast?", False),
        ("dentist", "Find me a good dentist near me", False),
    ],
)
def test_only_eating_out_is_looked_for(what, said, ours):
    assert (dining.not_this(what, said) == "") is ours


def test_a_budget_for_two_is_shared():
    now = datetime(2026, 11, 17, 12, 0)
    assert dining.wish_of(_brain("dinner under $60 for the two of us"), {"what": "thai", "budget": 30, "people": 2}, now)["budget"] == 30
    assert dining.wish_of(_brain("best sushi within $30"), {"what": "sushi", "budget": 50}, now)["budget"] == 30


async def test_a_new_wish_replaces_the_one_still_running(monkeypatch):
    started: list[str] = []

    async def slow(brain, wish):
        started.append(wish["what"])
        await asyncio.sleep(30)

    monkeypatch.setattr(dining, "_dine", slow)
    b = _brain("dinner")
    assert await dining.handle(b, "find_food", {"what": "japanese"}) is None
    await asyncio.sleep(0)
    first = b._dining_task
    assert "already looking" in str(await dining.handle(b, "find_food", {"what": "japanese"}))
    assert await dining.handle(b, "find_food", {"what": "thai"}) is None
    await asyncio.sleep(0.01)
    assert first.cancelled() and started == ["japanese", "thai"]
    b._dining_task.cancel()
