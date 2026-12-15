"""An edit list that adds something, then names later places by the outline's numbers, lands
where the outline said (ledger_places.Places), in Word, Excel and PowerPoint files."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from pyxi.agents.ledger import Deck, LedgerError, WordDoc, Workbook
from pyxi.agents.ledger_places import Places


def _run(places: Places, target, edits: list[dict]) -> None:
    async def go() -> None:
        for e in edits:
            placed = places.place(0, target, e)
            before = await places.count(target)
            target.apply(placed)
            places.noted(0, target, e, before, await places.count(target))

    asyncio.run(go())


@pytest.fixture
def essay(tmp_path: Path) -> WordDoc:
    from docx import Document

    d = Document()
    for t in ["Title", "One", "Two", "Three", "Four", "Five"]:
        d.add_paragraph(t)
    path = tmp_path / "essay.docx"
    d.save(path)
    return WordDoc(path)


def _texts(doc: WordDoc) -> list[str]:
    return [p.text for p in doc.paras]


def test_a_heading_added_above_does_not_move_a_later_edit(essay: WordDoc) -> None:
    _run(Places(), essay, [
        {"op": "add_heading", "text": "Intro", "level": 1, "after": 0},
        {"op": "set_text", "i": 4, "text": "Four, rewritten"},
        {"op": "delete_paragraph", "i": 2},
    ])  # fmt: skip
    assert _texts(essay) == ["Title", "Intro", "One", "Three", "Four, rewritten", "Five"]


def test_a_heading_then_its_words_after_the_same_number(essay: WordDoc) -> None:
    _run(Places(), essay, [
        {"op": "add_heading", "text": "Part two", "level": 2, "after": 2},
        {"op": "add_paragraph", "text": "Its words", "after": 2},
        {"op": "add_paragraph", "text": "Before five", "after": 4},
    ])  # fmt: skip
    assert _texts(essay) == [
        "Title", "One", "Two", "Part two", "Its words", "Three", "Four", "Before five", "Five",
    ]  # fmt: skip


def test_two_lines_at_the_top_keep_their_order(essay: WordDoc) -> None:
    _run(Places(), essay, [
        {"op": "add_paragraph", "text": "A", "after": "start"},
        {"op": "add_paragraph", "text": "B", "after": "start"},
        {"op": "set_text", "i": 0, "text": "Title!"},
    ])  # fmt: skip
    assert _texts(essay)[:3] == ["A", "B", "Title!"]


def test_a_deleted_paragraph_named_again_is_refused(essay: WordDoc) -> None:
    places = Places()
    _run(places, essay, [{"op": "delete_paragraph", "i": 3}])
    with pytest.raises(LedgerError):
        places.place(0, essay, {"op": "set_text", "i": 3, "text": "x"})


def test_nothing_added_nothing_moves(essay: WordDoc) -> None:
    op = {"op": "set_text", "i": 4, "text": "x"}
    assert Places().place(0, essay, op) == op


@pytest.fixture
def book(tmp_path: Path) -> Workbook:
    from openpyxl import Workbook as Book

    wb = Book()
    ws = wb.active
    ws.title = "Sales"
    ws.append(["Name", "Amount"])
    for i in range(1, 9):
        ws.append([f"r{i}", i * 10])
    path = tmp_path / "sales.xlsx"
    wb.save(path)
    return Workbook(path)


def test_rows_inserted_above_do_not_move_a_later_cell(book: Workbook) -> None:
    _run(Places(), book, [
        {"op": "insert_rows", "at": 3, "count": 2},
        {"op": "set_cells", "cells": {"B6": 999}},
        {"op": "format", "range": "A5:B7", "bold": True},
        {"op": "delete_rows", "from": 9},
    ])  # fmt: skip
    ws = book.wb["Sales"]
    names = [ws.cell(r, 1).value for r in range(1, 12)]
    assert names == ["Name", "r1", None, None, "r2", "r3", "r4", "r5", "r6", "r7", None]
    assert ws["B8"].value == 999  # outline B6 is r5's amount
    assert ws["A7"].font.bold and ws["A9"].font.bold and not ws["A6"].font.bold


def test_a_cell_on_another_tab_is_left_alone() -> None:
    places = Places()

    class Fake:
        kind = "gsheet"
        default = "Sales"

    places.noted(0, Fake(), {"op": "insert_rows", "at": 2}, None, None)
    out = places.place(0, Fake(), {"op": "format", "range": "'Other'!A5:B5"})
    assert out["range"] == "'Other'!A5:B5"
    out = places.place(0, Fake(), {"op": "format", "sheet": "sales", "range": "A5:B5"})
    assert out["range"] == "A6:B6"
    out = places.place(0, Fake(), {"op": "set_cells", "cells": {"C9": "=SUM(B2:B5)"}})
    assert out["cells"] == {"C10": "=SUM(B2:B5)"}  # a formula they write is theirs


def test_a_sort_stops_the_rows_being_followed() -> None:
    class Fake:
        kind = "xlsx"
        default = "Sales"

    places = Places()
    places.noted(0, Fake(), {"op": "insert_rows", "at": 2}, None, None)
    places.noted(0, Fake(), {"op": "sort", "by": "Amount"}, None, None)
    assert places.place(0, Fake(), {"op": "format", "range": "A5"})["range"] == "A5"


@pytest.fixture
def deck(tmp_path: Path) -> Deck:
    from pptx import Presentation

    prs = Presentation()
    for t in ["One", "Two", "Three", "Four"]:
        s = prs.slides.add_slide(prs.slide_layouts[5])
        s.shapes.title.text = t
    path = tmp_path / "deck.pptx"
    prs.save(path)
    return Deck(path)


def _titles(deck: Deck) -> list[str]:
    return [s.shapes.title.text if s.shapes.title is not None else "" for s in deck.prs.slides]


def test_a_slide_added_early_does_not_move_a_later_title(deck: Deck) -> None:
    _run(Places(), deck, [
        {"op": "add_slide", "title": "Agenda", "after": 1},
        {"op": "set_title", "slide": 3, "text": "Three!"},
        {"op": "delete_slide", "slide": 4},
        {"op": "set_title", "slide": "new", "text": "Agenda, today"},
    ])  # fmt: skip
    assert _titles(deck) == ["One", "Agenda, today", "Two", "Three!"]


def test_new_with_nothing_added_is_refused(deck: Deck) -> None:
    with pytest.raises(LedgerError):
        Places().place(0, deck, {"op": "set_title", "slide": "new", "text": "x"})
