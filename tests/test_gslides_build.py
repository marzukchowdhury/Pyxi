"""A designed deck drawn into Google Slides (agents/gslides_build.py), and the guard that keeps
a list out of a title slide's subtitle."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from pyxi.agents import deck_design as design
from pyxi.agents import gslides_build as gb
from pyxi.agents.ledger_google import GoogleSlides, LedgerError


def _deck(tmp_path: Path) -> tuple[Path, design.Theme]:
    theme = design.for_google(design.THEMES["slate"])
    w = design.DeckWriter(theme, "How AI Helps Corporate Teams", google=True)
    w.add({"layout": "title", "title": "How AI Helps Corporate Teams", "subtitle": "Where it saves time", "notes": "Open."})
    w.add({"layout": "bullets", "title": "Work gets faster", "bullets": ["Drafts in minutes", "Fewer handoffs", "Answers on demand"], "notes": "Say it."})
    w.add({"layout": "bullets", "title": "Five places it helps", "bullets": ["Support", "Sales", "Finance", "Legal", "Hiring"]})
    w.add({"layout": "chart", "title": "Hours saved", "data": {"categories": ["Q1", "Q2", "Q3"], "series": [["Hours", [10, 25, 40]]]}})
    w.add({"layout": "closing", "takeaways": ["Start small", "Measure"], "next": "Pick one team."})
    path = tmp_path / "d.pptx"
    w.save(path)
    return path, theme


def test_google_theme_uses_fonts_google_has() -> None:
    for theme in design.THEMES.values():
        g = design.for_google(theme)
        assert g.body == "Arial" and g.head in {"Georgia", "Trebuchet MS", "Verdana"}
        assert (g.bg, g.accent) == (theme.bg, theme.accent)


def test_designed_deck_reads_back_whole(tmp_path: Path) -> None:
    path, theme = _deck(tmp_path)
    specs = gb.read_pptx(path)
    assert len(specs) == 5
    assert all(s.title is not None for s in specs)
    assert specs[0].title.text.paras == ["How AI Helps Corporate Teams"]
    assert specs[0].title.text.font == "Trebuchet MS" and specs[0].title.text.bold
    assert specs[0].background == theme.bg
    assert specs[0].notes == "Open."
    said = [p for e in specs[2].elements if e.text for p in e.text.paras]
    assert [p for p in said if p in ("Support", "Sales", "Finance", "Legal", "Hiring")] == ["Support", "Sales", "Finance", "Legal", "Hiring"]
    chart = next(e for e in specs[3].elements if e.kind == "chart")
    assert chart.chart["categories"] == ["Q1", "Q2", "Q3"]


def test_requests_are_scaled_to_googles_page_and_keep_real_titles(tmp_path: Path) -> None:
    path, theme = _deck(tmp_path)
    specs = gb.read_pptx(path)
    plan = gb.Plan(specs, (10.0, 5.625), start=0, theme=theme)
    reqs = plan.first()
    made = [r["createSlide"] for r in reqs if "createSlide" in r]
    assert len(made) == 5 and [m["insertionIndex"] for m in made] == [0, 1, 2, 3, 4]
    assert all(m["slideLayoutReference"]["predefinedLayout"] == "TITLE_ONLY" for m in made)
    # The title is the slide's own title placeholder, given its words.
    tid = made[1]["placeholderIdMappings"][0]["objectId"]
    assert any(r.get("insertText", {}).get("objectId") == tid and r["insertText"]["text"] == "Work gets faster" for r in reqs)
    # Everything lands on Google's 10 x 5.625 inch page.
    for r in reqs:
        props = (r.get("createShape") or {}).get("elementProperties")
        if props:
            x = props["transform"]["translateX"] / 72
            w = props["size"]["width"]["magnitude"] / 72
            assert x > -2 and x + w < 12
    sizes = [r["updateTextStyle"]["style"]["fontSize"]["magnitude"] for r in reqs if "updateTextStyle" in r]
    assert max(sizes) <= 60 * 0.75 + 0.1  # the cover's title, on a page three quarters the size
    # The chart is drawn as bars, one per figure.
    assert plan.skipped == []
    shown = " ".join(r["insertText"]["text"] for r in reqs if "insertText" in r)
    assert all(word in shown for word in ("Drafts in minutes", "Hiring", "Start small", "Pick one team."))


def test_second_pass_places_titles_and_notes() -> None:
    spec = gb.SlideSpec(
        "FFFFFF",
        [gb.Element("title", 0.75, 0.55, 11.8, 1.05, text=gb.Text(["Hi"], "Arial", 34, True, "000000"))],
        "Say hello.",
    )
    plan = gb.Plan([spec], (10.0, 5.625), start=0, theme=design.THEMES["paper"])
    plan.first()
    deck = {
        "slides": [
            {
                "objectId": plan.slide_ids[0],
                "pageElements": [
                    {"objectId": plan.title_ids[0], "size": {"width": {"magnitude": 8_000_000, "unit": "EMU"}, "height": {"magnitude": 1_000_000, "unit": "EMU"}}}
                ],
                "slideProperties": {"notesPage": {"notesProperties": {"speakerNotesObjectId": "n1"}}},
            }
        ]
    }
    reqs = plan.second(deck)
    move = reqs[0]["updatePageElementTransform"]
    assert move["applyMode"] == "ABSOLUTE" and move["transform"]["unit"] == "PT"
    assert reqs[1] == {"insertText": {"objectId": "n1", "insertionIndex": 0, "text": "Say hello."}}


def test_what_counts_as_a_whole_deck() -> None:
    assert gb.wants_deck("Can you create a presentation slide of uh, how AI is beneficial to corporate?")
    assert gb.wants_deck("four slides on how AI helps corporate teams")
    assert gb.wants_deck("make a deck about our Q3 results")
    assert not gb.wants_deck("make a presentation")  # no subject
    assert not gb.wants_deck("make a new Google Slides called Untitled")
    assert not gb.wants_deck("on slide 2 make the title blue")
    assert not gb.wants_deck("set the title of the presentation to Q3")


def test_an_empty_deck_is_one_with_no_words() -> None:
    blank = [{"pageElements": [{"shape": {"placeholder": {"type": "CENTERED_TITLE"}}}]}]
    worded = [{"pageElements": [{"shape": {"text": {"textElements": [{"textRun": {"content": "Hi\n"}}]}}}]}]
    pictured = [{"pageElements": [{"image": {}}]}]
    assert gb.empty(blank) and gb.empty([])
    assert not gb.empty(worded) and not gb.empty(pictured)


class _FakeGoogle:
    def __init__(self, deck: dict[str, Any]) -> None:
        self.deck = deck
        self.sent: list[list[dict[str, Any]]] = []

    async def slides_get(self, _id: str) -> dict[str, Any]:
        return self.deck

    async def slides_batch(self, _id: str, reqs: list[dict[str, Any]]) -> Any:
        self.sent.append(reqs)
        return {}


def _title_slide() -> dict[str, Any]:
    return {
        "objectId": "s1",
        "pageElements": [
            {"objectId": "t", "shape": {"placeholder": {"type": "CENTERED_TITLE"}}},
            {"objectId": "sub", "shape": {"placeholder": {"type": "SUBTITLE"}}},
        ],
    }


def test_bullets_never_go_in_a_subtitle() -> None:
    deck = {"slides": [_title_slide()], "pageSize": {}}
    s = GoogleSlides(_FakeGoogle(deck), "d")
    asyncio.run(s.load())
    with pytest.raises(LedgerError, match="add_slide"):
        asyncio.run(s.apply({"op": "set_text", "slide": 1, "which": "subtitle", "bullets": ["a", "b"]}))
    with pytest.raises(LedgerError, match="add_slide"):
        asyncio.run(s.apply({"op": "add_bullets", "slide": 1, "which": "subtitle", "items": ["a"]}))
    asyncio.run(s.apply({"op": "set_text", "slide": 1, "which": "subtitle", "text": "One line"}))


def test_drawn_into_an_empty_deck_replaces_its_blank_slide(tmp_path: Path) -> None:
    path, theme = _deck(tmp_path)
    specs = gb.read_pptx(path)
    deck = {"slides": [_title_slide()], "pageSize": {}}
    google = _FakeGoogle(deck)
    s = GoogleSlides(google, "d")
    asyncio.run(s.load())
    asyncio.run(gb.draw(s, specs, theme))
    assert len(google.sent) == 2
    assert {"deleteObject": {"objectId": "s1"}} in google.sent[1]
