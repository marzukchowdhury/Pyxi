"""Questions about a spreadsheet are answered by adding it up in code (agents/sheet_ask.py),
and everyday formulas are worked out without an office app (agents/sheet_calc.py)."""

from __future__ import annotations

import random
import re
from datetime import date, timedelta

import pytest
from openpyxl import Workbook

from pyxi.agents import sheet_ask
from pyxi.agents.sheet_calc import Calc, CellError, Unknown


def sales(tmp_path, revenue_formula: bool = True):
    """A made-up sales sheet with the mess a real one has, and the right answers worked out
    here the plain way, so every figure the module gives can be checked against them."""
    random.seed(7)
    regions = ["West", "East", "North", "South"]
    reps = ["Sam", "Alex", "Priya", "Jordan", "Casey", "Morgan"]
    products = {"Lamp": 39.5, "Desk": 249.0, "Chair": 129.0, "Shelf": 89.0, "Rug": 59.0}
    rows = []
    start = date(2026, 1, 1)
    for i in range(1, 241):
        d = start + timedelta(days=random.randrange(0, 300))
        p = random.choice(list(products))
        rows.append(
            [
                f"A{1000 + i}",
                d,
                random.choice(regions),
                random.choice(reps),
                p,
                random.randint(1, 12),
                products[p],
                random.choice([0, 0, 0, 5, 10, 15]),
                random.choice(["Yes", "Yes", "Yes", "No"]),
            ]
        )
    rows.append(list(rows[10]))
    rows.append(list(rows[55]))
    rows[20][2] = "west"
    rows[21][2] = " East "
    rows[30][5] = "7"
    rows[40][5] = None
    rows[50][3] = ""
    wb = Workbook()
    ws = wb.active
    ws.title = "Orders"
    heads = ["Order ID", "Date", "Region", "Rep", "Product", "Units", "Unit price", "Discount %", "Paid"]
    ws.append(heads + (["Revenue"] if revenue_formula else []))
    for n, r in enumerate(rows, start=2):
        ws.append(r + ([f"=F{n}*G{n}*(1-H{n}/100)"] if revenue_formula else []))
    path = tmp_path / "sales.xlsx"
    wb.save(path)

    def rev(r):
        units = int(r[5]) if r[5] not in (None, "") else 0
        return units * r[6] * (1 - r[7] / 100)

    seen, good = set(), []
    for r in rows:
        if r[0] not in seen:
            seen.add(r[0])
            good.append(r)
    return path, rows, good, rev


def first_number(text: str) -> float:
    return float(re.search(r"-?[\d,]+(?:\.\d+)?", text.split(":", 1)[1]).group(0).replace(",", ""))


# ---------------------------------------------------------------------------- the questions
def test_a_total_is_the_sheets_own_and_says_what_is_odd(tmp_path):
    path, rows, good, rev = sales(tmp_path)
    got = sheet_ask.ask(path, {"op": "sum", "value": "Revenue"})
    assert first_number(got.headline) == pytest.approx(sum(rev(r) for r in rows), abs=0.01)
    assert "from 242 rows" in got.headline and got.read == "I read 242 rows of Orders in sales.xlsx."
    # The two repeated orders are counted, and the figure without them is given.
    [dup] = [n for n in got.notes if "exact repeats" in n]
    assert f"{sum(rev(r) for r in good):,.2f}" in dup
    without = sheet_ask.ask(path, {"op": "sum", "value": "Revenue", "without_duplicates": True})
    assert first_number(without.headline) == pytest.approx(sum(rev(r) for r in good), abs=0.01)


def test_arithmetic_on_columns_gives_the_same_total_with_no_revenue_column(tmp_path):
    path, rows, _, rev = sales(tmp_path, revenue_formula=False)
    got = sheet_ask.ask(path, {"op": "sum", "value": "[Units]*[Unit price]*(1-[Discount %]/100)"})
    assert first_number(got.headline) == pytest.approx(sum(rev(r) for r in rows), abs=0.01)
    assert any("typed as text" in n for n in got.notes) and any("nothing in Units" in n for n in got.notes)


def test_groups_differing_in_capitals_or_spaces_are_one(tmp_path):
    path, _, good, rev = sales(tmp_path)
    got = sheet_ask.ask(path, {"op": "sum", "value": "Revenue", "by": "region", "without_duplicates": True})
    want: dict[str, float] = {}
    for r in good:
        k = r[2].strip().title()
        want[k] = want.get(k, 0) + rev(r)
    assert len(got.lines) == 4
    for line in got.lines:
        name, rest = line.split(":", 1)
        assert float(rest.split("(")[0].replace(",", "")) == pytest.approx(want[name], abs=0.01), line
    best = max(want, key=lambda k: want[k])
    assert f"Highest is {best}" in got.headline
    assert any("Counted as one" in n and "'west'" in n for n in got.notes)


def test_who_sold_most_and_how_many_of_each(tmp_path):
    path, _, good, rev = sales(tmp_path)
    by_rep: dict[str, float] = {}
    for r in good:
        by_rep[r[3] or "(blank)"] = by_rep.get(r[3] or "(blank)", 0) + rev(r)
    got = sheet_ask.ask(path, {"op": "sum", "value": "Revenue", "by": "Rep", "top": 1, "without_duplicates": True})
    top = max(by_rep, key=lambda k: by_rep[k])
    # "Who sold the most?" names one winner, and the card still ranks everyone under it with
    # the winner marked. (Live, 1 December: the card held the winner's line and no other.)
    assert got.lines[0] == f"{top}: {by_rep[top]:,.2f} ({sum(1 for r in good if r[3] == top)} rows), highest"
    assert len(got.lines) == len(by_rep) and sum(", highest" in ln for ln in got.lines) == 1
    figures = [float(ln.split(":")[1].split("(")[0].replace(",", "")) for ln in got.lines]
    assert figures == sorted(figures, reverse=True)
    # By month the groups stay in the order of the year, and the lowest is marked where it is.
    low = sheet_ask.ask(path, {"op": "sum", "value": "Revenue", "by": "Date", "period": "month", "top": 1, "lowest": True})
    assert len(low.lines) > 1 and sum(", lowest" in ln for ln in low.lines) == 1
    totals = {ln.split(":")[0]: float(ln.split(":")[1].split("(")[0].replace(",", "")) for ln in low.lines}
    worst = min(totals, key=lambda k: totals[k])
    assert f"Lowest is {worst}" in low.headline and next(ln for ln in low.lines if ", lowest" in ln).startswith(worst)
    # "The top three" is still three.
    three = sheet_ask.ask(path, {"op": "sum", "value": "Revenue", "by": "Rep", "top": 3, "without_duplicates": True})
    assert len(three.lines) == 3 and three.lines[0].endswith(", highest")
    units = sheet_ask.ask(path, {"op": "sum", "value": "Units", "by": "Product", "without_duplicates": True})
    want: dict[str, int] = {}
    for r in good:
        want[r[4]] = want.get(r[4], 0) + (int(r[5]) if r[5] not in (None, "") else 0)
    got_units = {ln.split(":")[0]: int(ln.split(":")[1].split("(")[0].replace(",", "")) for ln in units.lines}
    assert got_units == want


def test_conditions_count_rows_and_what_they_are_worth(tmp_path):
    path, _, good, rev = sales(tmp_path)
    unpaid = [r for r in good if r[8] == "No"]
    got = sheet_ask.ask(
        path,
        {"op": "rows", "value": "Revenue", "where": [{"column": "Paid", "is": "no"}], "without_duplicates": True},
    )
    want = f"{len(unpaid)} rows where Paid is no, Revenue {sum(rev(r) for r in unpaid):,.2f} in all"
    assert got.headline.startswith(want)
    big = [r for r in unpaid if rev(r) > 1000]
    got = sheet_ask.ask(
        path,
        {
            "op": "count",
            "value": "Revenue",
            "where": [{"column": "Paid", "is": "No"}, {"column": "Revenue", "over": 1000}],
            "without_duplicates": True,
        },
    )
    assert first_number(got.headline) == len(big)


def test_the_best_month_is_found_and_months_come_in_order(tmp_path):
    path, _, good, rev = sales(tmp_path)
    by_month: dict[int, float] = {}
    for r in good:
        by_month[r[1].month] = by_month.get(r[1].month, 0) + rev(r)
    got = sheet_ask.ask(
        path, {"op": "sum", "value": "Revenue", "by": "Date", "period": "month", "without_duplicates": True}
    )
    best = max(by_month, key=lambda k: by_month[k])
    assert f"Highest is {sheet_ask.MONTHS[best - 1]} with {by_month[best]:,.2f}" in got.headline
    assert [ln.split(":")[0] for ln in got.lines] == [sheet_ask.MONTHS[m - 1] for m in sorted(by_month)]
    # A date column grouped with no period said goes by month, never one line a day.
    same = sheet_ask.ask(path, {"op": "sum", "value": "Revenue", "by": "Date", "without_duplicates": True})
    assert same.lines == got.lines


def test_duplicates_and_what_is_wrong_with_the_data(tmp_path):
    path, _, _, _ = sales(tmp_path)
    dup = sheet_ask.ask(path, {"op": "duplicates"})
    assert dup.headline == "2 duplicate rows, matching on every column." and len(dup.lines) == 2
    by_id = sheet_ask.ask(path, {"op": "duplicates", "columns": ["Order ID"]})
    assert by_id.headline.startswith("2 duplicate rows, matching on Order ID")
    wrong = " ".join(sheet_ask.ask(path, {"op": "problems"}).lines)
    assert "2 rows repeat an earlier row exactly" in wrong
    assert "Units: 1 number is typed as text (row 32)" in wrong
    assert "Units: 1 empty cell (row 42)" in wrong
    assert "Region: the same value is written more than one way" in wrong and "' East '" in wrong
    assert "Rep: 1 empty cell (row 52)" in wrong


def test_what_cant_be_answered_says_why(tmp_path):
    path, _, _, _ = sales(tmp_path)
    with pytest.raises(sheet_ask.AskError, match="no column called 'Profit'"):
        sheet_ask.ask(path, {"op": "sum", "value": "Profit"})
    with pytest.raises(sheet_ask.AskError, match="Which column should I add up"):
        sheet_ask.ask(path, {"op": "sum"})
    with pytest.raises(sheet_ask.AskError, match="doesn't hold dates"):
        sheet_ask.ask(path, {"op": "sum", "value": "Units", "by": "Region", "period": "month"})
    other = tmp_path / "notes.txt"
    other.write_text("x", encoding="utf-8")
    with pytest.raises(sheet_ask.AskError, match="isn't a spreadsheet"):
        sheet_ask.ask(other, {"op": "sum", "value": "A"})


def test_a_csv_is_read_the_same_way(tmp_path):
    path = tmp_path / "t.csv"
    path.write_text(
        'Shop,Amount,When\nAcme,"1,200.50",2026-01-05\nacme,300,2026-02-01\nBolt,(50),2026-02-03\n',
        encoding="utf-8",
    )
    got = sheet_ask.ask(path, {"op": "sum", "value": "Amount", "by": "Shop"})
    assert got.lines == ["Acme: 1,500.50 (2 rows), highest", "Bolt: -50 (1 row)"]


def test_a_totals_row_under_the_table_is_not_a_record(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["Item", "Cost"])
    ws.append(["Tea", 4])
    ws.append(["Cake", 6])
    ws.append(["Total", "=SUM(B2:B3)"])
    path = tmp_path / "t.xlsx"
    wb.save(path)
    got = sheet_ask.ask(path, {"op": "sum", "value": "Cost"})
    assert got.headline == "Total Cost: 10, from 2 rows."


# ---------------------------------------------------------------------------- formulas
def calc(cells: dict[str, object]):
    wb = Workbook()
    ws = wb.active
    for ref, v in cells.items():
        ws[ref] = v
    c = Calc(wb)
    return lambda ref: c.value(ws, ws[ref].row, ws[ref].column)


def test_everyday_formulas_are_worked_out():
    at = calc(
        {
            "A1": 10,
            "A2": 2.5,
            "A3": "7",
            "A4": None,
            "A5": "word",
            "B1": "=A1*A2*(1-10/100)",
            "B2": "=SUM(A1:A5)",
            "B3": "=A1*A3",
            "B4": "=A1+A4",
            "B5": "=AVERAGE(A1:A2)",
            "B6": "=ROUND(A1/3,2)",
            "B7": '=IF(A1>5,"big","small")',
            "B9": "=50%*A1",
            "B10": "=B1+B2",
            "B11": '=SUMIF(A1:A3,">3")',
            "B12": '=COUNTIF(A1:A5,"word")',
            "B13": "=IFERROR(A1/A4,0)",
            "B14": '=A1&" units"',
            "B15": "=MAX(A1:A5)-MIN(A1:A2)",
            "B16": "=ROUND(2.5,0)",
            "B17": "=COUNTA(A1:A5)",
        }
    )
    assert at("B1") == 22.5
    assert at("B2") == 12.5  # SUM skips the number typed as text and the word, as Excel does
    assert at("B3") == 70  # but arithmetic takes "7" as 7
    assert at("B4") == 10  # an empty cell is 0
    assert at("B5") == 6.25 and at("B6") == 3.33 and at("B7") == "big"
    assert at("B9") == 5 and at("B10") == 35 and at("B11") == 10 and at("B12") == 1
    assert at("B13") == 0 and at("B14") == "10 units" and at("B15") == 7.5
    assert at("B16") == 3 and at("B17") == 4


def test_what_isnt_worked_out_is_said_not_guessed():
    at = calc(
        {
            "A1": 1,
            "A2": "x",
            "B1": "=VLOOKUP(A1,A1:A2,1,0)",
            "B2": "=A1/0",
            "B3": "=A1*A2",
            "B4": "=B4+1",
            "B5": "=TODAY()",
        }
    )
    for ref in ("B1", "B5", "B4"):
        with pytest.raises(Unknown):
            at(ref)
    for ref in ("B2", "B3"):
        with pytest.raises(CellError):
            at(ref)


def test_arithmetic_that_would_never_finish_is_refused(tmp_path):
    path, _, _, _ = sales(tmp_path, revenue_formula=False)
    for said in ("[Units]^9^9^9^9", "9**9**9**9*[Units]", "[Units]*99999999999999999999", "__import__('os')", "[Units]*" + "(1+" * 150 + "1" + ")" * 150):
        with pytest.raises(sheet_ask.AskError):
            sheet_ask.ask(path, {"op": "sum", "value": said})
