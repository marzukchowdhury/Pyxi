"""A week drawn as a planner, a budget that opens with what is left (agents/sheet_designs.py)."""

from __future__ import annotations

from pathlib import Path

import openpyxl
import pytest

from pyxi.agents import ledger, sheet_designs

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
BUDGET = [
    ["Category", "Type", "Amount ($)", "Notes"],
    ["Take-home pay", "Income", 4000, None],
    ["Rent", "Expense", 1500, None],
    ["Food", "Expense", 400, "about $100 a week"],
    ["Phone", "Expense", 50, None],
    ["Total expenses", None, "=SUM(C3:C5)", None],
    ["Left over", None, "=C2-C6", None],
]


def _book(folder: Path, name: str, rows: list[list]) -> ledger.Workbook:
    book = ledger.new_workbook(name, folder)
    ws = book.wb.create_sheet(name)  # beside the blank sheet a new workbook starts with
    for row in rows:
        ws.append(row)
    return book


def _week() -> list[list]:
    rows = [["Time", *DAYS]]
    for hour in range(5, 22):
        at = f"{(hour - 1) % 12 + 1}:00 {'AM' if hour < 12 else 'PM'}"
        work = "Work" if 9 <= hour < 17 else "Deep work" if hour in (7, 8) else None
        rows.append([at, *(work or ("Gym" if hour == 18 and d in (0, 2, 4) else "Free") for d in range(5)), "Free", "Free"])
    return [*rows, [None] * 8, ["Swap any block you like.", *[None] * 7]]


def test_a_week_is_drawn_as_blocks(tmp_path):
    out = _book(tmp_path, "My week", _week()).save()
    wb = openpyxl.load_workbook(out)
    assert wb.sheetnames == ["My week"]  # no empty sheet in front
    ws = wb.active
    said = [c.value for row in ws.iter_rows() for c in row if c.value]
    assert said[:2] == ["My week", "Swap any block you like."] and "Free" not in said
    # A block once a day, as long as it lasts, and the gym only on its days.
    assert (said.count("Work"), said.count("Deep work"), said.count("Gym")) == (5, 5, 3)
    assert max(m.max_row - m.min_row + 1 for m in ws.merged_cells.ranges if m.min_col > 1) == 8
    gym = [c for row in ws.iter_rows() for c in row if c.value == "Gym"]
    assert [c.column_letter for c in gym] == ["B", "D", "F"] and not ws.cell(gym[0].row, 3).fill.fill_type
    assert len({c.fill.fgColor.rgb for row in ws.iter_rows() for c in row if c.value in ("Work", "Deep work", "Gym")}) == 3
    # The empty hours before the first thing and after the last: one of each is kept.
    times = [ws.cell(r, 1).value for r in range(5, ws.max_row + 1)]
    assert times[0] == "6:00 AM" and times[-1] == "7:00 PM"


SECTIONS = [
    ["Household budget"], [], ["Income", "CA$", None], ["Monthly income", 4000, None], [],
    ["Category", "Amount (CA$)", "% of income"], ["Rent", 1500, "=B7/$B$4"], ["Food", 400, "=B8/$B$4"], ["Phone", 50, "=B9/$B$4"], [],
    ["Total expenses (CA$)", "=SUM(B7:B9)", "=B11/$B$4"], ["Money left over (CA$)", "=B4-B11", "=B12/$B$4"],
]  # fmt: skip


@pytest.mark.parametrize(("name", "rows", "title"), [("Monthly budget", BUDGET, "Monthly budget"), ("Money", SECTIONS, "Household budget")])
def test_a_budget_opens_with_what_is_left_however_it_was_laid_out(tmp_path, name, rows, title):
    out = _book(tmp_path, name, rows).save()
    ws = openpyxl.load_workbook(out, data_only=True).active
    assert [ws["A1"].value, ws["A5"].value, ws["B5"].value, ws["F5"].value] == [title, 4000, 1950, 2050]
    table = {ws.cell(r, 1).value: (ws.cell(r, 2).value, ws.cell(r, 3).value) for r in range(8, 17)}
    assert table["Rent"] == (1500, 0.375) and table["Total going out"][0] == 1950 and table["Left over"][0] == 2050
    assert openpyxl.load_workbook(out).active._charts and ws["B5"].number_format == "$#,##0"


def test_the_notes_in_a_budget_are_kept(tmp_path):
    ws = openpyxl.load_workbook(_book(tmp_path, "Monthly budget", BUDGET).save()).active
    assert next(ws.cell(r, 4).value for r in range(8, 17) if ws.cell(r, 1).value == "Food") == "about $100 a week"


def test_a_checklist_has_boxes_under_its_headings_and_counts_what_is_done(tmp_path):
    rows = [["Item", "Category", "Qty", "Packed (Yes/No)"], ["Shirts", "Clothes", 3, None], ["Laptop", "Tech", 1, "No"], ["Socks", "Clothes", 3, None], [None] * 4, ["Items packed", None, None, '=COUNTIF(D2:D4,"Yes")']]
    ws = openpyxl.load_workbook(_book(tmp_path, "Trip checklist", rows).save()).active
    col = [ws.cell(r, 1).value for r in range(4, 9)]
    assert col == ["Clothes", sheet_designs.BOX, sheet_designs.BOX, "Tech", sheet_designs.BOX]
    assert [ws.cell(r, 2).value for r in (5, 6, 8)] == ["Shirts", "Socks", "Laptop"]
    assert "of 3 packed" in ws["A2"].value and ws.conditional_formatting and len(ws.data_validations.dataValidation) == 1
    assert ws.max_row == 8


@pytest.mark.parametrize(
    ("name", "rows"),
    [
        ("Budget by month", [["Category", "Jan", "Feb"], ["Salary", 100, 100], ["Rent", 50, 50], ["Food", 20, 20], ["Bus", 5, 5], ["Left over", 25, 25]]),
        ("Price list", [["Item", "Price"], ["Lamp", 30], ["Desk", 120], ["Chair", 80], ["Total", 230]]),
        ("Budget with a sum of its own", [*BUDGET, ["Rent per week", None, "=C3/4", None]]),
        ("To do", [["Task", "Owner", "Done"], ["Call Ana", "Ben", "Yes"], ["Pay rent", "Cy", "No"], ["Post", "Ben", "No"]]),
        ("Shifts", [["Name", *DAYS], ["Ana", *["9-5"] * 7], ["Ben", *["off"] * 7], ["Cy", *["9-5"] * 7]]),
    ],
)
def test_anything_else_is_left_to_the_plain_look(tmp_path, name, rows):
    book = _book(tmp_path, name, rows)
    ws = book.wb.worksheets[-1]
    assert not sheet_designs.design(ws, 1, len(rows), name)
    assert book.wb.worksheets[-1] is ws
    assert [list(r) for r in ws.iter_rows(values_only=True)] == rows


def test_the_card_says_what_is_in_it(tmp_path):
    about = sheet_designs.about
    assert about(_book(tmp_path, "Monthly budget", BUDGET).save()) == (
        "$4,000 coming in, $1,950 going out, $2,050 left over. Change any amount and the rest follows."
    )
    assert about(_book(tmp_path, "My week", _week()).save()) == "Your week, Monday to Sunday: Deep work, Work, Gym."
    trip = [["Item", "Packed"], ["Laptop", None], ["Pens", None], ["Mug", None]]
    assert about(_book(tmp_path, "Trip", trip).save()) == "3 things to tick off."
    assert about(_book(tmp_path, "Prices", [["Item", "Price"], ["Lamp", 30], ["Desk", 120]]).save()) == "2 rows, with Item, Price."
    assert about(tmp_path / "nothing.xlsx") == ""


def test_a_checklist_with_its_own_count_on_top_is_drawn_all_the_same(tmp_path):
    rows = [
        ["Packing progress", '=COUNTIF(C5:C40,TRUE)&" of "&COUNTA(B5:B40)&" packed"'],
        ["Tick the Packed box as you pack each item. The count above updates automatically."], [],
        ["Category", "Item", "Packed", "Notes"], ["Clothes", "Shirts", False, None], ["Tech", "Laptop", False, None], ["Tech", "Charger", False, None],
    ]  # fmt: skip
    ws = openpyxl.load_workbook(_book(tmp_path, "Trip", rows).save()).active
    assert ws["A1"].value == "Trip" and "of 3 packed" in ws["A2"].value and ws["A5"].value == sheet_designs.BOX


def test_a_part_of_a_budget_is_not_its_name(tmp_path):
    rows = [["Income"], ["Take-home pay", 4200, None], [], ["Expenses"], ["Rent", 1450, None], ["Food", 450, None], ["Phone", 55, None]]
    ws = openpyxl.load_workbook(_book(tmp_path, "Monthly budget", rows).save(), data_only=True).active
    assert [ws["A1"].value, ws["A5"].value, ws["B5"].value] == ["Monthly budget", 4200, 1955]


def test_a_day_a_row_is_drawn_in_bands(tmp_path):
    meals = [["Day", "Breakfast", "Lunch", "Dinner"], *[[d, "Oats", "Soup", "Roast chicken with vegetables and rice"] for d in DAYS], [None] * 4, ["Double the soup on Monday."]]
    ws = openpyxl.load_workbook(_book(tmp_path, "Meal plan", meals).save()).active
    assert [ws["A1"].value, ws["A2"].value, ws["A4"].value, ws["A5"].value] == ["Meal plan", "Double the soup on Monday.", "Day", "Monday"]
    assert len({ws.cell(4, c).fill.fgColor.rgb for c in range(1, 5)}) == 4 and ws["D11"].value.startswith("Roast")


def test_a_day_a_row_of_figures_stays_a_table(tmp_path):
    book = _book(tmp_path, "Sales", [["Day", "Sales", "Note"], *[[d, 120, "ok"] for d in DAYS]])
    assert not sheet_designs.days_down(book.wb.worksheets[-1], 1, 8, "Sales")


def test_a_day_a_row_keeps_the_figure_that_comes_with_it(tmp_path):
    meals = [["Day", "Breakfast", "Lunch", "Dinner", "Calories"], *[[d, "Oats", "Soup", "Roast chicken", 1800 + i] for i, d in enumerate(DAYS)], ["Average", None, None, None, "=ROUND(AVERAGE(E2:E8),0)"]]
    ws = openpyxl.load_workbook(_book(tmp_path, "Meal plan", meals).save()).active
    assert [ws["A1"].value, ws["A3"].value, ws["E4"].value, ws["E10"].value] == ["Meal plan", "Day", 1800, 1806]
    assert ws["E11"].value == "=ROUND(AVERAGE(E4:E10),0)" and ws["E4"].number_format == "#,##0"
    # Added up over something else than those days, nothing moves.
    book = _book(tmp_path / "b", "Meals", [*meals[:-1], ["Total", None, None, None, "=SUM(E2:E5)"]])
    assert not sheet_designs.days_down(book.wb.worksheets[-1], 1, 9, "Meals")


def test_sheets_stand_in_the_order_the_file_names_them(tmp_path):
    wb = openpyxl.Workbook()
    wb.active.title = "Shopping List"
    wb.create_sheet("Notes"), wb.create_sheet("Meal Plan")
    sheet_designs.in_the_order_named(wb, "Weekly Meal Plan and Shopping List")
    assert wb.sheetnames == ["Meal Plan", "Shopping List", "Notes"] and wb.active.title == "Meal Plan"
    sheet_designs.in_the_order_named(wb, "Notes for the year")
    assert wb.sheetnames == ["Meal Plan", "Shopping List", "Notes"]


def _habits(days: int = 31) -> list[list]:
    end = openpyxl.utils.get_column_letter(days + 1)
    return [
        ["January 2027 Habit Tracker"], [], ["Habit", *range(1, days + 1), "Days done", "% done"],
        *[[h, *[None] * days, f'=COUNTIF(B{r}:{end}{r},"x")', f"=1/{days}"] for r, h in enumerate(("Read", "Walk", "Sleep by 11"), 4)],
        ["Total", *[f'=COUNTIF({openpyxl.utils.get_column_letter(c)}4:{openpyxl.utils.get_column_letter(c)}6,"x")' for c in range(2, days + 2)]],
    ]  # fmt: skip


def test_a_month_of_habits_is_boxes_to_tick_on_one_page(tmp_path):
    out = _book(tmp_path, "January 2027 Habit Tracker", _habits()).save()
    ws = openpyxl.load_workbook(out).active
    assert ws["A1"].value == "January 2027 Habit Tracker" and [ws.cell(5, c).value for c in (2, 32)] == [1, 31]
    assert [ws.cell(4, c).value for c in range(2, 9)] == list("FSSMTWT")  # 1 January 2027 is a Friday
    assert [ws.cell(r, 1).value for r in range(6, 13)] == ["Read", "Walk", "Sleep by 11", None, None, None, "Done that day"]  # three rows for their own
    assert ws["AG6"].value.startswith('=COUNTIF(B6:AF6,"') and ws["AH6"].value == "=AG6/31" and ws.page_setup.fitToWidth == 1
    assert sheet_designs.about(out) == "3 to tick off each day for 31 days: Read, Walk, Sleep by 11."


def test_a_month_with_marks_in_it_already_is_left_alone(tmp_path):
    rows = _habits()
    rows[3][5] = "x"
    book = _book(tmp_path, "Habits", rows)
    assert not sheet_designs.month(book.wb.worksheets[-1], 3, 7, "Habits")


def test_a_summary_that_only_repeats_the_tracker_goes(tmp_path):
    rows = _habits()[2:]
    book = _book(tmp_path, "February 2027 Habit Tracker", [])
    ws = book.wb.worksheets[-1]
    ws.title = "Tracker"
    for row in [["Habit", *range(1, 29), "Days done", "Completion %"], *[[r[0], *[None] * 28, "=COUNTA(B2:AC2)", "=AD2/28"] for r in rows[1:4]]]:
        ws.append(row)
    other = book.wb.create_sheet("Summary")
    for row in [["Habit", "Days done"], ["Read", "=Tracker!AD2"], ["Walk", "=Tracker!AD3"], ["Overall", "=SUM(B2:B3)"]]:
        other.append(row)
    wb = openpyxl.load_workbook(book.save())
    assert wb.sheetnames == ["Tracker"] and wb.active["A1"].value == "February 2027 Habit Tracker" and wb.active["B4"].value == "M"


def test_a_month_written_as_dates_with_its_figures_on_top(tmp_path):
    rows = [
        ["March 2027 Habit Tracker"], ["Total ticks", "=SUM(B7:AF9)"], ["Overall completion %", "=IFERROR(B2/(3*31),0)"], [],
        ["Habit", *[f"=DATE(2027,3,{d})" for d in range(1, 32)], "Days done", "Progress %"],
        ["Weekday", *[f'=TEXT({openpyxl.utils.get_column_letter(c)}5,"ddd")' for c in range(2, 33)]],
        *[[h, *[None] * 31, f"=SUM(B{r}:AF{r})", f"=AG{r}/31"] for r, h in enumerate(("Read", "Walk", "Journal"), 7)],
        ["Habits ticked per day", *["=SUM(B7:B9)"] * 31],
    ]  # fmt: skip
    ws = openpyxl.load_workbook(_book(tmp_path, "Tracker", rows).save()).active
    assert ws["A1"].value == "March 2027 Habit Tracker" and ws["B4"].value == "M"  # 1 March 2027 is a Monday
    assert [ws.cell(r, 1).value for r in range(6, 10)] == ["Read", "Walk", "Journal", None] and ws["A12"].value == "Done that day"


def test_rows_left_for_their_own_habits_stay(tmp_path):
    rows = [["Habit", *[f"{d} M" for d in range(1, 31)], "Done", "Percent of month"], ["Walk", *[None] * 30, "=COUNTIF(B2:AE2,1)", "=AF2/30"], [None] * 31 + ["=COUNTIF(B3:AE3,1)", "=AF3/30"]]
    out = _book(tmp_path, "April Habit Tracker", rows).save()
    ws = openpyxl.load_workbook(out).active
    assert ws["A6"].value == "Walk" and ws["A7"].value is None and ws["AF7"].number_format == "0;;" and ws["A12"].value == "Done that day"
    assert sheet_designs.about(out) == "1 to tick off each day for 30 days: Walk."


def test_a_month_that_runs_a_day_too_far_is_put_right(tmp_path):
    col = openpyxl.utils.get_column_letter
    head = ["Habit", "=DATE(2027,5,1)", *[f"={col(c)}1+1" for c in range(2, 33)], "Days done"]  # 32 days: 1 June is in May
    rows = [head, *[[h, *[None] * 32, f"=COUNTIF(B{r}:AG{r},1)"] for r, h in enumerate(("Walk", "Read", "Meditate"), 2)], ["Daily completions", *[f"=SUM({col(c)}2:{col(c)}4)" for c in range(2, 35)]]]
    ws = openpyxl.load_workbook(_book(tmp_path, "May 2027 Habit Tracker", rows).save()).active
    assert [ws.cell(5, c).value for c in (2, 32, 33)] == [1, 31, "Days"] and ws["B4"].value == "S"  # 1 May 2027 is a Saturday


def test_an_empty_tab_with_a_name_of_its_own_stays(tmp_path):
    book = _book(tmp_path, "Prices", [["Item", "Price"], ["Tea", 3], ["Cake", 4]])
    book.wb.create_sheet("Tax")
    assert openpyxl.load_workbook(book.save()).sheetnames == ["Prices", "Tax"]


def test_a_month_with_its_days_down_the_side_is_the_same_page(tmp_path):
    days = [["Day", "Exercise", "Read 20 min", "Meditate"], *[[f"{['Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun', 'Mon'][(d - 1) % 7]} {d} Jun 2027", None, None, None] for d in range(1, 31)]]
    days += [["Completed days", *[f"=COUNTIF({c}2:{c}31,1)" for c in "BCD"]], ["Completion %", "=B32/30", "=C32/30", "=D32/30"]]
    ws = openpyxl.load_workbook(_book(tmp_path, "June Habit Tracker", days).save()).active
    assert [ws.cell(5, c).value for c in (2, 31, 32)] == [1, 30, "Days"] and ws["B4"].value == "T"
    assert [ws.cell(r, 1).value for r in (6, 7, 8)] == ["Exercise", "Read 20 min", "Meditate"]


def test_figures_kept_by_the_day_stay_a_table(tmp_path):
    rows = [["Day", "Weight", "Hours slept"], *[[f"{d} Jun 2027", None, None] for d in range(1, 31)]]
    book = _book(tmp_path, "June health tracker habits", rows)
    assert not sheet_designs.month(book.wb.worksheets[-1], 1, 31, "June health tracker habits")


def test_chores_with_a_day_are_under_their_day(tmp_path):
    rows = [["Day", "Room", "Task", "Done"], ["Tuesday", "Kitchen", "Bins", None], ["Monday", "Kitchen", "Counters", None], ["Monday", "Bath", "Sink", None], ["Sunday", "All", "Tidy", None]]
    ws = openpyxl.load_workbook(_book(tmp_path, "Cleaning", rows).save()).active
    assert [ws.cell(r, 1).value for r in (4, 7, 9)] == ["Monday", "Tuesday", "Sunday"]
    assert [ws.cell(5, c).value for c in (2, 3)] == ["Kitchen", "Counters"] or [ws.cell(5, c).value for c in (2, 3)] == ["Counters", "Kitchen"]
