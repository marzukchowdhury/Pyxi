"""Whatever Pyxi puts in a sheet is laid out at once (agents/ledger_tidy.py), and a table for a
Google Sheet on screen goes in through Google, never a paste that can miss the grid."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from pyxi.agents import ledger_tidy as tidy

STATS = [
    ["Player", "Club apps", "Club goals", "Career assists", "Notes"],
    ["Lionel Messi", "1011", "822", "409", "Assists per MessiStats; o1000goals.com gives 350 for the same span"],
    ["Cristiano Ronaldo", "1113", "842", "306", "Assists per o1000goals.com"],
    [],
    ["Comparison"],
    ["Metric", "Messi", "Ronaldo", "Difference"],
    ["Club goals", "822", "842", "-20"],
    ["Share", "48.9%", "51.1%", "-2.2%"],
    [],
    ["Sources: Wikipedia (Lionel Messi, Cristiano Ronaldo), MessiStats, o1000goals.com, and a long tail of sites"],
]


def _formats(reqs: list[dict[str, Any]]) -> list[tuple[dict[str, int], dict[str, Any]]]:
    return [(r["repeatCell"]["range"], r["repeatCell"]["cell"]["userEnteredFormat"]) for r in reqs if "repeatCell" in r]


def _at(reqs: list[dict[str, Any]], row: int, col: int) -> dict[str, Any]:
    """Everything the requests set on one cell, later ones over earlier ones."""
    out: dict[str, Any] = {}
    for rng, fmt in _formats(reqs):
        if rng["startRowIndex"] <= row < rng["endRowIndex"] and rng["startColumnIndex"] <= col < rng["endColumnIndex"]:
            out.update(fmt)
    return out


def _widths(reqs: list[dict[str, Any]]) -> dict[int, int]:
    return {
        r["updateDimensionProperties"]["range"]["startIndex"]: r["updateDimensionProperties"]["properties"]["pixelSize"]
        for r in reqs
        if "updateDimensionProperties" in r
    }


def test_tables_titles_and_sources_are_found() -> None:
    found = tidy.blocks(STATS)
    assert [(b.top, b.bottom) for b in found] == [(0, 3), (4, 8), (9, 10)]


def test_a_table_gets_a_header_numbers_and_short_rows() -> None:
    reqs = tidy.plan(STATS, 7)
    head = _at(reqs, 0, 1)
    assert head["textFormat"]["bold"] and head["backgroundColor"] == tidy.HEADER_FILL and head["wrapStrategy"] == "WRAP"
    figure = _at(reqs, 1, 1)
    assert figure["horizontalAlignment"] == "RIGHT" and figure["numberFormat"]["pattern"] == "#,##0"
    assert figure["verticalAlignment"] == "MIDDLE"
    # Percentages keep the look they were given: right-aligned, no number format put on them.
    share = _at(reqs, 7, 1)
    assert share["horizontalAlignment"] == "RIGHT" and "numberFormat" not in share
    # The long notes wrap at a set width; the rest are as wide as their cells.
    assert _at(reqs, 1, 4)["wrapStrategy"] == "WRAP"
    widths = _widths(reqs)
    assert widths[4] == tidy.LONG_PX and widths[0] < 200 and widths[1] < 120
    # "Comparison" is a title; the sources line is small and grey, and never sizes column A.
    assert _at(reqs, 4, 0)["textFormat"]["bold"]
    assert _at(reqs, 9, 0)["textFormat"]["italic"] and _at(reqs, 9, 0)["wrapStrategy"] == "OVERFLOW_CELL"
    # The top row is frozen, and row heights are fitted after the widths are set.
    assert any("updateSheetProperties" in r for r in reqs)
    kinds = ["rows" if r.get("autoResizeDimensions", {}).get("dimensions", {}).get("dimension") == "ROWS" else "width" if "updateDimensionProperties" in r else "" for r in reqs]
    assert kinds.index("rows") > max(i for i, k in enumerate(kinds) if k == "width")


def test_what_the_model_styled_itself_is_left_alone() -> None:
    # It made its own header (A1:E1) and set its own widths: no fill over it, no widths.
    reqs = tidy.plan(STATS, 7, styled={"resize"}, formatted=[tidy.box("A1:E1")])
    head = _at(reqs, 0, 1)
    assert "backgroundColor" not in head and head["wrapStrategy"] == "WRAP"  # still wrapped
    assert _at(reqs, 1, 1)["numberFormat"]["pattern"] == "#,##0"  # its figures still formatted
    assert _widths(reqs) == {}
    # Already frozen: left as it is.
    assert not any("updateSheetProperties" in r for r in tidy.plan(STATS, 7, frozen=1))


def test_a_range_reads_as_rows_and_columns() -> None:
    assert tidy.box("A1:E1") == (0, 1, 0, 5)
    assert tidy.box("'Sheet 1'!B3") == (2, 3, 1, 2)
    assert tidy.box("not a range") is None


def test_an_excel_file_gets_the_same_layout(tmp_path: Path) -> None:
    from openpyxl import Workbook, load_workbook

    wb = Workbook()
    ws = wb.active
    for row in STATS:
        ws.append([int(c) if c.lstrip("-").isdigit() else c for c in row] if row else [None])
    ws["D7"] = "=B7-C7"
    assert tidy.lay_out(ws) > 0
    wb.save(tmp_path / "t.xlsx")
    ws = load_workbook(tmp_path / "t.xlsx").active
    assert ws["A1"].font.bold and ws["A1"].fill.fgColor.rgb.endswith("E8EDF7")
    assert ws["B2"].number_format == "#,##0" and ws["B2"].alignment.horizontal == "right"
    assert ws.freeze_panes == "A2"
    assert ws.column_dimensions["E"].width == pytest.approx(tidy.LONG_PX / 7, abs=0.2)


def test_prices_keep_the_decimals_they_were_given():
    from pyxi.agents.ledger_tidy import number_pattern

    # Live, 6 December: $0.065 showed as 0.07 and $1.475 as 1.48.
    assert number_pattern(["1.475", "0.39", "0.065"]) == "#,##0.0##"
    assert number_pattern(["93.7", "92.5"]) == "#,##0.0"
    assert number_pattern(["12", "300"]) == "#,##0"
    assert number_pattern(["0.123456"]) == "#,##0.0###"


def test_a_reply_with_line_breaks_typed_inside_a_text_is_still_read():
    """Live, 6 December: an essay's paragraphs, with real line breaks inside the JSON string,
    made the whole plan "unreadable, twice"."""
    from pyxi.agents.ledger import parse_edits

    reply = '{"edits": [{"op": "insert_text", "text": "First paragraph.\n\nSecond one."}], "summary": "Added it"}'
    got = parse_edits(reply)
    assert got["edits"][0]["text"] == "First paragraph.\n\nSecond one."


def test_a_table_that_was_there_keeps_its_look() -> None:
    """Live, 25 December: a phone bill added to a drawn budget (eight cells), and the heading over
    another part of it came out white on pale, its big figures small and without their $."""
    from openpyxl import Workbook

    from pyxi.agents import ledger_tidy

    wb = Workbook()
    ws = wb.active
    for row in (["Going out", "Amount"], ["Rent", 1400], ["Groceries", 450], ["Savings", 300]):
        ws.append(row)
    before = ledger_tidy.texts(ws.iter_rows(values_only=True))
    ws.insert_rows(5)
    ws["A5"], ws["B5"] = "Phone bill", 65  # one line more: still theirs
    for r, row in enumerate((["City", "People"], ["Vancouver", 662248], ["Victoria", 249125]), 8):
        ws.cell(r, 4, row[0]), ws.cell(r, 5, row[1])  # a table of the job's own, further down
    values = [["" if v is None else str(v) for v in r] for r in ws.iter_rows(values_only=True)]
    reqs = ledger_tidy.plan(values, 0, before=before)
    rows = {r["repeatCell"]["range"]["startRowIndex"] for r in reqs if "repeatCell" in r}
    assert rows and min(rows) >= 7
    columns = {r["updateDimensionProperties"]["range"]["startIndex"] for r in reqs if "updateDimensionProperties" in r}
    assert columns == {3, 4}
    assert min(r["repeatCell"]["range"]["startRowIndex"] for r in ledger_tidy.plan(values, 0) if "repeatCell" in r) == 0  # a new tab: all of it
