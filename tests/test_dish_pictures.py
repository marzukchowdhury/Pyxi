"""A pick's picture comes from its place's own menu page (places.add_dish_pictures): an image
named for the dish, never a stranger's photo from a search."""

from __future__ import annotations

import io

from pyxi.companion import places

MENU = "https://example.com/menu"
PAGE = """<html><body>
<img src="/img/logo.png" alt="Sunny Side Cafe">
<div><img src="https://cdn.example.com/a1.jpg" alt="Red Velvet Pancakes with cream cheese"><h3>Red Velvet Pancakes</h3></div>
<img data-src="https://cdn.example.com/eggs-benedict-classic.jpg" src="data:image/gif;base64,R0lGOD">
<img src="http://cdn.example.com/plain-http.jpg" alt="Shakshuka">
<img srcset="https://cdn.example.com/hash-1x.jpg 1x, https://cdn.example.com/hash-2x.jpg 2x" alt="Corned Beef Hash">
</body></html>"""


def test_images_are_matched_by_their_words_or_file_name() -> None:
    got = places.dish_images(PAGE, MENU, ["Red Velvet Pancakes", "Eggs Benedict", "Shakshuka", "Corned Beef Hash", "Sunny Side Cafe Toast"])
    assert got == {
        "Red Velvet Pancakes": "https://cdn.example.com/a1.jpg",
        "Eggs Benedict": "https://cdn.example.com/eggs-benedict-classic.jpg",
        "Corned Beef Hash": "https://cdn.example.com/hash-1x.jpg",
    }  # not the logo, and not a picture over plain http


def _jpeg(w: int = 400, h: int = 300) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 120, 90)).save(buf, format="JPEG")
    return buf.getvalue()


class Hub:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def emit(self, kind, **kw):
        self.sent.append({"kind": kind, **kw})


class Brain:
    def __init__(self) -> None:
        self.hub = Hub()


async def test_the_card_is_sent_again_with_the_dishes_pictures() -> None:
    fetched: list[str] = []

    async def get(url: str, limit: int):
        fetched.append(url)
        if url == MENU:
            return PAGE.encode(), "text/html"
        return _jpeg(), "image/jpeg"

    card = {
        "places": [
            {"id": "p1", "name": "Sunny Side Cafe", "picks": [{"name": "Red Velvet Pancakes"}, {"name": "French Toast"}]},
            {"id": "p2", "name": "Other", "picks": [{"name": "Waffles"}]},
        ]
    }
    brain = Brain()
    brain._places_card = card
    await places.add_dish_pictures(brain, card, {"p1": MENU}, get=get)
    pancakes, toast = card["places"][0]["picks"]
    assert pancakes["photo"].startswith("data:image/jpeg;base64,")
    assert "photo" not in toast and "photo" not in card["places"][1]["picks"][0]
    assert [s["kind"] for s in brain.hub.sent] == ["places"]
    assert fetched == [MENU, "https://cdn.example.com/a1.jpg"]


async def test_nothing_found_sends_nothing() -> None:
    async def get(url: str, limit: int):
        return b"<html></html>", "text/html"

    card = {"places": [{"id": "p1", "name": "X", "picks": [{"name": "Pho"}]}]}
    brain = Brain()
    brain._places_card = card
    await places.add_dish_pictures(brain, card, {"p1": MENU}, get=get)
    assert brain.hub.sent == [] and "photo" not in card["places"][0]["picks"][0]
