"""A pick's price, rating and link come from its own row of a shop's results. Live, 2 December:
"a gaming headset within $50" got a card for one headset with the price, rating and page of a
clip-on accessory listed on the same results page. Names here are made up."""

from __future__ import annotations

from pyxi.companion import answers, pages
from test_answer_card import make_brain

URL = "https://www.amazon.ca/s?k=vireo+h2&rh=p_36%3A-5000"
ROWS = [
    {"name": "Vireo Cat Ears V2, Clip-on Ears for Headsets", "asin": "B0AAAAAAA1", "price": "$48.92", "stars": "4.8", "rated": "412", "ad": ""},
    {"name": "Vireo H2 Wired Gaming Headset, 7.1 Surround", "asin": "B0BBBBBBB2", "price": "$44.99", "stars": "4.5", "rated": "18,204", "ad": ""},
    {"name": "Lumo Budget Headset", "asin": "B0CCCCCCC3", "price": "$35.55", "stars": "4.7", "rated": "506", "ad": ""},
]


def read_results(brain) -> None:
    brain._ctx = None
    pages.note_read(brain, "read_page", {"url": URL}, answers.results_text(URL, ROWS))


def wrong_row() -> dict:
    return {
        "title": "Vireo H2",
        "shop": "amazon.ca",
        "figure": "CA$48.92",
        "page": "https://www.amazon.ca/dp/B0AAAAAAA1",
        "facts": ["4.8 out of 5 stars from 412 ratings", "Budget step-down: Lumo, CA$35.55"],
    }


async def test_another_rows_figures_send_the_card_back_naming_that_row(settings):
    brain, rec = make_brain(settings)
    read_results(brain)
    no = await answers.handle(brain, "show_answer", wrong_row())
    assert no and "Cat Ears" in no and "Its own row" in no and "CA$44.99" in no
    assert rec.of("answer") == []


async def test_the_second_time_the_card_is_put_right_from_its_own_row(settings):
    brain, _rec = make_brain(settings)
    read_results(brain)
    brain._row_sent_back = True
    args = wrong_row()
    assert pages.same_row(brain, args) is None
    assert args["figure"] == "CA$44.99" and args["page"].endswith("/dp/B0BBBBBBB2")
    assert args["facts"][0].startswith("4.5 out of 5") and "412" not in " ".join(args["facts"])
    assert "Budget step-down: Lumo, CA$35.55" in args["facts"]


async def test_its_own_row_passes_and_a_short_title_still_finds_it(settings):
    brain, _rec = make_brain(settings)
    read_results(brain)
    good = {**wrong_row(), "figure": "CA$44.99", "page": "https://www.amazon.ca/dp/B0BBBBBBB2", "facts": ["4.5 out of 5 stars"]}
    assert pages.same_row(brain, good) is None and not getattr(brain, "_row_sent_back", False)
    # A pick that is not in the list at all, with a figure the list doesn't have: other checks decide.
    other = {"title": "Kestrel Pro", "figure": "CA$59.00", "shop": "amazon.ca"}
    assert pages.same_row(brain, other) is None
