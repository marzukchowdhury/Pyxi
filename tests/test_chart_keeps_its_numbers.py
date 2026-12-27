"""A chart Pyxi saves holds the numbers it draws, not only the ranges they are in.

Live, 27 December 2026: "I start with 500 dollars and save 200 a month for a year, with a line
chart of it growing." Every cell read right, and the chart was a flat line at $0.00: openpyxl
saves a chart as its ranges alone, and the office app that opened it draws what a chart holds.

Real files in a temp folder; no model, no network, no LibreOffice.
"""

from __future__ import annotations

import re
import zipfile
from datetime import datetime
from html import unescape

import pytest
from openpyxl import Workbook as NewBook
from openpyxl import load_workbook
from openpyxl.chart import BarChart, LineChart, PieChart, Reference, ScatterChart, Series

from pyxi.agents import ledger
from pyxi.agents.ledger import Workbook, new_workbook
from pyxi.agents.ledger_results import write_results


@pytest.fixture(autouse=True)
def no_libreoffice(monkeypatch):
    monkeypatch.setattr(ledger, "_worked_out", lambda *a, **kw: None)
    monkeypatch.setattr(ledger, "_worked_out_for_save", lambda *a, **kw: None)


def held(path, n: int = 1) -> dict[str, list[tuple[str, list[str | None]]]]:
    """What a chart holds, by what it is for: {"val": [("num", ["700", ..])], "cat": ..}."""
    with zipfile.ZipFile(path) as z:
        xml = z.read(f"xl/charts/chart{n}.xml").decode()
    out: dict[str, list] = {}
    for role, body in re.findall(r"<(tx|cat|val|xVal|yVal)>(<(?:num|str)Ref>.*?)</\1>", xml, re.S):
        cache = re.search(r"<(num|str)Cache>(.*?)</\1Cache>", body, re.S)
        if cache is None:
            out.setdefault(role, []).append(("none", []))
            continue
        assert f"<{cache[1]}Ref>" in body  # words under strRef, numbers under numRef
        points: list[str | None] = [None] * int(re.search(r'<ptCount val="(\d+)"', cache[2])[1])
        for i, v in re.findall(r'<pt idx="(\d+)"><v>(.*?)</v>', cache[2]):
            points[int(i)] = unescape(v)
        out.setdefault(role, []).append((cache[1], points))
    return out


def test_the_savings_sheet_of_that_day(tmp_path):
    """A balance carried down from the row before: worked out here, and in the chart."""
    book = new_workbook("Savings Growth", tmp_path)
    cells = {"A1": "Month", "B1": "Starting balance", "C1": "Monthly saving", "D1": "Ending balance"}
    for r in range(2, 14):
        cells |= {f"A{r}": r - 1, f"B{r}": 500 if r == 2 else f"=D{r - 1}", f"C{r}": 200, f"D{r}": f"=B{r}+C{r}"}
    book.apply({"op": "set_cells", "cells": cells})
    book.apply({"op": "chart", "type": "line", "labels": "Month", "values": "Ending balance", "title": "Savings growth"})
    out = book.save()
    got = held(out)
    assert got["val"] == [("num", [str(500 + 200 * i) for i in range(1, 13)])]
    assert got["cat"] == [("num", [str(i) for i in range(1, 13)])]
    assert got["tx"] == [("str", ["Ending balance"])]
    assert load_workbook(out, data_only=True).active["D13"].value == 2900
    # Changed and saved again: the chart follows, it doesn't keep the numbers it had.
    again = Workbook(out)
    again.apply({"op": "set_cells", "cells": {"B2": 1000}})
    assert held(again.save())["val"] == [("num", [str(1000 + 200 * i) for i in range(1, 13)])]


def sheet(rows, title: str = "Tom's R&D"):
    wb = NewBook()
    ws = wb.active
    ws.title = title
    for row in rows:
        ws.append(row)
    return wb, ws


def saved(tmp_path, wb, results=None):
    path = tmp_path / "s.xlsx"
    wb.save(path)
    count = write_results(path, results or {}, wb)
    assert not list(tmp_path.glob(".pyxi-*"))
    return path, count


def test_words_numbers_several_series_and_every_kind_of_chart(tmp_path):
    wb, ws = sheet([["Team", "2025", 2026], ["R&D <new>", 3, 4.5], ["Sales", None, 6], ["Total", "n/a", "=C2+C3"]])
    for i, chart in enumerate((BarChart(), LineChart(), PieChart())):
        chart.add_data(Reference(ws, min_col=2, max_col=3, min_row=1, max_row=4), titles_from_data=True)
        chart.set_categories(Reference(ws, min_col=1, min_row=2, max_row=4))
        ws.add_chart(chart, f"F{1 + 16 * i}")
    path, count = saved(tmp_path, wb)
    assert count == 0  # no formula cell was given a result
    for n in (1, 2, 3):
        got = held(path, n)
        assert got["cat"][0] == ("str", ["R&D <new>", "Sales", "Total"])
        assert got["tx"] == [("str", ["2025"]), ("str", ["2026"])]
        # A blank and a word among the numbers are gaps, never a 0 that nobody typed.
        assert got["val"] == [("num", ["3", None, None]), ("num", ["4.5", "6", "10.5"])]
    again = load_workbook(path)
    assert len(again.active._charts) == 3 and again.active["C4"].value == "=C2+C3"


def test_dates_and_a_scatter(tmp_path):
    wb, ws = sheet([["Day", "Reading"], [datetime(2026, 12, 1), 1.25], [datetime(2026, 12, 2), 2]])
    line = LineChart()
    line.add_data(Reference(ws, min_col=2, min_row=2, max_row=3))
    line.set_categories(Reference(ws, min_col=1, min_row=2, max_row=3))
    ws.add_chart(line, "E1")
    dots = ScatterChart()
    dots.series.append(Series(Reference(ws, min_col=2, min_row=2, max_row=3), Reference(ws, min_col=1, min_row=2, max_row=3)))
    ws.add_chart(dots, "E20")
    path, _ = saved(tmp_path, wb)
    assert [float(v) for v in held(path)["cat"][0][1]] == [46357, 46358]  # as Excel counts days
    assert held(path, 2)["yVal"] == [("num", ["1.25", "2"])] and held(path, 2)["xVal"][0][0] == "num"
    with zipfile.ZipFile(path) as z:
        assert f"<formatCode>{ws['A2'].number_format}</formatCode>" in z.read("xl/charts/chart1.xml").decode()


def test_what_is_not_known_is_not_made_up(tmp_path):
    """A formula nobody worked out leaves its own range empty; the rest of the chart is filled,
    and so is a chart of simple sums in a workbook that has harder ones elsewhere."""
    wb, ws = sheet([["", "Easy", "Hard"], ["a", "=2+3", "=MEDIAN(1,2)"], ["b", 7, 8]])
    chart = BarChart()
    chart.add_data(Reference(ws, min_col=2, max_col=3, min_row=1, max_row=3), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=1, min_row=2, max_row=3))
    ws.add_chart(chart, "F1")
    path, count = saved(tmp_path, wb)
    assert count == 0 and held(path)["val"] == [("num", ["5", "7"]), ("none", [])]
    path, count = saved(tmp_path, wb, {ws.title: {"B2": 5, "C2": 1.5}})
    assert count == 2 and held(path)["val"] == [("num", ["5", "7"]), ("num", ["1.5", "8"])]


def test_a_hidden_row_is_left_to_the_app(tmp_path):
    """Excel doesn't draw a hidden row, so a chart over one isn't given its number."""
    wb, ws = sheet([["a", 1], ["b", 2], ["c", 3]])
    chart = BarChart()
    chart.add_data(Reference(ws, min_col=2, min_row=1, max_row=3))
    ws.add_chart(chart, "F1")
    ws.row_dimensions[2].hidden = True
    path, _ = saved(tmp_path, wb)
    assert held(path)["val"] == [("none", [])]
