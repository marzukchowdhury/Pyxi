"""One certain book, in the edition they need, for the least it can be had (companion/bookshop.py)."""

from __future__ import annotations

import json

from pyxi.companion import bookshop, toolgroups
from pyxi.companion.bookshop import Copy

GOOD = "9780135188743"


def _page(*rows):
    items, blocks = [], ""
    for sku, price, new, text in rows:
        items.append({"item": {
            "@type": "Book", "name": "Campbell Biology", "isbn": GOOD, "author": {"name": "Lisa Urry"},
            "image": "https://pictures.example.com/a.jpg",
            "offers": {"price": price, "priceCurrency": "USD", "url": f"https://www.abebooks.com/x/{sku}/bd", "sku": sku,
                       "availability": "https://schema.org/InStock", "seller": {"name": "A Shop"},
                       "itemCondition": f"https://schema.org/{'New' if new else 'Used'}Condition"},
        }})  # fmt: skip
        blocks += f'<li data-test-id="listing-item-{sku}"><p>{text}</p></li>'
    return f'<script type="application/ld+json">{json.dumps({"itemListElement": items})}</script>{blocks}'


PAGE = _page(
    ("1", 20.0, False, "Language: English Condition: Used - Very good US$ 40.00 shipping"),
    ("2", 35.0, False, "Language: English Condition: Good US$ 5.00 shipping"),
    ("3", 45.0, True, "Language: English Condition: New Free shipping. International Edition"),
    ("4", 90.0, True, "Language: English Condition: New US$ 4.00 shipping"),
)


def test_numbers_of_books():
    assert bookshop.isbn13("0-13-518874-1") == GOOD and bookshop.isbn13("978-0135188743") == GOOD
    assert bookshop.isbn13("9780135188744") == "" and bookshop.isbn10(GOOD) == "0135188741"
    assert bookshop.isbns_in("ISBN-13: 978-0135188743, call 0135188742, ISBN-10 0135188741") == [GOOD]
    assert bookshop.edition_number("Twelfth") == bookshop.edition_number("12th") == 12
    assert [bookshop.ordinal(n) for n in (2, 11, 23)] == ["2nd", "11th", "23rd"]


def test_a_summary_or_a_study_guide_is_not_the_book():
    assert bookshop.same_book("Atomic Habits", "Atomic Habits: the life-changing million-copy bestseller")
    assert not bookshop.same_book("Atomic Habits", "Summary of Atomic Habits by James Clear")
    assert not bookshop.same_book("Campbell Biology", "Study Guide for Campbell Biology")
    assert bookshop.same_book("The Diary of a Bookseller", "Diary of a Bookseller")


def test_the_cheapest_counts_its_postage():
    copies = bookshop.abebooks_copies(PAGE)
    assert [(c.price, c.ship, c.new) for c in copies] == [(20.0, 40.0, False), (35.0, 5.0, False), (45.0, 0.0, True), (90.0, 4.0, True)]
    rungs = bookshop.ladder(copies, "any")
    assert [c.total for c in rungs] == [40.0, 45.0, 94.0]  # the $20 copy costs $60 to have
    assert [bookshop.label(c) for c in rungs] == ["Used, good", "New", "New"] and "international" in rungs[1].note
    assert all(c.new for c in bookshop.ladder(copies, "new"))


def test_at_the_same_price_the_better_copy_is_first():
    worn = Copy(price=9, currency="USD", store="A", url="u", new=False, state="fair", ship=0)
    fine = Copy(price=9, currency="USD", store="A", url="u", new=False, state="very good", ship=0)
    assert bookshop.ladder([worn, fine], "any")[0] is fine


async def _go(monkeypatch, found, page=PAGE, **wish):
    async def edition(brain, title, author, n, spent):
        return found, "Lisa Urry"

    async def read(url, gate):
        return page if "abebooks" in url else ""

    async def none(*a, **k):
        return None

    async def rate(a, b):
        return 2.0

    async def status(m):
        pass

    monkeypatch.setattr(bookshop, "which_edition", edition)
    monkeypatch.setattr(bookshop, "_page", read)
    monkeypatch.setattr(bookshop, "_borrow", none)
    monkeypatch.setattr(bookshop, "_rate", rate)
    monkeypatch.setattr(bookshop.shopper, "picture", none)
    monkeypatch.setattr(bookshop.answers, "country", lambda: "ca")
    base = {"title": "Campbell Biology", "author": "", "edition": "12th", "isbn": "", "condition": "any", "language": ""}
    return await bookshop.research(None, {**base, **wish}, status, [])


async def test_the_card_is_in_their_money_and_says_the_edition(monkeypatch):
    card = await _go(monkeypatch, [GOOD])
    book = card["book"]
    assert book["edition"] == "12th edition" and book["exact"] and book["author"] == "Lisa Urry"
    assert [r["price"] for r in book["rungs"]] == ["CA$80.00", "CA$90.00", "CA$188.00"]
    assert card["items"][0]["url"] == book["rungs"][0]["url"]  # what the panel keeps to open again
    said = bookshop.spoken(card)
    assert "12th edition" in said and "$80.00 with postage" in said and "used and in good condition" in said


async def test_an_edition_it_cannot_pin_down_is_said_not_guessed(monkeypatch):
    got = await _go(monkeypatch, [])
    assert isinstance(got, str) and "won't guess" in got
    got = await _go(monkeypatch, [GOOD], page="")
    assert isinstance(got, str) and "none of the shops" in got


def test_the_words_bring_the_tools():
    assert "books" in toolgroups.wanted("find me this textbook as cheap as you can")
    assert "study" in toolgroups.wanted("fix the format of my essay")
