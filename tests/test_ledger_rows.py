"""A line added in the middle of a list goes in its own row, and the totals count it
(ledger_rows.py). Live, 25 December: it went over the total of a budget."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from openpyxl import Workbook as Book
from openpyxl import load_workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Font, PatternFill

from pyxi.agents.ledger import Workbook, run_ledger
from pyxi.agents.ledger_rows import settle, stretch_formula


@pytest.fixture
def budget(tmp_path: Path) -> Path:
    wb = Book()
    ws = wb.active
    ws.title = "Budget"
    rows = [
        ["Monthly budget"], [], ["Coming in", "Amount"], ["Pay", 3200], [], ["Going out", "Amount"],
        ["Rent", 1400], ["Groceries", 450], ["Savings", 300],
        ["Total going out", "=SUM(B7:B9)"], ["Left over", "=B4-B10"],
    ]  # fmt: skip
    for r, row in enumerate(rows, 1):
        for c, v in enumerate(row, 1):
            ws.cell(r, c, v)
    for r in (7, 8, 9):
        ws.cell(r, 2).number_format = "$#,##0"
    ws["B10"].font = Font(bold=True)
    ws["A6"].fill = PatternFill("solid", start_color="FF112233")
    chart = BarChart()
    chart.add_data(Reference(ws, min_col=2, min_row=7, max_row=9))
    chart.set_categories(Reference(ws, min_col=1, min_row=7, max_row=9))
    ws.add_chart(chart, "E2")
    other = wb.create_sheet("Year")
    other["A1"] = "=12*SUM(Budget!B7:B9)"
    path = tmp_path / "budget.xlsx"
    wb.save(path)
    return path


def _job(path: Path, edits: list[dict], task: str = "Add a phone bill of 65 dollars") -> Path:
    replies = [json.dumps({"summary": "Done.", "edits": edits}), json.dumps({"edits": []})]

    async def ask(system: str, prompt: str) -> tuple[str, float]:
        return replies.pop(0) if replies else '{"edits": []}', 0.0

    out = asyncio.run(run_ledger(task, files=[str(path)], ask=ask))
    assert out.outputs, (out.summary, out.problems)
    return Path(out.outputs[0])


def _check(path: Path) -> None:
    wb = load_workbook(path)
    ws = wb["Budget"]
    lines = [(ws.cell(r, 1).value, ws.cell(r, 2).value) for r in range(6, 13)]
    assert lines == [
        ("Going out", "Amount"), ("Rent", 1400), ("Groceries", 450), ("Savings", 300), ("Phone", 65),
        ("Total going out", "=SUM(B7:B10)"), ("Left over", "=B4-B11"),
    ]  # fmt: skip
    assert ws["B10"].number_format == "$#,##0" and not ws["B10"].font.bold and ws["B11"].font.bold
    assert wb["Year"]["A1"].value == "=12*SUM(Budget!B7:B10)"
    assert ws._charts[0].series[0].val.numRef.f.replace("$", "").endswith("B7:B10")


@pytest.mark.parametrize(
    "edits",
    [
        [{"op": "insert_rows", "at": 10, "rows": [["Phone", 65]]}],
        # as it was planned live: every number off the sheet as it would be by then
        [
            {"op": "insert_rows", "at": 10, "count": 1},
            {"op": "set_cells", "cells": {"A10": "Phone", "B10": 65}},
            {"op": "set_cells", "cells": {"B11": "=SUM(B7:B10)"}},
        ],
        [
            {"op": "insert_rows", "at": 10},
            {"op": "set_cells", "cells": {"A10": "Phone", "B10": 65, "B11": "=SUM(B7:B10)", "B12": "=B4-B11"}},
        ],
        # the new row by the sheet as it will be, the lines under it by the outline
        [
            {"op": "insert_rows", "at": 10},
            {"op": "set_cells", "cells": {"A10": "Phone", "B10": 65}},
            {"op": "set_cells", "cells": {"B11": "=B4-B11"}},
        ],
        [
            {"op": "insert_rows", "at": 10, "rows": [["Phone", 65]]},
            {"op": "set_cells", "cells": {"B11": "=SUM(B7:B10)"}},
        ],
        [
            {"op": "insert_rows", "at": 10, "rows": [["Phone", 65]]},
            {"op": "set_cells", "cells": {"B10": "=SUM(B7:B10)"}},
        ],
    ],
)  # fmt: skip
def test_a_line_added_above_a_total(budget: Path, edits: list[dict]) -> None:
    _check(_job(budget, edits))


def test_two_lines_put_in_one_after_the_other(budget: Path) -> None:
    out = _job(budget, [
        {"op": "insert_rows", "at": 10},
        {"op": "set_cells", "cells": {"A10": "Phone", "B10": 65}},
        {"op": "insert_rows", "at": 11},
        {"op": "set_cells", "cells": {"A11": "Internet", "B11": 50}},
    ])  # fmt: skip
    ws = load_workbook(out)["Budget"]
    assert [ws.cell(r, 1).value for r in range(9, 14)] == ["Savings", "Phone", "Internet", "Total going out", "Left over"]
    assert ws["B12"].value == "=SUM(B7:B11)" and ws["B13"].value == "=B4-B12"


def test_a_first_line_looks_like_the_lines_and_is_counted(budget: Path) -> None:
    ws = load_workbook(_job(budget, [{"op": "insert_rows", "at": 7, "rows": [["Phone", 65]]}]))["Budget"]
    assert ws["A7"].value == "Phone" and ws["B11"].value == "=SUM(B7:B10)"
    assert ws["A7"].fill.fill_type is None and ws["B7"].number_format == "$#,##0"


def test_a_subtotal_or_a_heading_put_in_is_not_counted(budget: Path) -> None:
    ws = load_workbook(_job(budget, [{"op": "insert_rows", "at": 10, "rows": [["So far", "=SUM(B7:B9)"]]}]))["Budget"]
    assert ws["B11"].value == "=SUM(B7:B9)"
    ws = load_workbook(_job(budget, [{"op": "insert_rows", "at": 10, "rows": [["Not paid yet"]]}]))["Budget"]
    assert ws["B11"].value == "=SUM(B7:B9)"


def test_an_edit_of_the_line_that_moved_is_still_its_own(budget: Path) -> None:
    """A blank line above the total, and the total's name put differently: the outline's row."""
    ws = load_workbook(_job(budget, [
        {"op": "insert_rows", "at": 10},
        {"op": "set_cells", "cells": {"A10": "Grand total"}},
        {"op": "set_cells", "cells": {"A11": "Left to spend"}},
    ], task="Leave a blank line above the total and rename it"))["Budget"]  # fmt: skip
    assert [ws.cell(r, 1).value for r in (10, 11, 12)] == [None, "Grand total", "Left to spend"]


def test_a_title_put_in_at_the_top(budget: Path) -> None:
    ws = load_workbook(_job(budget, [
        {"op": "insert_rows", "at": 1}, {"op": "set_cells", "cells": {"A1": "The Smiths"}},
    ], task="Put our name at the top"))["Budget"]  # fmt: skip
    assert [ws["A1"].value, ws["A2"].value] == ["The Smiths", "Monthly budget"]
    assert ws["B11"].value == "=SUM(B8:B10)"


def test_numbers_that_are_the_outlines_are_left_alone(budget: Path) -> None:
    edits = [
        {"op": "insert_rows", "at": 5, "count": 2},
        {"op": "set_cells", "cells": {"B9": 350}},
        {"op": "format", "range": "A10:B10", "bold": True},
    ]
    out, counted = asyncio.run(settle(edits, [Workbook(budget)]))
    assert out == edits and counted == set()


def test_a_running_total_is_not_stretched() -> None:
    assert stretch_formula("=SUM(B2:B9)", "S", "S", 10, 1, {2}, True, False) == "=SUM(B2:B10)"
    assert stretch_formula("=SUM(C2:C9)", "S", "S", 10, 1, {2}, True, False) == "=SUM(C2:C9)"
    assert stretch_formula("=SUM(Other!B2:B9)", "S", "S", 10, 1, {2}, True, False) == "=SUM(Other!B2:B9)"


class _Google:
    """A Google Sheet as the edits see one, with a local workbook standing in for it."""

    kind = "gsheet"

    def __init__(self, path: Path) -> None:
        self.book, self.asked, self.filled = Workbook(path), [], {"Budget": 1}
        self.grids: dict = {}

    def _default(self) -> str:
        return "Budget"

    def _title(self, name: str) -> str:
        return self.book.sheet(name).title

    async def _fresh(self, titles: list[str]) -> None:
        for t in titles:
            self.grids[t] = [[c.value for c in row] for row in self.book.wb[t].iter_rows()]

    async def apply(self, op: dict) -> str:
        self.asked.append(op)
        if op["op"] == "set_cells":
            self.filled["Budget"] += len(op["cells"])
        return self.book.apply(op)


def test_a_google_sheet_gets_the_same(budget: Path) -> None:
    from pyxi.agents.ledger import _apply

    target = _Google(budget)
    said = asyncio.run(_apply(target, {"op": "insert_rows", "at": 10, "rows": [["Phone", 65]]}))
    assert said == "Added Phone on Budget, counted in the totals"
    ws = target.book.wb["Budget"]
    assert [ws.cell(r, 1).value for r in (10, 11)] == ["Phone", "Total going out"]
    assert ws["B11"].value == "=SUM(B7:B10)" and ws["B12"].value == "=B4-B11"
    assert target.filled == {"Budget": 2}  # their own table: not laid out again
    assert "like" not in target.asked[0]
    asyncio.run(_apply(target, {"op": "insert_rows", "at": 7, "rows": [["Gym", 30]]}))
    assert target.asked[-3]["like"] == "below" and ws["B12"].value == "=SUM(B7:B11)"


def test_what_was_done_is_said_plainly() -> None:
    from pyxi.agents.jobs import _tally

    said = _tally(["Set 4 cells on Budget", "Added Phone on Budget", "Set 1 cell on Budget", "Set 1 cell on Year"])
    assert said == ["Added Phone on Budget", "Filled in 5 cells on Budget", "Filled in 1 cell on Year"]


def test_a_sheet_they_asked_for_is_what_opens(budget: Path) -> None:
    from pyxi.agents.jobs import _tally

    wb = load_workbook(_job(budget, [
        {"op": "add_sheet", "name": "Summary", "rows": [["What", "How much"], ["Out", "=Budget!B10"]]},
    ], task="Add a summary sheet"))  # fmt: skip
    assert wb.active.title == "Summary"
    assert [ws.title for ws in wb if ws.sheet_view.tabSelected] == ["Summary"]
    assert load_workbook(_job(budget, [{"op": "set_cells", "cells": {"B7": 1500}}])).active.title == "Budget"
    assert _tally(["Added sheet Summary", "Set 11 cells on Summary", "Formatted 1 cell on Summary", "Formatted 2 cells on Budget", "Formatted 2 cells on Budget"]) == [
        "Added sheet Summary", "Formatted 4 cells on Budget"]  # fmt: skip


@pytest.fixture
def export(tmp_path: Path) -> Path:
    wb = Book()
    ws = wb.active
    ws.title = "Customers"
    for row in [
        ["Name", "Email", "Spent"], ["Maya Chen", "maya@example.com", 120.5], ["Omar Reyes", "omar@example.com", 88],
        [None, None, None], ["Tom Avery", "tom@example.com", 64], ["Omar Reyes", "omar@example.com", 88],
        ["ines duarte", "ines@example.com", 310.25], ["Sam Okafor", "sam@example.com", 42.1],
    ]:  # fmt: skip
        ws.append(row)
    path = tmp_path / "customers.xlsx"
    wb.save(path)
    return path


@pytest.mark.parametrize("first", ["clean_table", "remove_duplicates"])
def test_what_is_written_after_rows_went_stays_with_its_own_row(export: Path, first: str) -> None:
    """Live, 25 December: one customer's date and amount ended up on another's line."""
    ws = load_workbook(_job(export, [
        {"op": first},
        {"op": "set_cells", "cells": {"A7": "Ines Duarte", "B7": "ines@example.com", "A8": "Sam Okafor", "C8": 45}},
    ], task="Clean this up"))["Customers"]  # fmt: skip
    rows = [r for r in ws.iter_rows(min_row=2, values_only=True) if any(r)]
    assert rows == [
        ("Maya Chen", "maya@example.com", 120.5), ("Omar Reyes", "omar@example.com", 88), ("Tom Avery", "tom@example.com", 64),
        ("Ines Duarte", "ines@example.com", 310.25), ("Sam Okafor", "sam@example.com", 45),
    ]  # fmt: skip


def test_after_a_sort_a_line_is_not_written_over(export: Path) -> None:
    edits = [{"op": "sort", "by": "Spent", "descending": True}, {"op": "set_cells", "cells": {"C8": 50}}]
    ws = load_workbook(_job(export, edits, task="Sort by spent and make Sam's 50"))["Customers"]
    assert sorted(r[2] for r in ws.iter_rows(min_row=2, values_only=True) if r[2]) == [42.1, 64, 88, 88, 120.5, 310.25]
    ranks = {"D1": "Rank", "D2": 1, "D3": 2}
    ws = load_workbook(_job(export, [edits[0], {"op": "set_cells", "cells": ranks}], task="Sort and rank"))["Customers"]
    assert (ws["A2"].value, ws["D2"].value) == ("ines duarte", 1)


@pytest.mark.parametrize("line", [{"rows": [["Phone bill", 65]]}, {}])
@pytest.mark.parametrize("counts", [True, False])
def test_a_total_beside_shares_goes_back_to_its_own_line(tmp_path: Path, line: dict, counts: bool) -> None:
    """Live, 25 December: the shares are the same formula on every line, the total was written
    where it now is, and it landed on "Left over"."""
    from openpyxl import Workbook as Book

    book = Book()
    ws = book.active
    ws.title = "Budget"
    for ref, v in {
        "A5": "=B9", "A9": "Pay", "B9": 3200, "A10": "Going out", "B10": "Amount", "C10": "Share",
        "A11": "Rent", "B11": 1400, "C11": "=B11/$A$5", "A12": "Groceries", "B12": 450, "C12": "=B12/$A$5",
        "A13": "Savings", "B13": 300, "C13": "=B13/$A$5", "A14": "Total going out", "B14": "=SUM(B11:B13)",
        "C14": "=B14/$A$5", "A15": "Left over", "B15": "=A5-B14", "C15": "=B15/$A$5",
    }.items():  # fmt: skip
        ws[ref] = v
    book.save(tmp_path / "Budget.xlsx")
    new = {} if line else {"A14": "Phone bill", "B14": 65}
    cells = {**new, "C14": "=B14/$A$5", "B15": "=SUM(B11:B14)", "C15": "=B15/$A$5"}
    if not counts:  # by the outline's numbers: the total is still on line 14
        cells = {"B14": "=SUM(B11:B14)"}
        line = {"rows": [["Phone bill", 65]]}
    out = _job(tmp_path / "Budget.xlsx", [{"op": "insert_rows", "at": 14, **line}, {"op": "set_cells", "cells": cells}])
    ws = load_workbook(out)["Budget"]
    assert [ws.cell(r, 1).value for r in (14, 15, 16)] == ["Phone bill", "Total going out", "Left over"]
    assert [ws.cell(r, 2).value for r in (14, 15, 16)] == [65, "=SUM(B11:B14)", "=A5-B15"]
    assert [ws.cell(r, 3).value for r in (15, 16)] == ["=B15/$A$5", "=B16/$A$5"]


def test_a_total_is_not_written_over_the_line_beside_it() -> None:
    from types import SimpleNamespace

    from openpyxl import Workbook as Book

    from pyxi.agents.ledger import LedgerError
    from pyxi.agents.ledger_rows import not_twice

    book = Book()
    ws = book.active
    ws.title = "Budget"
    ws["B15"], ws["B16"] = "=SUM(B11:B14)", "=A5-B15"
    target = SimpleNamespace(kind="xlsx", sheet=lambda _name: ws)
    places = SimpleNamespace(axes={(0, "row", "budget"): SimpleNamespace(moved=True)})

    def put(cells: dict) -> None:
        asyncio.run(not_twice({"op": "set_cells", "sheet": "Budget", "cells": cells}, target, 0, places))

    with pytest.raises(LedgerError, match="B15 already has"):
        put({"B16": "=SUM(B$11:B14)"})
    put({"B15": "=SUM(B11:B14)"})  # the total itself, again
    put({"B16": "=A5-SUM(B11:B14)"})  # another sum for that line
    put({"B15": "=A5-B14", "B16": "=SUM(B11:B14)"})  # the two lines changed about


def test_a_cell_the_new_row_was_left_without_is_its_own(tmp_path: Path) -> None:
    """Live, 25 December: the row went in without its share, and the share, written next, went
    on the line the new one had moved down."""
    from openpyxl import Workbook as Book

    book = Book()
    ws = book.active
    ws.title = "Budget"
    for r, (name, v) in enumerate([("Income", 3200), ("Rent", 1400), ("Groceries", 450), ("Savings", 300)], 1):
        ws.append([name, v, f"=B{r}/$B$1"])
    ws.append(["Total", "=SUM(B2:B4)", "=B5/$B$1"])
    book.save(tmp_path / "Budget.xlsx")
    out = _job(
        tmp_path / "Budget.xlsx",
        [{"op": "insert_rows", "at": 4, "rows": [["Phone", 65]]}, {"op": "set_cells", "cells": {"C4": "=B4/$B$1"}}],
    )
    ws = load_workbook(out)["Budget"]
    assert [[c.value for c in row] for row in ws["A4:C6"]] == [
        ["Phone", 65, "=B4/$B$1"],
        ["Savings", 300, "=B5/$B$1"],
        ["Total", "=SUM(B2:B5)", "=B6/$B$1"],
    ]


@pytest.mark.parametrize("row", [["Phone", 65], ["Phone", 65, None], ["Bills"], ["Phone", 65, "n/a"]])
@pytest.mark.parametrize("at", [2, 4, 5])
def test_a_new_row_is_worked_out_like_the_lines_beside_it(tmp_path: Path, row: list, at: int) -> None:
    from openpyxl import Workbook as Book

    book = Book()
    ws = book.active
    for r, (name, v) in enumerate([("Income", 3200), ("Rent", 1400), ("Groceries", 450), ("Savings", 300)], 1):
        ws.append([name, v, f"=B{r}/$B$1", f"=B{r}" if r == 1 else f"=D{r - 1}+B{r}"])
    book.save(tmp_path / "Budget.xlsx")
    ws = load_workbook(_job(tmp_path / "Budget.xlsx", [{"op": "insert_rows", "at": at, "rows": [row]}])).active
    want = row[2] if len(row) > 2 and row[2] else None if len(row) == 1 else f"=B{at}/$B$1"
    assert ws.cell(at, 3).value == want
    assert ws.cell(at, 4).value is None  # a running total looks at the line above: not guessed


def test_heights_and_widths_go_with_their_rows_and_columns(tmp_path) -> None:
    from openpyxl import Workbook, load_workbook

    from pyxi.agents.ledger import Workbook as Book

    wb = Workbook()
    ws = wb.active
    for r in range(1, 6):
        ws.append([f"line {r}", r, r * 2])
        ws.row_dimensions[r].height = 20 + r
    ws.row_dimensions[4].hidden = True
    for letter, w in (("A", 30), ("B", 11), ("C", 22)):
        ws.column_dimensions[letter].width = w
    wb.save(tmp_path / "b.xlsx")
    book = Book(tmp_path / "b.xlsx")
    book.op_insert_rows({"at": 3})
    book.op_insert_columns({"at": "B"})
    book.wb.save(tmp_path / "c.xlsx")
    ws = load_workbook(tmp_path / "c.xlsx").active
    assert [ws.row_dimensions[r].height for r in range(1, 7)] == [21, 22, None, 23, 24, 25]
    assert ws.row_dimensions[5].hidden and not ws.row_dimensions[4].hidden
    assert [ws.column_dimensions[c].width for c in "ACD"] == [30, 11, 22]
    book.op_delete_rows({"from": 2, "to": 3})
    assert [book.wb.active.row_dimensions[r].height for r in range(1, 5)] == [21, 23, 24, 25]
