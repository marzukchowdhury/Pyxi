"""Several deletions in one edit list are done from the bottom up, so every number in them is
still the outline's when its turn comes.

Live, 3 December: "tidy the whole doc, keep all the wording" was planned as deletions of
empty lines 1, 3, 5, 7..., each by its outline number. Every deletion moved the lines below
it up one, and the later deletions took two of the essay's paragraphs. The same happened to
rows, columns, slides, table rows and charts on every kind of file.
"""

from __future__ import annotations

import json
from typing import Any

from docx import Document
from openpyxl import Workbook as NewBook
from openpyxl import load_workbook

from pyxi.agents.ledger import bottom_up, run_ledger


def ops(edits: list[dict[str, Any]], key: str) -> list[Any]:
    return [e.get(key) for e in bottom_up(edits)]


def test_deleted_paragraphs_go_from_the_bottom_up():
    edits = [{"op": "delete_paragraph", "i": n} for n in (1, 3, 5, 7)]
    assert ops(edits, "i") == [7, 5, 3, 1]


def test_rows_columns_slides_tables_and_charts_too():
    assert ops([{"op": "delete_rows", "from": 2}, {"op": "delete_rows", "from": "5:7"}], "from") == ["5:7", 2]
    cols = [{"op": "delete_columns", "from": c} for c in ("B", "AA", "D")]
    assert ops(cols, "from") == ["AA", "D", "B"]
    assert ops([{"op": "delete_slide", "slide": n} for n in (2, 4)], "slide") == [4, 2]
    assert ops([{"op": "delete_table", "table": n} for n in (1, 3)], "table") == [3, 1]
    assert ops([{"op": "delete_chart", "chart": n} for n in ("1", "2")], "chart") == ["2", "1"]
    rows = [{"op": "delete_table_row", "table": 1, "row": n} for n in (2, 3)]
    assert ops(rows, "row") == [3, 2]
    many = [{"op": "delete_table_row", "rows": [1, 2]}, {"op": "delete_table_row", "rows": [4]}]
    assert ops(many, "rows") == [[4], [1, 2]]


def test_only_a_run_of_the_same_deletion_on_the_same_place_is_reordered():
    edits = [
        {"op": "delete_rows", "from": 2, "sheet": "A"},
        {"op": "delete_rows", "from": 9, "sheet": "B"},  # another sheet: its own run
        {"op": "delete_paragraph", "i": 1, "file": 0},
        {"op": "delete_paragraph", "i": 4, "file": 1},  # another file
        {"op": "delete_table_row", "table": 1, "row": 2},
        {"op": "delete_table_row", "table": 2, "row": 5},  # another table
    ]
    assert bottom_up(edits) == edits


def test_everything_else_keeps_its_place():
    edits = [
        {"op": "delete_paragraph", "i": 1},
        {"op": "set_style", "i": 4, "style": "Normal"},
        {"op": "delete_paragraph", "i": 6},
        {"op": "delete_paragraph", "i": 8},
        {"op": "add_paragraph", "after": 2, "text": "x"},
    ]
    assert [e.get("i") for e in bottom_up(edits)] == [1, 4, 8, 6, None]


def test_a_run_with_a_name_in_it_is_left_as_it_came():
    edits = [{"op": "delete_columns", "from": "B"}, {"op": "delete_columns", "from": "Amount"}]
    assert bottom_up(edits) == edits
    charts = [{"op": "delete_chart", "chart": "1"}, {"op": "delete_chart", "chart": "Sales by region"}]
    assert bottom_up(charts) == charts


def answers(edits: list[dict[str, Any]]):
    async def ask(system: str, prompt: str) -> tuple[str, float]:
        return json.dumps({"edits": edits, "summary": "Done."}), 0.0001

    return ask


async def test_a_word_files_empty_lines_go_and_every_word_stays(tmp_path):
    lines = ["Title", "", "First paragraph.", "", "Second paragraph.", "", "Third paragraph."]
    doc = Document()
    for t in lines:
        doc.add_paragraph(t)
    path = tmp_path / "essay.docx"
    doc.save(str(path))
    first = len(Document(str(path)).paragraphs) - len(lines)  # a new document's own empty line
    plan = [{"file": 0, "op": "delete_paragraph", "i": first + n} for n in (1, 3, 5)]
    r = await run_ledger("tidy it, keep the wording", files=[str(path)], ask=answers(plan))
    assert not r.problems
    left = [p.text for p in Document(r.outputs[0]).paragraphs][first:]
    assert left == [t for t in lines if t]


async def test_a_workbooks_rows_are_deleted_by_the_outlines_numbers(tmp_path):
    wb = NewBook()
    ws = wb.active
    ws.title = "Data"
    for r in [["Name"], ["keep 1"], ["drop 1"], ["keep 2"], ["drop 2"], ["keep 3"]]:
        ws.append(r)
    path = tmp_path / "rows.xlsx"
    wb.save(path)
    plan = [{"file": 0, "op": "delete_rows", "from": 3}, {"file": 0, "op": "delete_rows", "from": 5}]
    r = await run_ledger("drop the drop rows", files=[str(path)], ask=answers(plan))
    assert not r.problems
    got = load_workbook(r.outputs[0])["Data"]
    assert [c.value for c in got["A"] if c.value] == ["Name", "keep 1", "keep 2", "keep 3"]
