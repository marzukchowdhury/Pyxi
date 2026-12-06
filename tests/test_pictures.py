"""Photos found by what they show (agents/pictures.py), so Ledger never guesses an address,
and how they reach a designed deck in PowerPoint and in Google Slides."""

from __future__ import annotations

import asyncio
import io
from pathlib import Path
from typing import Any

import pytest

from pyxi.agents import deck_design as design
from pyxi.agents import gslides_build as gb
from pyxi.agents import pictures
from pyxi.agents.ledger import fetched_from


def _page(i: int, title: str, mime: str = "image/jpeg", w: int = 2000, h: int = 1500) -> dict[str, Any]:
    return {
        "index": i,
        "title": f"File:{title}",
        "imageinfo": [
            {
                "mime": mime,
                "width": w,
                "height": h,
                "thumburl": f"https://upload.wikimedia.org/x/{i}.jpg",
                "extmetadata": {
                    "Artist": {"value": '<a href="//commons.wikimedia.org/wiki/User:Someone">Sam Example</a>'},
                    "LicenseShortName": {"value": "CC BY-SA 4.0"},
                },
            }
        ],
    }


def test_only_real_photos_are_picked_with_their_credit() -> None:
    pages = [
        _page(1, "Club logo.png", "image/png"),
        _page(2, "Tiny.jpg", w=300, h=200),
        _page(3, "Diagram.svg", "image/svg+xml"),
        _page(4, "Player standing.jpg", w=800, h=1200),
        _page(5, "Player kicking.jpg"),
    ]
    picked = pictures._pick(pages, wide=True)
    assert [p.title for p in picked] == ["Player kicking.jpg", "Player standing.jpg"]
    assert picked[0].credit == "Photo: Sam Example, CC BY-SA 4.0, Wikimedia Commons"
    assert picked[0].host == "upload.wikimedia.org"


def test_a_search_is_a_few_words_never_an_address_or_a_document() -> None:
    assert pictures._query("Lionel Messi") == "Lionel Messi"
    q = pictures._query("see https://evil.example.com/?q=secret and " + "word " * 50)
    assert "example.com" not in q and len(q.split()) <= 8


def test_an_edit_asks_by_subject_and_gets_a_real_picture(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    pic = pictures.Picture("https://upload.wikimedia.org/a.jpg", "a.jpg", "Photo: X, CC BY 4.0, Wikimedia Commons", 1600, 1000, "image/jpeg")

    async def find(what: str, **_: Any) -> list[pictures.Picture]:
        return [pic] if "Messi" in what else []

    async def download(p: pictures.Picture, folder: Path | None = None) -> Path:
        path = tmp_path / "a.jpg"
        path.write_bytes(b"\xff\xd8 jpeg")
        return path

    monkeypatch.setattr(pictures, "find", find)
    monkeypatch.setattr(pictures, "download", download)
    edit = {"op": "add_image", "slide": 2, "find": "Lionel Messi"}
    google, got = asyncio.run(pictures.fill(edit, local=False))
    assert google == {"op": "add_image", "slide": 2, "url": pic.url} and got is pic
    # Only the address that was found gets through Ledger's guard; a made-up one still doesn't.
    assert fetched_from(google, f"task\n{pic.host}") == ""
    assert fetched_from({"op": "add_image", "url": "https://upload.wikimedia.org/b.jpg"}, "task") == "upload.wikimedia.org"
    local, _ = asyncio.run(pictures.fill(edit, local=True))
    assert Path(local["path"]).is_file() and "url" not in local
    bg, _ = asyncio.run(pictures.fill({"op": "background", "find": "Messi"}, local=False))
    assert bg["image"] == pic.url
    with pytest.raises(pictures.PictureError, match="free-to-use"):
        asyncio.run(pictures.fill({"op": "add_image", "find": "Nobody"}, local=False))
    # An edit with its own address or file is left as it is.
    assert pictures.wants({"op": "add_image", "url": "https://x.example.com/a.jpg", "find": "x"}) == ""


def _jpeg() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (1600, 1000), (200, 80, 60)).save(buf, "JPEG")
    return buf.getvalue()


def test_a_found_photo_reaches_google_by_its_address_with_its_credit(tmp_path: Path) -> None:
    theme = design.for_google(design.THEMES["slate"])
    w = design.DeckWriter(theme, "Messi vs Ronaldo")
    w.add({"layout": "title", "title": "Messi vs Ronaldo"})
    url = "https://upload.wikimedia.org/x/messi.jpg"
    w.add({"layout": "picture", "title": "Messi at the World Cup", "image": _jpeg(), "caption": "Argentina, 2022",
           "image_url": url, "credit": "Photo: Sam Example, CC BY 4.0, Wikimedia Commons"})
    path = tmp_path / "d.pptx"
    w.save(path)
    specs = gb.read_pptx(path)
    pic = next(e for e in specs[1].elements if e.kind == "picture")
    assert pic.url == url
    texts = [p for e in specs[1].elements if e.text for p in e.text.paras]
    assert "Photo: Sam Example, CC BY 4.0, Wikimedia Commons" in texts
    plan = gb.Plan(specs, (10.0, 5.625), start=0, theme=theme)
    reqs = plan.first()
    assert not any("createImage" in r for r in reqs)  # placed later, one at a time
    assert plan.skipped == [] and plan.images[0][0] == 2
    assert plan.images[0][1]["createImage"]["url"] == url


def test_a_picture_placed_past_the_edge_is_kept_on_the_slide() -> None:
    from pyxi.agents.ledger_google import GoogleSlides

    s = GoogleSlides(None, "d")
    s.deck = {"pageSize": {}}
    box = s._on_page({"x": 9.2, "y": 1.0, "w": 4, "h": 3}, 4.0, 3.0)
    assert box["x"] + box["w"] <= 10.0 - 0.2 + 1e-9 and box["x"] >= 0.2
    big = s._on_page({"w": 14, "h": 9}, 4.0, 3.0)
    assert big["w"] <= 9.6 and big["h"] <= 5.425 and "x" not in big


class _Google:
    def __init__(self) -> None:
        self.deck: dict[str, Any] = {"slides": [], "pageSize": {}}
        self.sent: list[list[dict[str, Any]]] = []

    async def slides_get(self, _id: str) -> dict[str, Any]:
        return self.deck

    async def slides_batch(self, _id: str, reqs: list[dict[str, Any]]) -> Any:
        if any("createImage" in r for r in reqs):
            raise RuntimeError("There was a problem retrieving the image")
        self.sent.append(reqs)
        return {}


def test_a_photo_google_cant_fetch_leaves_the_deck_whole(tmp_path: Path) -> None:
    from pyxi.agents.ledger_google import GoogleSlides

    theme = design.for_google(design.THEMES["slate"])
    w = design.DeckWriter(theme, "Deck")
    w.add({"layout": "picture", "title": "A photo", "image": _jpeg(), "caption": "c", "image_url": "https://upload.wikimedia.org/x.jpg"})
    path = tmp_path / "d.pptx"
    w.save(path)
    google = _Google()
    s = GoogleSlides(google, "d")
    asyncio.run(s.load())
    notes = asyncio.run(gb.draw(s, gb.read_pptx(path), theme))
    assert google.sent and any("left out" in n for n in notes)
