"""Two things a live test on a Google Sheet showed (1 December): where Ledger puts what it adds.

Asked for a pivot table "beside the data, for example starting at column H", Ledger was given
the destination "H1". It took that for a tab's name: a tab called H1 was made and left in the
workbook. Then a bar chart was asked for at the cell where the pivot had just gone, and it was
drawn on top of the pivot.

So: a cell is a place on a sheet that is there, never a new tab's name. And whatever Ledger
adds goes on free cells, clear of the data, of a pivot's cells and of every chart at the size
it really is; when the place asked for is taken it goes in the nearest free one and says so.
For Google Sheets, for .xlsx files and for a workbook open in Excel. All names are made up.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from openpyxl import Workbook as NewBook

from office_fakes import Items, excel
from pyxi.agents.ledger import GoogleSheet, Workbook
from pyxi.agents.ledger_common import LedgerError, Taken, cell_like
from pyxi.agents.ledger_live import ExcelLive
from test_audit_ledger import Sheets, Tab, on_google
from test_ledger_live import opened, run

# Six columns, so "beside the data" starts at column H, as it did that day.
TAKINGS = [
    ["Day", "Area", "Item", "Count", "Price", "Takings"],
    ["2026-11-02", "West", "Kettle", 3, 40, 120],
    ["2026-11-03", "East", "Toaster", 2, 35, 70],
    ["2026-11-04", "West", "Blender", 1, 90, 90],
    ["2026-11-05", "North", "Kettle", 4, 40, 160],
    ["2026-11-06", "East", "Blender", 2, 90, 180],
    ["2026-11-07", "North", "Toaster", 5, 35, 175],
]
PIVOT = {"file": 0, "op": "pivot", "group_by": "Area", "value": "Takings"}
CHART = {"file": 0, "op": "chart", "labels": "Area", "values": "Takings"}


def boxes(g: Sheets, title: str = "Sheet1") -> dict[str, list[tuple[int, int, int, int]]]:
    """What is on a tab, as boxes of cells (first row, first column, last row, last column,
    1-based): the typed cells, the cells pivots fill, and each chart at Google's own size
    for one (600 by 371 pixels: 6 columns by 18 rows)."""
    t = g.tab(title)
    typed = [
        (r, c, r, c)
        for r, row in enumerate(t.rows, 1)
        for c, v in enumerate(row, 1)
        if v not in (None, "")
    ]
    pivots = [(r + 1, c + 1, r + 1, c + 1) for r, c in t.worked_out]
    charts = []
    for chart in t.charts:
        at = chart["position"]["overlayPosition"]["anchorCell"]
        r, c = at["rowIndex"] + 1, at["columnIndex"] + 1
        charts.append((r, c, r + 17, c + 5))
    return {"typed": typed, "pivots": pivots, "charts": charts}


def overlaps(g: Sheets, title: str = "Sheet1") -> list[str]:
    """Every chart that covers a cell with something in it, or another chart."""
    on = boxes(g, title)
    out = []
    for i, (r1, c1, r2, c2) in enumerate(on["charts"]):
        others = on["typed"] + on["pivots"] + on["charts"][:i]
        if any(a <= r2 and r1 <= b2 and b <= c2 and c1 <= d for a, b, b2, d in others):
            out.append(f"chart {i + 1} at row {r1}, column {c1}")
    return out


def tabs(g: Sheets) -> list[str]:
    return [t.title for t in g.tabs]


# ============================================================================ a cell is not a tab
def test_what_reads_as_a_cell():
    for cell in ("H1", "h1", "$H$1", "H1:J9", "Sheet1!H1", "'Sample Sales'!H1:J9", "AB120"):
        assert cell_like(cell), cell
    for name in ("Pivot", "By region", "Summary", "Sales 2026", "H", "12", "Q1 totals", "ABCD1"):
        assert not cell_like(name), name


async def test_a_cell_given_as_a_pivots_destination_is_a_place_on_the_sheet_not_a_new_tab():
    """Live: the pivot was asked for "beside the data ... starting at column H" and came with
    the target "H1". A tab called H1 was made, and a later job was told to leave "the pivot
    table on tab H1" alone."""
    for target in ("H1", "$H$1", "H1:J9", "Sheet1!H1"):
        g = Sheets(Tab("Sheet1", 0, TAKINGS))
        r, _ = await on_google(g, [{**PIVOT, "target": target}])
        assert not r.problems, target
        assert tabs(g) == ["Sheet1"] and not [x for x in g.sent if "addSheet" in x], target
        (made,) = g.pivots()
        assert made["updateCells"]["start"] == {"sheetId": 0, "rowIndex": 0, "columnIndex": 7}
        assert r.changes == [
            "Made a pivot table beside the data on Sheet1, from H1: sum of Takings by Area. "
            "H1 is a cell, not a tab's name, so no new tab was made"
        ], target

    # "at" says the same thing in so many words, and a tab they did ask for is still made.
    g = Sheets(Tab("Sheet1", 0, TAKINGS))
    r, _ = await on_google(g, [{**PIVOT, "at": "J3"}])
    assert g.pivots()[0]["updateCells"]["start"] == {"sheetId": 0, "rowIndex": 2, "columnIndex": 9}
    assert r.changes == ["Made a pivot table beside the data on Sheet1, from J3: sum of Takings by Area"]
    r, _ = await on_google(g, [{**PIVOT, "value": "Count", "target": "By area"}])
    assert tabs(g) == ["Sheet1", "By area"]
    assert r.changes == ["Made a pivot table on tab By area: sum of Count by Area"]
    # A cell on a tab that isn't there is refused: no tab is made to hold it.
    r, _ = await on_google(g, [{**PIVOT, "value": "Price", "target": "Nowhere!H1"}])
    assert r.problems and tabs(g) == ["Sheet1", "By area"]


async def test_a_new_tab_is_never_named_after_a_cell_unless_that_name_was_asked_for():
    g = Sheets(Tab("Sheet1", 0, TAKINGS))
    s = GoogleSheet(g, "abc")
    await s.load()
    for edit in (
        {"op": "add_sheet", "name": "H1"},
        {"op": "add_sheet", "name": "H1:J9", "rows": [["Area", "Takings"], ["West", 210]]},
        {"op": "raw", "requests": [{"addSheet": {"properties": {"title": "H1"}}}]},
    ):
        with pytest.raises(LedgerError, match="reads as a cell, not a tab's name"):
            await s.apply(edit)
    assert tabs(g) == ["Sheet1"] and not g.sent
    # The first quarter's tab really is called Q1: the edit says the name is meant.
    assert await s.apply({"op": "add_sheet", "name": "Q1", "cell_like_name": True}) == "Added tab Q1"
    assert tabs(g) == ["Sheet1", "Q1"]
    # And with a tab called Q1 there, a pivot sent to "Q1" goes on that tab, as before.
    r, _ = await on_google(g, [{**PIVOT, "target": "Q1"}])
    assert r.changes == ["Made a pivot table on tab Q1: sum of Takings by Area"]


def sales_file(tmp_path) -> Workbook:
    wb = NewBook()
    ws = wb.active
    ws.title = "Data"
    for row in TAKINGS:
        ws.append(row)
    path = tmp_path / "takings.xlsx"
    wb.save(path)
    return Workbook(path)


def test_in_an_excel_file_a_cell_is_never_a_sheets_name(tmp_path):
    book = sales_file(tmp_path)
    said = book.apply({"op": "pivot", "group_by": "Area", "value": "Takings", "target": "H1"})
    assert book.wb.sheetnames == ["Data", "Pivot"]
    assert said.startswith("Made a pivot on sheet Pivot: sum of Takings by Area, 3 groups")
    assert said.endswith(
        "H1 is a cell, not a sheet's name: in an Excel file a pivot goes on a sheet of its own, "
        "so it is on Pivot, not beside the data"
    )
    with pytest.raises(LedgerError, match="reads as a cell, not a sheet's name"):
        book.apply({"op": "add_sheet", "name": "H1", "rows": [["Area"], ["West"]]})
    assert book.wb.sheetnames == ["Data", "Pivot"]
    book.apply({"op": "add_sheet", "name": "Q1", "cell_like_name": True})
    book.apply({"op": "pivot", "group_by": "Area", "value": "Count", "target": "By area"})
    assert book.wb.sheetnames == ["Data", "Pivot", "Q1", "By area"]


async def test_in_excel_itself_a_cell_is_a_place_on_the_sheet_not_a_new_sheet():
    app, _ = excel(TAKINGS, "Data")
    t = await opened(ExcelLive, app)
    said = await run(t, op="pivot", group_by="Area", value="Takings", target="J2")
    assert said == (
        "Made a pivot table beside the data on Data, at J2 (J2 is a cell, not a sheet's name, "
        "so no new sheet was made): sum of Takings by Area, 3 groups"
    )
    assert len(app.book.sheets) == 1 and not [x for x in app.log if "Worksheets.Add" in x]
    assert any("CreatePivotTable(Data.Range(J2), 'PyxiPivot1')" in x for x in app.log)
    with pytest.raises(LedgerError, match="reads as a cell, not a sheet's name"):
        await run(t, op="add_sheet", name="H1")
    assert len(app.book.sheets) == 1
    assert await run(t, op="add_sheet", name="Q1", cell_like_name=True) == "Added sheet Q1"


# ============================================================================ free space
def test_a_place_that_is_taken_gives_way_to_the_nearest_free_one():
    taken = Taken()
    taken.add_rows([["Day", "Area", "", "x"], ["Mon", "West"]])  # A1:B1, D1 and A2:B2
    assert taken.boxes == [(1, 1, 1, 2), (1, 4, 1, 4), (2, 1, 2, 2)]
    assert taken.place(1, 6, 5, 2) == (1, 6)  # free: where it was asked for
    assert taken.place(1, 3, 1, 1) == (1, 3)  # one free cell between two filled ones
    assert taken.place(1, 3, 1, 2) == (4, 3)  # two don't fit: under everything, a row between
    taken.add(1, 6, 400, 7)  # something long, like a pivot of many groups
    assert taken.place(2, 2, 3, 2) == (2, 9)  # right of everything is nearer than under 400 rows
    taken.add(1, 9, 2, 200)  # and something very wide
    assert taken.place(1, 9, 2, 2) == (402, 9)  # now below is


async def test_a_chart_asked_for_where_the_pivot_is_goes_beside_it_and_says_where():
    """Live: the pivot went in at H1. A minute later a bar chart was asked for at the same
    place, and was drawn over the pivot."""
    g = Sheets(Tab("Sheet1", 0, TAKINGS))
    r, _ = await on_google(g, [PIVOT])
    assert r.changes == ["Made a pivot table beside the data on Sheet1, from H1: sum of Takings by Area"]
    r, _ = await on_google(g, [{**CHART, "at": "H1"}])
    assert not r.problems and len(g.tab("Sheet1").charts) == 1
    assert overlaps(g) == []
    assert r.changes == [
        "Added a bar chart of Takings by Area on Sheet1, at H9 "
        "(H1 was asked for, but something is there already)"
    ]
    # A second chart, at the same cell and then nowhere in particular: clear of the first.
    r, _ = await on_google(g, [{**CHART, "type": "pie", "at": "H1"}])
    r2, _ = await on_google(g, [{**CHART, "type": "line"}])
    assert not r.problems and not r2.problems and len(g.tab("Sheet1").charts) == 3
    assert overlaps(g) == []
    assert "was asked for" in r.changes[0] and "was asked for" not in r2.changes[0]
    # A place that is free is used as it was asked for, and nothing is said about it.
    r, _ = await on_google(g, [{**CHART, "type": "area", "at": "AA3"}])
    last = g.tab("Sheet1").charts[-1]["position"]["overlayPosition"]["anchorCell"]
    assert (last["rowIndex"], last["columnIndex"]) == (2, 26) and overlaps(g) == []
    assert r.changes == ["Added a area chart of Takings by Area on Sheet1"]
    assert g.tab("Sheet1").size[1] >= 32  # and the tab was made wide enough to hold it


async def test_a_pivot_stays_clear_of_the_data_of_other_pivots_and_of_charts():
    g = Sheets(Tab("Sheet1", 0, TAKINGS))
    await on_google(g, [PIVOT, CHART])  # a pivot at H1 and its chart beside it, at K1
    assert overlaps(g) == []
    chart = boxes(g)["charts"][0]
    assert chart[:2] == (1, 11)
    for asked in ("B2", "H1", "K4"):  # on the data, on the first pivot, under the chart
        r, _ = await on_google(g, [{**PIVOT, "value": "Count", "agg": "average", "at": asked}])
        assert not r.problems and f"({asked} was asked for, but something is there already)" in r.changes[0]
        start = g.pivots()[-1]["updateCells"]["start"]
        r1, c1 = start["rowIndex"] + 1, start["columnIndex"] + 1
        mine = (r1, c1, r1 + 4, c1 + 1)  # heading, three areas, the total: two columns
        on = boxes(g)
        others = on["typed"] + on["charts"] + [(1, 8, 5, 9)]
        assert not any(a <= mine[2] and mine[0] <= b2 and b <= mine[3] and mine[1] <= d for a, b, b2, d in others)
        g.tab("Sheet1").worked_out = {k: v for k, v in g.tab("Sheet1").worked_out.items() if k[1] in (7, 8) and k[0] < 5}


async def test_cells_are_not_typed_over_a_pivot_or_under_a_chart_and_a_moved_chart_lands_free():
    g = Sheets(Tab("Sheet1", 0, TAKINGS))
    await on_google(g, [PIVOT, CHART])  # the pivot at H1:I5, the chart from K1
    s = GoogleSheet(g, "abc")
    await s.load()
    with pytest.raises(LedgerError, match="I1 on Sheet1 shows a value nobody typed"):
        await s.apply({"op": "set_cells", "cells": {"I1": "Total takings"}})
    with pytest.raises(LedgerError, match=r"L3 on Sheet1 is under the chart 'Takings by Area'.*column R, or at row 20"):
        await s.apply({"op": "set_cells", "cells": {"L3": "Area", "M3": "Takings"}})
    with pytest.raises(LedgerError, match="under the chart"):
        await s.apply({"op": "copy", "from": "A1:B3", "to": "K2"})
    assert not g.wrote and not [x for x in g.sent if "copyPaste" in x]
    # A cell they typed is theirs to change, and free cells take a table as before.
    await s.apply({"op": "set_cells", "cells": {"A1": "Date", "R1": "Area", "S1": "Takings"}})
    assert [d["range"] for d in g.wrote] == ["'Sheet1'!A1", "'Sheet1'!R1", "'Sheet1'!S1"]
    # "Move the chart to H1": the pivot is there, so it goes under it instead, and says so.
    said = await s.apply({"op": "move_chart", "to": "H1"})
    assert said == "Moved the chart 'Takings by Area' to H9 on Sheet1 (H1 was asked for, but something is there already)"
    moved = g.sent[-1]["updateEmbeddedObjectPosition"]["newPosition"]["overlayPosition"]["anchorCell"]
    assert (moved["rowIndex"], moved["columnIndex"]) == (8, 7)
    # A chart written out as a raw request is placed by the same rule.
    g.tab("Sheet1").charts.clear()
    await s.load()
    said = await s.apply(
        {
            "op": "raw",
            "did": "Added a chart",
            "requests": [
                {"addChart": {"chart": {"spec": {"title": "By hand"}, "position": {"overlayPosition": {"anchorCell": "H2"}}}}}
            ],
        }
    )
    assert said == "Added a chart. The chart went at H9 on Sheet1: H2 has something on it already"
    assert overlaps(g) == []


def chart_boxes(book: Workbook, sheet: str = "Data") -> list[tuple[int, int, int, int]]:
    ws = book.wb[sheet]
    return [book._chart_box(ws, c) for c in ws._charts]


def apart(found: list[tuple[int, int, int, int]]) -> bool:
    return not any(
        a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]
        for i, a in enumerate(found)
        for b in found[:i]
    )


def test_in_an_excel_file_a_chart_goes_on_free_cells(tmp_path):
    """Two charts with no place given used to share one corner, the second exactly over the
    first; and a chart given a cell went there whatever was in it."""
    book = sales_file(tmp_path)
    ws = book.wb["Data"]
    for r in range(2, 8):
        ws.cell(r, 2).value = f"Area {r}"  # no label twice: each chart is of the rows as they are
    first = book.apply({"op": "chart", "labels": "Area", "values": "Takings"})
    second = book.apply({"op": "chart", "labels": "Area", "values": "Count", "type": "line"})
    assert first == "Added a bar chart of Takings on Data" and second == "Added a line chart of Count on Data"
    found = chart_boxes(book)
    assert found[0][:2] == (1, 8) and apart(found)  # the first at H1, as ever
    # On the data, and on the first chart: moved, and the answer says where to.
    for asked in ("B2", "H1"):
        said = book.apply({"op": "chart", "labels": "Area", "values": "Price", "at": asked})
        assert f"({asked} was asked for, but something is there already)" in said
    found = chart_boxes(book)
    assert len(found) == 4 and apart(found)
    assert not any(box[0] <= 7 and box[1] <= 6 for box in found)  # none over A1:F7
    # A wide column is counted as wide: the chart at H1 covers fewer of them.
    assert found[0] == (1, 8, 15, 16)
    ws.column_dimensions["H"].width = 60
    assert chart_boxes(book)[0] == (1, 8, 15, 11)
    # Moving one is the same: onto free cells, or it says where it went instead.
    said = book.apply({"op": "move_chart", "chart": 1, "to": "A1"})
    assert "(A1 was asked for, but something is there already)" in said and apart(chart_boxes(book))
    out = book.save()
    assert out.exists()


async def test_in_excel_itself_a_pivot_and_a_chart_stay_clear_of_what_is_there():
    app, sheet = excel(TAKINGS, "Data")
    # A pivot table at H1:I5 and a chart from K1 to S18, as Excel reports them.
    block = SimpleNamespace(Row=1, Column=8, Rows=SimpleNamespace(Count=5), Columns=SimpleNamespace(Count=2))
    sheet.pivots.append(SimpleNamespace(Name="PyxiPivot1", TableRange2=block))
    there = SimpleNamespace(
        TopLeftCell=SimpleNamespace(Row=1, Column=11), BottomRightCell=SimpleNamespace(Row=18, Column=19)
    )
    sheet.ChartObjects = lambda: Items([there])  # type: ignore[method-assign]
    t = await opened(ExcelLive, app)

    def corner(line: str) -> tuple[float, float]:
        left, top = line.split("AddChart2(-1, 51, ")[1].split(", ")[:2]
        return float(left) / 10, float(top) / 10  # the pretend Excel: ten points a column and a row

    # With no place given: not at H1 (two right of the data), where the pivot table is.
    said = await run(t, op="chart", labels="Item", values="Takings")
    assert said == "Added a bar chart of Takings on Data"
    col, row = corner(next(x for x in app.log if "AddChart2" in x))
    assert not (row <= 18 and col <= 19), (row, col)  # clear of the data, the pivot, the chart
    # Asked for on the pivot table: moved, and it says so.
    app.log.clear()
    said = await run(t, op="chart", labels="Item", values="Takings", at="H2")
    assert said.startswith("Added a bar chart of Takings on Data, at ")
    assert said.endswith("(H2 was asked for, but something is there already)")
    col, row = corner(next(x for x in app.log if "AddChart2" in x))
    assert not (row <= 18 and col <= 19), (row, col)
    # A second pivot table, asked for under the chart.
    app.log.clear()
    said = await run(t, op="pivot", group_by="Area", value="Count", at="L3")
    assert "(L3 was asked for, but something is there already)" in said
    made: Any = next(x for x in app.log if "CreatePivotTable(" in x)
    assert "CreatePivotTable(Data.Range(L3)" not in made
