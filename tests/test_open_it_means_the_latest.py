""""Open it" means the latest answer. Live, 2 December: after a headset pick, a diagram of free
movie sites and "open the best one" opened the headset; after a card of free sports streams,
"open one for me" opened the movie site. Names here are made up."""

from __future__ import annotations

import time
from types import SimpleNamespace

from pyxi.companion import answers
from pyxi.companion.notes import CardLink
from test_answer_card import make_brain


def pick(title: str, url: str = "", facts: list[str] | None = None):
    card = answers.build_answer({"title": title, "facts": facts or []}, CardLink(name="Open it", url=url) if url else None)
    assert card is not None
    return card


async def test_a_diagram_after_a_pick_ends_the_pick(settings):
    brain, _rec = make_brain(settings)
    brain._pick = (pick("Vireo H2", "https://shop.example.com/dp/B0BBBBBBB2"), time.monotonic())
    assert "Vireo H2" in answers.on_screen(brain)
    await brain._act("draw_diagram", {"title": "Free movie sites", "items": [{"id": "a", "label": "Lumen TV"}], "steps": [{"narration": "Lumen TV is free."}]})
    assert answers.current(brain) is None and answers.on_screen(brain) == ""


def at(brain, title: str) -> None:
    brain._ctx = SimpleNamespace(window=SimpleNamespace(title=title), text=[], elements=[])


def test_on_another_page_this_means_what_is_on_screen_not_the_pick(settings):
    # The founder's example: headsets under $30, then a Facebook post selling a keyboard,
    # "is it worth 30 bucks?" is about the keyboard.
    brain, _rec = make_brain(settings)
    at(brain, "Headsets under $30 - Google Search - Mozilla Firefox")
    brain._pick = (pick("Lumo H1 headset", "https://www.amazon.ca/dp/B0CCCCCCC3"), time.monotonic())
    brain._pick_window = answers._window(brain)
    assert "The pick stays this one" in answers.on_screen(brain)
    at(brain, "(3) Marketplace - Mechanical keyboard - Facebook - Mozilla Firefox")
    told = answers.on_screen(brain)
    assert "moved on" in told and "what is on their screen now" in told and "The pick stays" not in told
    # "Show me" opened the pick's own page: still the pick there.
    at(brain, "Amazon.ca : Lumo H1 headset wired - Mozilla Firefox")
    assert "The pick stays this one" in answers.on_screen(brain)
    at(brain, "Amazon.ca: Shopping cart - Mozilla Firefox")
    assert "The pick stays this one" in answers.on_screen(brain)


async def test_the_card_leaves_when_they_ask_from_another_page(settings):
    # Live, 2 December: a card of free sports streams stayed in the corner for minutes, over
    # other pages, while they kept talking to Pyxi.
    brain, rec = make_brain(settings)
    at(brain, "Free sports streams - Google Search - Mozilla Firefox")
    card = pick("Free sports streams", facts=["Kickoff TV: select matches free"])
    await answers.show(brain, card)
    at(brain, "Free sports streams - Google Search - Mozilla Firefox")
    brain._answer = (card, time.monotonic() - 60)
    await answers.take_down_if_moved_on(brain)  # the same page: it stays
    assert not rec.of("answer_gone")
    at(brain, "Kickoff TV - Mozilla Firefox")
    brain._answer = (card, time.monotonic() - 2)
    await answers.take_down_if_moved_on(brain)  # just opened from it: it stays
    assert not rec.of("answer_gone")
    at(brain, "(3) Marketplace - Mechanical keyboard - Facebook - Mozilla Firefox")
    brain._answer = (card, time.monotonic() - 60)
    await answers.take_down_if_moved_on(brain)
    assert [e["id"] for e in rec.of("answer_gone")] == [card.id]
    assert "Earlier you picked Free sports streams" in answers.on_screen(brain)  # still known


async def test_a_new_diagram_takes_the_card_down(settings):
    brain, rec = make_brain(settings)
    card = pick("Vireo H2", "https://shop.example.com/dp/B0BBBBBBB2")
    await answers.show(brain, card)
    await brain._act("draw_diagram", {"title": "Free movie sites", "items": [{"id": "a", "label": "Lumen TV"}], "steps": [{"narration": "Lumen TV is free."}]})
    assert [e["id"] for e in rec.of("answer_gone")] == [card.id]


def test_a_card_with_no_link_says_open_one_means_its_own_options(settings):
    brain, _rec = make_brain(settings)
    brain._pick = (pick("Free sports streams", facts=["Kickoff TV: select matches free"]), time.monotonic())
    told = answers.on_screen(brain)
    assert "Kickoff TV" in told and "never one from an earlier answer" in told
