"""A day of someone who works from home (24 December): an export cleaned and added up, notes made
into a document, two versions of a contract, an answer to an unhappy client, and their PC looked
over when something is wrong with it. Each of these went wrong live once."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, time
from pathlib import Path
from types import SimpleNamespace

import pytest

from pyxi import recent
from pyxi.agents import draft_copy, jobs, ledger, ledger_summary, sheet_calc, sheet_clean
from pyxi.companion import answers, pc_check, toolgroups
from pyxi.docs import makes_new

HEAD = ["Order", "Date", "Region", "Product", "Units", "Price", "Status"]
ROWS = [
    ["A-1", "03/12/2026", "West ", "Desk lamp", 2, "$30.00", "paid"],
    ["A-2", "2026-12-05", "west", "Desk Lamp", "1", "$30.00", "Paid"],
    [None, None, None, None, None, None, None],
    ["A-3", "15/12/2026", "East", "Chair", 1, "$1,120.50", "Paid"],
    ["A-3", "15/12/2026", "East", "Chair", 1, "$1,120.50", "Paid"],
    ["A-1023", "20/11/2026", "East", "Chair", 3, "$100.00", "Refunded"],
]


# ---------------------------------------------------------------- cleaning
def test_an_export_is_cleaned_without_losing_an_order():
    got = sheet_clean.clean(HEAD, ROWS)
    assert (got.blank, got.repeats, got.kept) == (1, 1, 4)
    kept = [r for i, r in enumerate(got.rows) if i not in got.gone]
    assert [r[0] for r in kept] == ["A-1", "A-2", "A-3", "A-1023"]  # a code is never "spelled one way"
    assert len({r[2] for r in kept[:2]}) == len({r[3] for r in kept[:2]}) == 1
    assert kept[2][5] == 1120.5 and kept[1][4] == 1


def test_the_columns_own_dates_beat_the_order_it_was_told():
    got = sheet_clean.clean(HEAD, ROWS, dates="month first")  # 15/12 can only be day first
    first = got.rows[0][1]
    assert (first.year, first.month, first.day) == (2026, 12, 3)


def test_the_order_it_was_told_settles_what_the_column_cannot():
    rows = [["03/04/2026"], ["05/06/2026"]]
    day = sheet_clean.clean(["Date"], rows, dates="day first").rows[0][0]
    month = sheet_clean.clean(["Date"], rows, dates="month first").rows[0][0]
    assert (day.month, month.month) == (4, 3)


def test_a_sumifs_over_a_product_is_written_so_it_works():
    said = sheet_clean.sound('=SUMIFS(F2:F9*G2:G9, D2:D9, "West")')
    assert said.startswith("=SUMPRODUCT(") and "SUMIFS" not in said
    fine = '=SUMIFS(F2:F9,D2:D9,"West")'
    assert sheet_clean.sound(fine) == fine
    assert sheet_clean.sound_edit({"rows": [["a", fine]]}) == {"rows": [["a", fine]]}


@pytest.fixture
def orders(tmp_path) -> Path:
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.title = "Orders"
    for row in [HEAD, *ROWS]:
        wb.active.append(row)
    wb.save(tmp_path / "orders.xlsx")
    return tmp_path / "orders.xlsx"


def _shown(book, sheet: str) -> dict[str, object]:
    calc, ws = sheet_calc.Calc(book.wb), book.wb[sheet]
    return {str(ws.cell(r, 1).value).strip(): calc.value(ws, r, 2) for r in range(1, ws.max_row + 1) if isinstance(ws.cell(r, 2).value, str) and ws.cell(r, 2).value.startswith("=")}


def test_a_summary_adds_up_and_follows_the_data(orders):
    book = ledger.open_local(orders)
    assert "2 rows" not in book.apply({"op": "clean_table"}) and book.cleaned
    book.apply({"op": "summary", "name": "Summary", "by": ["Region", "Product"], "value": "Units * Price", "called": "Paid sales", "where": {"Status": "Paid"}})
    assert book.wb.sheetnames == ["Orders", "Summary"] and not book.broken()
    data = ledger_summary.Data("Orders", 1, 5, HEAD, [[c.value for c in r] for r in book.wb["Orders"].iter_rows(2, 5)], ["General"] * 7)
    shown = _shown(book, "Summary")
    assert (shown["West"], shown["East"]) == (90, 1120.5)
    plan = ledger_summary.read(data, {"by": "Region", "value": "Units * Price", "where": {"Status": "Paid"}})
    assert plan.groups(plan.by[0]) == [("East", 1120.5), ("West", 90.0)]
    book.apply({"op": "summary", "name": "Units", "sheet": "Orders", "by": "Region", "value": "Units"})
    assert {k: v for k, v in _shown(book, "Units").items() if k in ("West", "East")} == {"West": 3, "East": 4}
    ws = book.wb["Summary"]
    assert ws._charts and "Summary" in book.own_look
    saved = book.save()
    from openpyxl import load_workbook

    again = load_workbook(saved)
    assert any("SUMPRODUCT" in str(c.value) for row in again["Summary"].iter_rows() for c in row)


@pytest.mark.parametrize(
    ("op", "says"),
    [
        ({"by": "Region", "value": "Price", "where": {"Status": "Lost"}}, "No row fits"),
        ({"by": "Area", "value": "Price"}, "There's no column"),
        ({"value": "Price"}, "needs by"),
        ({"by": {"column": "Region", "every": "month"}, "value": "Price"}, "real dates"),
        ({"by": "Region", "value": "Product"}, "words where numbers"),
    ],
)
def test_a_summary_that_cannot_be_right_says_why(op, says):
    rows = [["A", datetime(2026, 12, 1), "West", "Lamp", 1, 5.0, "Paid"], ["B", datetime(2026, 11, 1), "East", "Lamp", 1, 7.0, "Paid"]]
    data = ledger_summary.Data("Orders", 1, 3, HEAD, rows, ["General"] * 7)
    with pytest.raises(ledger_summary.NoSummary, match=says):
        ledger_summary.read(data, op)


def test_a_summary_by_month_and_of_two_figures():
    rows = [["A", datetime(2026, 12, 9), "West", "Lamp", 2, 5.0, "Paid"], ["B", datetime(2026, 11, 1), "East", "Lamp", 1, 7.0, "Paid"], ["C", datetime(2026, 12, 1), "East", "Lamp", 4, 1.0, "Paid"]]
    data = ledger_summary.Data("Orders", 1, 4, HEAD, rows, ["General"] * 7)
    plan = ledger_summary.read(data, {"by": "Date", "value": ["Units", "Units x Price"]})
    assert plan.by[0].every == "month" and len(plan.measures) == 2
    assert [v for _, v in plan.groups(plan.by[0])] == [1, 6]
    assert "EDATE" in plan.of_group(plan.by[0], "A9") and "SUMPRODUCT" in plan.of_group(plan.by[0], "A9", 1)


def test_a_second_table_under_the_first_is_not_part_of_it():
    from openpyxl import Workbook

    ws = Workbook().active
    for row in [["Region", "Sales"], ["West", 1], ["East", 2], [], ["Product", "Sales"], ["Lamp", 3], ["Chair", 4]]:
        ws.append(row)
    ws.insert_rows(4) if ws.cell(4, 1).value else None
    assert ledger._table_end(ws, 1, ws.max_row) == 3
    gap = Workbook().active
    for r, row in enumerate([["Region", "Sales"], ["West", 1], None, ["East", 2], ["North", 3]], 1):
        for c, v in enumerate(row or [], 1):
            gap.cell(r, c, v)
    assert ledger._table_end(gap, 1, 5) == 5  # a hole in the data ends nothing


def test_hours_worked_come_out_as_hours(tmp_path):
    from openpyxl import Workbook

    wb = Workbook()
    for row in [["Day", "Start", "End"], [date(2026, 12, 1), time(8, 30), time(17, 15)], [date(2026, 12, 2), "09:00", "12:20"]]:
        wb.active.append(row)
    wb.save(tmp_path / "t.xlsx")
    book = ledger.open_local(tmp_path / "t.xlsx")
    book.apply({"op": "add_column", "header": "Hours", "formula": "=(C{r}-B{r})/(1/24)"})
    ws, calc = book.wb.active, sheet_calc.Calc(book.wb)
    assert calc.value(ws, 2, 4) == pytest.approx(8.75) and calc.value(ws, 3, 4) == pytest.approx(10 / 3)
    assert ws.cell(3, 4).number_format == "#,##0.00"
    book.sign = "$"
    book.apply({"op": "add_column", "header": "Amount owed", "formula": "=D{r}*65"})
    book.apply({"op": "add_column", "header": "Billable hours", "formula": "=D{r}*1"})
    assert ws.cell(3, 5).number_format == "$#,##0.00" and "$" not in ws.cell(3, 6).number_format
    assert book.grown


def test_a_plain_sheet_is_dressed_and_a_styled_one_is_left_alone(orders):
    from openpyxl import load_workbook
    from openpyxl.styles import PatternFill

    assert ledger.open_local(orders).undressed
    wb = load_workbook(orders)
    wb.active["A3"].fill = PatternFill("solid", fgColor="FFEEAA")
    wb.save(orders)
    book = ledger.open_local(orders)
    assert not book.undressed and not book.dress()


def test_a_formula_that_comes_to_an_error_is_caught(orders):
    book = ledger.open_local(orders)
    book.apply({"op": "set_cells", "cells": {"I2": "=1/0", "I3": "=1+1"}})
    assert [(b[1], b[3]) for b in book.broken()] == [("I2", "#DIV/0!")]


# ---------------------------------------------------------------- documents
@pytest.mark.parametrize("task", ["turn my meeting notes into an action list, as a Word document", "make a one page summary document from this policy"])
def test_a_new_piece_made_from_a_file(task):
    assert makes_new(task)


@pytest.mark.parametrize("task", ["fix the spelling in my essay", "make this policy sound friendlier"])
def test_a_change_to_a_file_is_not_a_new_piece(task):
    assert not makes_new(task)


def _docx(path: Path, lines: list[str]) -> Path:
    from docx import Document

    d = Document()
    for line in lines:
        d.add_paragraph(line)
    d.save(path)
    return path


CLAUSES = [f"{n}. The supplier shall provide item {n} of the services within the agreed time." for n in range(1, 9)]


def test_two_versions_and_two_different_offers(tmp_path):
    old = _docx(tmp_path / "contract v1.docx", [*CLAUSES, "Payment is due in 14 days."])
    new = _docx(tmp_path / "contract v2.docx", [*CLAUSES, "Payment is due in 60 days."])
    other = _docx(tmp_path / "quote.docx", ["Hello Sam, we can paint the office for $900 in one weekend.", "Two coats, our own ladders, paint not included."])
    assert jobs._two_versions(old, new) and not jobs._two_versions(old, other)
    assert not jobs._two_versions(old, tmp_path / "gone.docx")
    assert jobs._oldest_first([new, old], "compare them") == [old, new]
    a, b = _docx(tmp_path / "lease final.docx", ["x"]), _docx(tmp_path / "lease draft.docx", ["x"])
    assert jobs._oldest_first([a, b], "") == [b, a]
    c, d = _docx(tmp_path / "march.docx", ["x"]), _docx(tmp_path / "april.docx", ["x"])
    assert jobs._oldest_first([d, c], "what changed from march.docx to april.docx") == [c, d]


@pytest.mark.parametrize("task", ["compare the two quotes", "what changed between these", "what's the difference between them", "which quote is cheaper"])
def test_a_comparison_is_heard(task):
    assert jobs._COMPARES.search(task)


@pytest.mark.parametrize(
    "text",
    [
        "I can't do this comparison yet: the request names two files but I can only see the text of v1.",
        "I cannot see any attached file. Please upload it.",
        "I'm sorry, but I don't have access to the document.",
    ],
)
def test_a_refusal_is_never_saved_as_the_document(text):
    assert jobs.refusal(text)


@pytest.mark.parametrize(
    "text",
    ["", "Hi Tom,\n\nI'm sorry the newsletter went out late.", "I can't attend the meeting on Friday. Please send the documents.", "I can't send the document until Friday.", "Sorry, I can't make Friday.", "I can't see the document " + "x" * 2000],
)
def test_a_letter_that_says_no_is_still_a_letter(text):
    assert not jobs.refusal(text)


def test_their_copy_goes_beside_the_file_it_was_made_from(tmp_path):
    made = tmp_path / "for you" / "list.docx"
    made.parent.mkdir()
    made.write_text("x")
    theirs = tmp_path / "work"
    theirs.mkdir()
    assert draft_copy.put_where_asked([str(made)], "an action list", beside=str(theirs)) == [str(theirs / "list.docx")]


# ---------------------------------------------------------------- their own money
def test_money_they_named_themselves_stays_as_they_wrote_it():
    brain = SimpleNamespace(_user_text="I charge $65 an hour, what am I owed", _opened_urls=[], _shops_read=[])
    assert answers._their_own_amounts(brain, "delegate", {}, "Work out the pay at $65 an hour")
    brain._calls = [{"tool": "find_products"}]
    assert not answers._their_own_amounts(brain, "delegate", {}, "Compare the $89 headset with the $65 one")
    brain._calls = []
    shopper = SimpleNamespace(_user_text="put those headsets under $80 in a sheet", _opened_urls=[], _shops_read=[])
    assert not answers._their_own_amounts(shopper, "delegate", {}, "Headsets: CA$48.95, CA$72.10")
    assert answers._their_own_amounts(brain, "edit_document", {"files": ["orders.csv"]}, "add a summary")


# ---------------------------------------------------------------- the PC
GB = pc_check.GB


def test_each_finding_is_judged():
    assert pc_check.judge_memory(60 * GB, 64 * GB, [("Chrome", 9 * GB)]).state == "bad"
    assert pc_check.judge_memory(6.5 * GB, 8 * GB, []).state == "look"  # little memory runs out sooner
    assert pc_check.judge_memory(30 * GB, 64 * GB, []).state == "good"
    assert pc_check.judge_cpu(95, [("Teams", 60)]).state == "bad"
    assert pc_check.judge_space("C", 4 * GB, 500 * GB, True).state == "bad"
    full = pc_check.judge_space("C", 75 * GB, 465 * GB, True)
    assert full.state == "good" and full.fill == 84
    assert pc_check.judge_uptime(9 * 86400).state == "look"
    assert pc_check.judge_ping("Internet", [], 5).state == "bad"
    assert pc_check.judge_ping("Internet", [12, 14, 13, 12], 5).state == "look"
    assert pc_check.judge_wifi(30, "5 GHz").state == "bad"
    assert pc_check.judge_battery(80, True, 20, 60)[1].state == "bad"
    assert pc_check.judge_startup(["a"] * 12, 0).state == "look"


def test_no_sound_says_which_of_the_reasons_it_is():
    speaker = {"name": "Headset", "muted": False, "level": 70}
    assert pc_check.judge_sound({"out": None}, "running")[0].state == "bad"
    muted = pc_check.judge_sound({"out": {**speaker, "muted": True}}, "running")
    assert muted[0].value == "muted" and muted[0].state == "bad"
    calls = pc_check.judge_sound({"out": speaker, "out_calls": {**speaker, "name": "Controller"}}, "running")
    assert [r.label for r in calls if r.state == "look"] == ["Calls play through"]


def test_the_card_puts_the_trouble_first_and_storage_leads_with_room():
    rows = [pc_check.Row("Fine", "yes"), pc_check.Row("Drive C", "74.9 GB free of 465 GB", "good"), pc_check.Row("Memory", "95%", "bad")]
    card = pc_check.card_of(["slow"], rows)
    assert card["check"]["rows"][0]["label"] == "Memory" and card["check"]["verdict"] == "1 thing to look at"
    assert pc_check.card_of(["storage"], rows[:2])["check"]["verdict"] == "74.9 GB free"
    assert pc_check.card_of(["sound"], rows[:1], unknown=1)["check"]["verdict"] == "Nothing wrong found"
    said = pc_check.told(["slow"], rows, 2)
    assert said.index("LIKELY TROUBLE") < said.index("Fine") and "2 of the checks gave no answer" in said


def test_a_check_that_fails_never_costs_the_others(monkeypatch):
    def breaks():
        raise OSError("Windows won't say")

    monkeypatch.setattr(pc_check, "AREAS", {"slow": ("Speed", (breaks, lambda: [pc_check.Row("Memory", "40%")]))})
    rows, unknown = asyncio.run(pc_check.look(["slow"]))
    assert [r.label for r in rows] == ["Memory"] and unknown == 1


def test_every_area_has_a_guide_and_every_probe_only_looks():
    assert set(pc_check.AREAS) == set(pc_check.GUIDES)
    code = Path(pc_check.__file__).read_text(encoding="utf-8").split("\nGUIDES", 1)[0]  # the guides name fixes to offer
    for verb in ("Set-", "Remove-Item", "Stop-Process", "Stop-Service", "Restart-Service", "SetValueEx", "DeleteKey", ".kill(", ".terminate(", "unlink("):
        assert verb not in code, verb


def test_check_pc_shows_its_card_and_is_kept_to_come_back_to(monkeypatch):
    sent = []

    async def emit(event, **data):
        sent.append((event, data))

    async def look(areas):
        return [pc_check.Row("Volume", "muted", "bad")], 0

    monkeypatch.setattr(pc_check, "look", look)
    monkeypatch.setattr(pc_check.sys, "platform", "win32")
    brain = SimpleNamespace(hub=SimpleNamespace(emit=emit))
    said = asyncio.run(pc_check.handle(brain, "check_pc", {"areas": "Sound"}))
    assert "Volume: muted" in said and sent[0][0] == "products"
    line = recent.entry(*sent[0])
    assert line and line["note"] == "1 thing to look at"
    assert asyncio.run(pc_check.handle(brain, "open_app", {})) is None


@pytest.mark.parametrize("words", ["my laptop is so slow", "there's no sound in my calls", "the printer won't print", "wifi keeps dropping", "I got a blue screen"])
def test_words_about_the_pc_bring_what_mends_it(words):
    assert "support" in toolgroups.wanted(words)


# ---------------------------------------------------------------- left half done
def test_a_table_left_without_its_figures_is_noticed_and_replaced(orders):
    book = ledger.open_local(orders)
    book.apply({"op": "clean_table"})
    book.apply({"op": "add_sheet", "name": "Summary", "rows": [["Paid sales by region"], ["Region", "Paid sales"], ["East", "=SUM(1,2)*0"], ["West"], ["Total"], [], ["Product", "Paid sales"], ["Chair"], ["Lamp"], ["Total"]]})
    [(sheet, cells)] = book.unfinished()
    assert sheet == "Summary" and {"B4", "B5", "B8", "B10"} <= set(cells)
    book.apply({"op": "summary", "name": "Summary", "sheet": "Orders", "by": "Region", "value": "Units"})
    assert book.wb.sheetnames == ["Orders", "Summary"] and not book.unfinished()


def test_their_own_gaps_are_not_called_unfinished(orders):
    book = ledger.open_local(orders)  # its blank row and all
    book.apply({"op": "add_sheet", "name": "Notes", "rows": [["Who", "Note"], ["Ana", "calls back"], ["Ben", None], ["Cy", "away"]]})
    assert book.unfinished() == []


@pytest.mark.parametrize(("task", "said"), [("totals by region and a chart", True), ("totals by region, no chart", False), ("fix the chart", False), ("total it", False)])
def test_a_chart_that_was_asked_for_and_never_drawn(orders, task, said):
    if task == "fix the chart":
        task = "make the bars blue on the chart"
    assert bool(ledger.no_chart_yet(task, [ledger.open_local(orders)], [])) is said


def test_a_job_that_stopped_half_way_is_finished_in_the_second_pass(orders, tmp_path):
    import json

    asked = []

    async def ask(system, prompt):
        asked.append(prompt)
        if len(asked) == 1:
            return json.dumps({"edits": [{"op": "clean_table"}, {"op": "add_sheet", "name": "Summary", "rows": [["Region", "Paid"], ["East", "=0"], ["West"], ["Total"]]}], "summary": "ok"}), 0.0
        return json.dumps({"edits": [{"op": "summary", "name": "Summary", "sheet": "Orders", "by": "Region", "value": "Units * Price", "where": {"Status": "Paid"}}]}), 0.0

    got = asyncio.run(ledger.run_ledger("clean it, then paid sales by region and a chart", files=[str(orders)], ask=ask))
    assert len(asked) == 2 and "without its figures" in asked[1] and "there is none yet" in asked[1]
    from openpyxl import load_workbook

    wb = load_workbook(got.outputs[0])
    assert wb.sheetnames == ["Orders", "Summary"] and wb["Summary"]._charts and not got.problems


def test_hours_by_week_at_a_rate():
    head = ["Date", "Client", "Hours"]
    rows = [[datetime(2026, 12, 1), "A", 8.5], [datetime(2026, 12, 4), "B", 2], [datetime(2026, 12, 7), "A", 4]]
    data = ledger_summary.Data("Time", 1, 4, head, rows, ["General"] * 3)
    plan = ledger_summary.read(data, {"by": {"column": "Date", "every": "week"}, "value": ["Hours", "Hours * $65"], "called": ["Hours", "Owed"]})
    assert plan.groups(plan.by[0]) == [(date(2026, 11, 30), 10.5), (date(2026, 12, 7), 4)]
    assert plan.of_group(plan.by[0], "A9", 1).endswith("*65") and "+7" in plan.of_group(plan.by[0], "A9")
    assert ledger_summary._money(plan, 1) == "$#,##0.00"
    with pytest.raises(ledger_summary.NoSummary, match="names no column"):
        ledger_summary.read(data, {"by": "Client", "value": "65"})


# ---------------------------------------------------------------- a message ready to send
def test_a_note_to_them_never_goes_out_inside_the_message():
    from pyxi.companion import claims

    brain = SimpleNamespace(_turn_id="t1", _user_text="write my reply")
    text = "Hi Tom,\n\nI'm sorry. On the $140: [decision for Sam: how to handle it]\n\nSam"
    assert "decision for Sam" in claims.note_inside(brain, text)
    assert claims.note_inside(brain, text) == ""  # once a turn: never a loop
    brain._turn_id = "t2"
    assert claims.note_inside(brain, "Hi Tom,\n\nSee [the page](https://example.com).\n\nSam") == ""
    assert claims.note_inside(brain, "- [x] done\n- [ ] not done") == ""
    brain._user_text = "write me a template I can reuse"
    assert claims.note_inside(brain, text) == ""


# ---------------------------------------------------------------- notes into a new file
@pytest.mark.parametrize(("words", "who"), [("turn notes.txt into an action list as a word doc", "quill"), ("make slides from notes.txt", "ledger")])
def test_notes_are_made_into_a_new_file_by_the_one_who_can(tmp_path, monkeypatch, words, who):
    from pyxi.companion import filework

    notes = tmp_path / "notes.txt"
    notes.write_text("Ana calls the gym by Friday.", encoding="utf-8")
    started = []

    async def start(agent, task, **kw):
        started.append((agent, kw))
        return SimpleNamespace(id="job_1", agent_name=agent.title())

    async def nothing(*a, **k):
        return None

    monkeypatch.setattr(filework, "_open_when_done", nothing)
    brain = SimpleNamespace(jobs=SimpleNamespace(start=start), _user_text=words, _turn_id="t", _tool_names=[], _spawn=lambda c: c.close(), _opened_urls=[], _shops_read=[])
    said = asyncio.run(filework.handle(brain, "edit_document", {"task": words, "files": [str(notes)]}))
    assert started and started[0][0] == who, said
    assert started[0][1]["files"] == [str(notes)]


# ---------------------------------------------------------------- the files a job names
def test_the_files_a_request_names_go_with_the_job(tmp_path, monkeypatch):
    from pyxi import tidy
    from pyxi.companion import named_files

    work = tmp_path / "Desktop" / "client work"
    work.mkdir(parents=True)
    for name in ("quote A.docx", "quote B.docx", "plan.pdf"):
        (work / name).write_bytes(b"x")
    monkeypatch.setattr(tidy, "known_folder", lambda k: tmp_path / "Desktop" if k == "desktop" else None)
    brain = SimpleNamespace(settings=SimpleNamespace(data_dir=tmp_path), jobs=None)
    got = named_files.find(brain, r"compare 'quote A.docx' and 'quote B.docx' in Desktop\client work, which is better?")
    assert [Path(g).name for g in got] == ["quote A.docx", "quote B.docx"]
    assert named_files.find(brain, "tidy up plan.pdf please") == []  # not where it was looked for: asked about
    assert named_files.find(brain, f"read {work / 'plan.pdf'} now") == [str(work / "plan.pdf")]
    assert named_files.find(brain, "write about Next.js and v2.0") == []


@pytest.mark.parametrize("words", ["put my receipts into an expenses spreadsheet with totals", "make me a spreadsheet of these", "turn this into an Excel file", "create a new budget workbook"])
def test_a_spreadsheet_is_what_they_want(words):
    from pyxi.companion import filework

    assert filework.wants_sheet(words)


@pytest.mark.parametrize("words", ["write a report from my spreadsheet", "summarise the spreadsheet as a Word doc", "make a summary of this Excel file"])
def test_a_spreadsheet_is_only_what_it_is_about(words):
    from pyxi.companion import filework

    assert not filework.wants_sheet(words)


def test_notes_become_a_spreadsheet_beside_them(tmp_path, monkeypatch):
    from pyxi.companion import filework

    notes = tmp_path / "receipts december.txt"
    notes.write_text("Dec 2 Staples 48.60", encoding="utf-8")
    started = []

    async def start(agent, task, **kw):
        started.append((agent, kw))
        return SimpleNamespace(id="job_1", agent_name=agent.title())

    async def nothing(*a, **k):
        return None

    monkeypatch.setattr(filework, "_open_when_done", nothing)
    words = "put receipts december.txt into an expenses spreadsheet with categories and totals"
    brain = SimpleNamespace(jobs=SimpleNamespace(start=start), _user_text=words, _turn_id="t", _spawn=lambda c: c.close(), _opened_urls=[], _shops_read=[])
    said = asyncio.run(filework.handle(brain, "edit_document", {"task": words, "files": [str(notes)]}))
    assert started, said
    agent, kw = started[0]
    assert agent == "ledger" and kw["files"] == [str(notes)] and kw["params"]["new_dir"] == str(tmp_path)
    assert kw["params"]["new"][0]["title"] == "Expenses (receipts december)"


def test_what_a_writer_said_about_saving_is_not_part_of_the_letter():
    from pyxi.agents.draft_copy import the_piece

    text = 'I can\'t save or create the file from here, but the email text is below, ready to paste into a new file named "reply.txt".\n\nHi Tom,\n\nThank you for telling us. I am sorry about the newsletter this morning.\n\nSam'
    assert the_piece(text).startswith("Hi Tom")
    letter = "I can't open the shop on Friday.\n\nPlease tell the others, and thank you for covering for me last week as well. Sam"
    assert the_piece(letter) == letter


def test_a_reply_is_written_by_pyxi_whatever_file_it_answers():
    from pyxi.companion.brain import short_letter

    assert short_letter(r"read 'angry client email.txt' in Desktop\work files and write my reply")
    assert not short_letter("write the answer key for this quiz")


def test_what_their_amounts_come_to_is_in_their_money_too(monkeypatch):
    monkeypatch.setattr(answers, "country", lambda: "ca")
    brain = SimpleNamespace(_user_text="an invoice for 6 hours at $65 and a $210 setup", _opened_urls=[], _shops_read=[], _calls=[])
    assert answers.as_they_wrote(brain, "That comes to CA$600.") == "That comes to $600."
    assert "CA$" not in answers.in_their_money(brain, "edit_document", {"task": "Invoice: 6 x CA$65 = CA$390"})["task"]
    brain._calls = [{"tool": "web_search"}]
    assert answers.as_they_wrote(brain, "It is CA$89 there.") == "It is CA$89 there."


# ---------------------------------------------------------------- invoices, and slides from rows
def test_an_invoice_is_one_designed_page_that_adds_up(tmp_path):
    book = ledger.new_workbook("Invoice", tmp_path)
    said = book.apply({"op": "invoice", "from": ["Sam Lee Design", "sam@example.com"], "to": "Maple & Finch", "date": "24 December 2026", "due": "7 January 2027", "items": [{"what": "Design", "qty": 6, "unit": "hours", "rate": "$65"}, {"what": "Newsletter setup", "rate": 210}], "tax": {"name": "HST", "rate": 13}})
    assert "$678.00" in said and not book.broken()
    ws, calc = book.wb.active, sheet_calc.Calc(book.wb)
    last = max(r for (r, c), cell in ws._cells.items() if c == 4 and cell.value)
    assert ws.cell(last, 3).value == "Total due" and calc.value(ws, last, 4) == 678
    assert ws.print_area.replace("$", "").endswith(f"D{last}")
    with pytest.raises(ledger.LedgerError, match="needs items"):
        book.apply({"op": "invoice", "to": "Ana"})


def test_every_column_is_on_the_printed_page():
    from openpyxl import Workbook

    from pyxi.agents.sheet_looks import dress_sheet

    ws = Workbook().active
    for row in [["Billed to", "Maple & Finch"], ["Date", "24 December"], [None], ["What", "Qty", "Rate", "Amount"], ["Design", 6, 65, 390]]:
        ws.append(row)
    dress_sheet(ws, 1, 2)
    assert ws.print_area.replace("$", "").endswith("A1:D5")


def test_a_spreadsheet_says_what_its_rows_come_to():
    from pyxi.agents import sheet_facts

    head = ["Order ID", "Date", "Region", "Qty", "Unit price", "Status"]
    rows = [[f"A-{n}", datetime(2026, 10 + n % 2, 3), "West" if n % 3 else "East", 2, 50, "Paid" if n % 2 else "Unpaid"] for n in range(12)]
    made = {name: (h, lines) for name, h, lines in sheet_facts.split(head, rows)}
    assert made["Amount by region"] == (["Region", "Count", "Amount", "Paid only"], [["West", 8, 800, 400], ["East", 4, 400, 200]])
    assert [r[0] for r in made["Amount by date" if "Amount by date" in made else "Amount by month"][1]] == ["Oct 2026", "Nov 2026"]
    assert sheet_facts.not_added("Unit price") and sheet_facts.not_added("Order ID") and not sheet_facts.not_added("Total price")
    assert sheet_facts.split(head, rows[:3]) == []


# ---------------------------------------------------------------- hours, and figures of their own


@pytest.fixture
def timesheet(tmp_path) -> Path:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append(["Date", "Start", "End", "Break (min)"])
    ws.append([date(2026, 12, 3), "09:00", "17:00", 30])
    ws.append([date(2026, 12, 4), time(8, 30), time(17, 0), 60])
    ws.append([date(2026, 12, 8), "9:15 am", "5:30 pm", 45])
    path = tmp_path / "timesheet.xlsx"
    wb.save(path)
    return path


@pytest.mark.parametrize("sum_", ["[End]-[Start]-[Break (min)]/60", "([End]-[Start])*24-[Break (min)]/60"])
def test_hours_worked_are_added_up_by_week_at_their_rate(timesheet, sum_):
    from pyxi.agents.sheet_ask import ask

    got = ask(timesheet, {"op": "sum", "value": sum_, "by": "Date", "period": "week", "rate": "$65"})
    assert got.headline == "Total hours by week: 22.50 in all, which is $1,462.50 at $65 each."
    assert got.figure == "$1,462.50"
    assert got.lines == ["Week of 30 Nov: 15, $975.00 (2 rows), highest", "Week of 7 Dec: 7.50, $487.50 (1 row)"]


def _reading(path: Path, text: str, **more) -> SimpleNamespace:
    from pyxi.companion import pages

    brain = SimpleNamespace(
        _user_text=f"total my hours in {path.name} and what I'm owed at $65 an hour", _opened_urls=[], _shops_read=[],
        _calls=[{"tool": "read_file", "arguments": {"path": str(path)}}, {"tool": "show_answer", "arguments": {}}], shown=[],
        hub=SimpleNamespace(), _spawn=lambda c: c.close(), **more,
    )  # fmt: skip

    async def emit(event, **data):
        brain.shown.append(data["card"])

    brain.hub.emit = emit
    pages.record(brain, "", text, "data")
    return brain


def test_figures_from_their_own_file_are_no_shops_business(tmp_path):
    brain = _reading(tmp_path / "quotes.docx", "Build $2,400. Hosting $25 a month.")
    card = {"title": "Brightline Web", "figure": "$2,700", "shop": "none", "facts": ["Build and a year's hosting"]}
    assert asyncio.run(answers.handle(brain, "show_answer", card)) is None
    assert brain.shown[0]["figure"] == "$2,700" and "Unconfirmed" not in str(brain.shown[0])
    assert answers.shop_url_for(brain, card) == ""
    brain._calls.append({"tool": "web_search", "arguments": {}})
    assert not answers.from_their_files(brain)  # something was looked up: the checks are back


def test_a_sheet_is_added_up_in_code_and_not_in_the_head(timesheet):
    brain = _reading(timesheet, "Date, Start, End, Break")
    card = {"title": "December timesheet", "figure": "$1,400", "shop": "none", "facts": []}
    note = asyncio.run(answers.handle(brain, "show_answer", card))
    assert "ask_sheet" in note and str(timesheet) in note and not brain.shown
    assert asyncio.run(answers.handle(brain, "show_answer", card)) is None  # once: never a loop
    brain = _reading(timesheet, "Paid so far: $1,400")
    assert asyncio.run(answers.handle(brain, "show_answer", card)) is None  # it is written in the file


def test_a_charts_figures_are_written_as_people_write_them():
    from pyxi.agents.deck_design import figures_as

    assert figures_as({"title": "September led", "takeaway": "September had 25 orders worth $16,250."}, [16250, 4000]) == '"$"#,##0'
    assert figures_as({"title": "Orders by month"}, [16250, 4000]) == "#,##0"
    assert figures_as({"title": "Hours"}, [30.67, 38.9]) == "#,##0.0#"


def test_two_quotes_to_compare_go_to_the_one_who_reads_both(tmp_path, monkeypatch):
    from pyxi.companion import filework, named_files

    files = [str(tmp_path / "quote A.docx"), str(tmp_path / "quote B.docx")]
    monkeypatch.setattr(named_files, "find", lambda brain, words: files)
    begun = []

    async def start(agent, task, files):
        begun.append((agent, task, files))

    jobs = SimpleNamespace(start=start, active=list, recent=list)
    brain = SimpleNamespace(_user_text="compare quote A and quote B, which is the better deal over two years", registry=object(), jobs=jobs, _turn_id="t1", settings=SimpleNamespace(data_dir=tmp_path))
    # The job itself is started, not only asked for.
    assert "has been started" in asyncio.run(filework.compare_files(brain, files[0]))
    assert begun == [("quill", brain._user_text, files)] and filework.comparing_now(brain)
    assert asyncio.run(filework.compare_files(brain, files[1])) == "" and len(begun) == 1  # once a turn
    other = SimpleNamespace(_user_text="what does quote A say about hosting", registry=object(), jobs=jobs, _turn_id="t2")
    assert asyncio.run(filework.compare_files(other, files[0])) == ""
    # Names that run into the words around them: the second paper opened tells.
    for f in files:
        Path(f).write_bytes(b"x")
    monkeypatch.setattr(named_files, "find", lambda brain, words: [])
    brain._turn_id, brain._calls = "t3", [{"tool": "read_file", "arguments": {"path": files[0]}}]
    assert asyncio.run(filework.compare_files(brain, files[0])) == ""
    assert "quote B.docx" in asyncio.run(filework.compare_files(brain, files[1]))


def test_a_teammate_named_as_at_work_was_really_started():
    from pyxi.companion.filework import nobody_started

    team = SimpleNamespace(all=lambda: [SimpleNamespace(name="Quill", role="writer"), SimpleNamespace(name="Ledger", role="documents")])

    def turn(said, calls=(), running=()):
        jobs = SimpleNamespace(active=lambda: [SimpleNamespace(agent_name=n) for n in running], recent=list)
        return nobody_started(SimpleNamespace(registry=team, jobs=jobs, _said=[said], _calls=[{"tool": c} for c in calls]))

    assert turn("Quill's on the two quotes now. I'll tell you which one wins.", ["search_files", "read_file", "say"]) == "Quill"
    assert turn("Ledger is adding it up.", ["read_file"]) == "Ledger"
    assert turn("Quill's on the two quotes now.", ["read_file", "delegate"]) == ""
    assert turn("Quill's on it.", ["read_file"], ["Quill"]) == ""
    for fine in ("Want me to see if Quill is on it?", "Quill can write that for you.", "The quill pen is an old one."):
        assert turn(fine, ["read_file"]) == "", fine


PROPOSAL = """# Website Proposal

*A fixed price for a new site.*

A new site for the gym, easy to use on a phone, with class times one tap away.

## Scope

- Home page
- Class times
- Membership page
- Booking form
- Words found by search engines

## Timeline

| Week | Phase | Cost |
|---|---|---|
| 1 | Plan | $400.00 |
| 2 | Design | $800.00 |
| 3 | Build | $1,200.00 |
| **Total** | | **$2,400.00** |

## Price

**$2,400, fixed.** Nothing extra for the work above.

## Payment

- 50% on signing: [amount]
- 50% at launch: [amount]

## What we need

- The logo, the photos and the words for each page.
- One round of changes at each stage.

> Important: The dates hold when the photos are here by week 2.

## Signed

Northside Gym: ______________________  Date: ____________

Designer: ____________________________  Date: ____________
"""


def test_a_one_page_proposal_is_one_page_with_lines_to_sign_on(tmp_path):
    from docx import Document

    from pyxi.agents import doc_looks
    from pyxi.agents.jobs import shares_worked_out
    from pyxi.agents.pixel_render import to_pdf

    md = shares_worked_out(PROPOSAL, "a one page proposal, $2,400 fixed price")
    assert "50% on signing: $1,200" in md and "[amount]" not in md
    assert "[amount]" in shares_worked_out(PROPOSAL, "from $2,400 to $3,000")  # which one isn't known
    made = tmp_path / "p.docx"
    doc_looks.write(md, made, one_page=True)
    assert to_pdf(made, tmp_path / "p.pdf") == 1
    doc = Document(str(made))
    signed = [p for p in doc.paragraphs if p.text.startswith(("Northside Gym:", "Designer:"))]
    assert len(signed) == 2 and all(len(p.paragraph_format.tab_stops) == 2 and "_" not in p.text for p in signed)
    # The rows' own numbers stay left; the sums line up on the right, the bold total with them.
    sides = [[str(c.paragraphs[0].alignment) for c in r.cells] for r in doc.tables[0].rows]
    assert all("RIGHT" in s[2] and s[0] == "None" for s in sides)
    for tc in doc.tables[0]._tbl.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tcPr"):
        order = [c.tag.split("}")[1] for c in tc]
        assert "tcBorders" not in order or "shd" not in order or order.index("tcBorders") < order.index("shd")
    for words in ("a one-page proposal", "keep it to one page", "a single page summary", "fit it on 1 page"):
        assert doc_looks.ONE_PAGE.search(words), words
    assert not doc_looks.ONE_PAGE.search("page one of the report") and not doc_looks.ONE_PAGE.search("a two page essay")


def test_what_was_deleted_is_found_and_only_the_one_they_named_is_told(tmp_path):
    from datetime import datetime

    from pyxi.companion import pc_check

    mine = tmp_path / "S-1-5-21-1"
    mine.mkdir()

    def bin_it(code: str, was: str, at: datetime) -> None:
        stamp = int((at.timestamp() + 11644473600) * 1e7)
        name = (was + "\0").encode("utf-16-le")
        (mine / f"$I{code}.x").write_bytes((2).to_bytes(8, "little") + (5).to_bytes(8, "little") + stamp.to_bytes(8, "little") + (len(was) + 1).to_bytes(4, "little") + name)
        (mine / f"$R{code}.x").write_bytes(b"hello")

    now = datetime(2026, 12, 24, 18, 0)
    bin_it("A", r"C:\Users\sam\Documents\Budget 2027.xlsx", datetime(2026, 12, 23, 9, 5))
    bin_it("B", r"C:\Users\sam\Desktop\private letter.docx", datetime(2026, 12, 2, 9, 5))
    got = pc_check.recycled([tmp_path])
    assert [p.name for _, p in got] == ["Budget 2027.xlsx", "private letter.docx"]
    assert pc_check.when_deleted(got[0][0], now) == "yesterday, 09:05" and pc_check.when_deleted(got[1][0], now) == "2 December"
    rows = [pc_check.Row(p.name, pc_check.when_deleted(at, now), "info", f"was in {p.parent.name}") for at, p in got]
    told = pc_check.told(["deleted"], pc_check.deleted_told(rows, "I deleted my budget file by accident yesterday"), 0)
    assert "Budget 2027.xlsx" in told and "was in Documents" in told and "2 things" in told
    assert "private letter" not in told


def test_a_big_app_on_another_drive_is_said_to_be_there():
    from pyxi.companion import pc_check

    gb = 1024**3
    row = pc_check.big_apps_row([("Big Game", 70 * gb, "D:"), ("Editor", 4 * gb, "C:"), ("Small", gb // 2, "C:")], "C:")
    assert "Big Game (70.0 GB, on D)" in row.value and "Editor (4.0 GB)" in row.value and "Small" not in row.value
    assert "frees nothing on C" in row.note
    assert pc_check.big_apps_row([("Editor", 4 * gb, "C:")], "C:").note == ""


@pytest.mark.parametrize(
    ("words", "binds"),
    [
        ("write a one page proposal for redesigning Harbour Cafe's website, $3,000 fixed price", True),
        ("draft a contract with my new client", True),
        ("write a quote for the painting job, $900", True),
        ("find three quotes about courage", False),
        ("write a short report on bees", False),
        ("how did he propose to her, write a story", False),
    ],
)
def test_a_paper_that_binds_them_promises_only_what_they_said(words, binds):
    from pyxi.agents.jobs import _AN_OFFER

    assert bool(_AN_OFFER.search(words)) is binds


def test_what_a_draft_leaves_open_is_counted():
    from pyxi.companion.claims import left_open

    assert left_open("- [number] rounds of changes\n- [ ] tick\n- [x] done\nSee [our site](https://example.com). Paid [when].") == ["[number]", "[when]"]


def test_the_same_thing_is_opened_once_a_turn():
    from pyxi.companion.brain import opened_already

    def call(value, action="open_app", **more):
        return {"tool": "quick_action", "arguments": {"action": action, "value": value}, **more}

    again = call("Recycle Bin")
    assert opened_already([call("recycle bin"), again], again)
    assert not opened_already([again], again)
    assert not opened_already([call("recycle bin", outcome="failed"), again], again)  # it didn't open: tried again
    assert not opened_already([call("storage settings"), again], again)
    twice = call("up", "volume")
    assert not opened_already([call("up", "volume"), twice], twice)  # louder, and louder again


def test_the_folder_inside_the_one_they_named_is_the_one_tidied(tmp_path):
    from pyxi import tidy

    work = tmp_path / "work6"
    (work / "messy folder").mkdir(parents=True)
    (work / "Contracts").mkdir()
    assert tidy.the_one_inside(work, "tidy up the messy folder in work6").name == "messy folder"
    assert tidy.the_one_inside(work, "organize Contracts folder inside my work6 folder").name == "Contracts"
    assert tidy.the_one_inside(work, "tidy up work6 and put the agreements in Contracts") == work


def test_what_is_wrong_is_the_first_thing_said():
    from pyxi.companion.pc_check import Row, told

    said = told(["security"], [Row("Last scan", "40 days ago", "look"), Row("Remote control app running", "TeamViewer", "look"), Row("Virus protection", "on")], 0)
    assert "has to name this one: Remote control app running (TeamViewer)" in said
    assert "has to name" not in told(["security"], [Row("Virus protection", "on")], 0)


def test_a_game_controller_as_the_microphone_is_worth_a_look():
    from pyxi.companion.pc_check import mic_in_use

    assert mic_in_use("Headset Microphone (3- DualSense Wireless Controller)").state == "look"
    assert mic_in_use("Microphone Array (Realtek(R) Audio)").state == "info"
    assert mic_in_use("Headset (Jabra Evolve2 65)").state == "info"


# ------------------------------------------ a folder they name, and what never happened (0.1.28)
def _two_clients(tmp_path):
    from pyxi.files_access import FileAccess

    for folder in ("Clients/Alpha", "Clients/Beta", "Old work"):
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / "quote.docx").write_text("x", encoding="utf-8")
    (tmp_path / "Clients/Alpha" / "notes.txt").write_text("x", encoding="utf-8")
    return FileAccess(True, [str(tmp_path)])


@pytest.mark.parametrize(
    ("query", "said"),
    [
        ("quote", "open the quote in alpha"),
        ("alpha quote", "open that quote"),
        ("quote", "read me the quote from my Alpha folder"),
    ],
)
def test_the_folder_they_name_is_the_one_looked_in(tmp_path, query, said):
    from pyxi import files_access

    access = _two_clients(tmp_path)
    hits = files_access.search(query, access, said=said, use_index=False)
    assert [Path(h.path).parent.name for h in hits] == ["Alpha"]
    assert files_access.elsewhere(said, [h.path for h in hits], access) == ""


def test_a_file_that_isnt_in_the_folder_they_named_is_said_to_be_elsewhere(tmp_path):
    from pyxi import files_access

    access = _two_clients(tmp_path)
    (tmp_path / "Clients/Gamma").mkdir()
    said = "compare the quotes in gamma"
    hits = files_access.search("quote", access, said=said, use_index=False)
    assert len(hits) == 3  # still found, but not as if they were Gamma's
    assert files_access.elsewhere(said, [h.path for h in hits], access) == "Gamma"
    # Words that only happen to be a folder's name put nothing in it.
    assert files_access.elsewhere("is this old work any good", [hits[0].path], access) == ""
    assert len(files_access.search("quote", access, said="alpha sent me a quote", use_index=False)) == 3


def test_a_blue_screen_that_isnt_on_record_is_not_agreed_with():
    booted = datetime(2026, 12, 18, 3, 40).timestamp()
    rows = [*pc_check.judge_starts(booted, "", ""), pc_check.Row("Apps that crashed", "11 times in a week", "look", "Notes (5)")]
    told = pc_check.told(["crashes"], rows, 0, "my pc got a blue screen yesterday and restarted by itself")
    assert "no blue screen and no power cut on record" in told and "Friday 18 December at 03:40" in told
    assert "has to name this one" not in told and "likeliest cause in one plain sentence" not in told
    # Asked about an app, the app is still what is named.
    assert "has to name this one: Apps that crashed" in pc_check.told(["crashes"], rows, 0, "why does Notes keep crashing")


def test_a_restart_by_windows_update_is_named_as_that():
    booted = datetime(2026, 12, 18, 3, 40)
    by = r"C:\WINDOWS\uus\AMD64\MoUsoCoreWorker.exe (PC)"
    assert [r.value for r in pc_check.judge_starts(booted.timestamp(), by, "2026-12-18T03:38:00")] == ["none on record", "by Windows Update"]
    assert len(pc_check.judge_starts(booted.timestamp(), by, "2026-12-02T03:38:00")) == 1  # an older one
    assert len(pc_check.judge_starts(booted.timestamp(), r"C:\Windows\explorer.exe (PC)", "2026-12-18T03:38:00")) == 1


def test_bluetooth_that_is_gone_isnt_told_to_be_switched_on():
    gone = pc_check._no_radio([{"n": "Acme Wireless Bluetooth", "i": r"USB\VID_1&PID_2\5"}])
    never = pc_check._no_radio([])
    assert gone.value == "gone missing" and "Acme" in gone.note and never.value == "not on this PC"
    assert not gone.page and not never.page  # a page without the switch helps nobody


def test_updates_waiting_are_windows_own_and_drivers_are_only_offered():
    rows = pc_check.judge_waiting([{"n": "Realtek - Net", "driver": True}, {"n": "Security Update KB1", "driver": False}])
    assert [(r.label, r.value, r.state) for r in rows] == [("Updates waiting", "1", "look"), ("Optional driver updates", "1", "info")]
    assert pc_check.judge_waiting([])[0].value == "none"


def test_a_page_the_check_found_right_isnt_opened_unless_they_ask():
    rows = [pc_check.Row("Camera permission", "on", "good", "", "camera"), pc_check.Row("Camera", "Acme cam", "good")]
    brain = SimpleNamespace(_turn_id="t", _pc_fine=("t", pc_check.ruled_out(rows)), _user_text="my webcam isnt working in meetings")
    opens = lambda value: {"action": "open_app", "value": value}  # noqa: E731
    assert pc_check.needless(brain, opens("camera privacy settings")) and pc_check.needless(brain, opens("ms-settings:privacy-webcam"))
    assert not pc_check.needless(brain, opens("sound settings")) and not pc_check.needless(brain, opens("Camera"))  # the app itself
    brain._user_text = "open my camera settings"
    assert not pc_check.needless(brain, opens("camera privacy settings"))
    brain._user_text, brain._turn_id = "my webcam isnt working", "later"
    assert not pc_check.needless(brain, opens("camera privacy settings"))
    off = [pc_check.Row("Camera permission", "off", "bad", "", "camera")]
    assert not pc_check.ruled_out(off)


def test_the_title_stands_above_the_answer_and_names_the_file():
    text = "Go with Acme: it is $400 less.\n\n# Acme or Birch\n\n*Two quotes for the site.*\n\n| a | b |\n|---|---|\n| 1 | 2 |"
    got = jobs.title_first(text)
    assert got.startswith("# Acme or Birch\n\n*Two quotes for the site.*\n\nGo with Acme") and got.count("Go with Acme") == 1
    assert "| 1 | 2 |" in got and jobs.draft_title(got) == jobs.draft_title(text) == "Acme or Birch"
    for kept in ("# Title\n\nWords.", "Dear Tom,\n\nThanks.", "| a |\n|---|\n# Title\nWords", "# One\n\n# Two"):
        assert jobs.title_first(kept) == kept


@pytest.mark.parametrize(
    ("words", "choose"),
    [
        ("compare the two quotes and tell me which one i should go with", True),
        ("compare quote A and B, which is the better deal", True),
        ("compare these two phones, which one to buy? recommend one", True),
        ("compare the two reports side by side", False),
        ("what changed between the two versions", False),
    ],
)
def test_asked_to_choose_it_chooses(words, choose):
    assert bool(jobs._CHOOSE.search(words)) is choose


@pytest.mark.parametrize(
    ("words", "kind"),
    [
        ("make a weekly schedule for me, i work 9 to 5 from home", "schedule"),
        ("can you create a budget for my freelance work", "budget"),
        ("i need a packing checklist for monday", "checklist"),
        ("draw me a schedule of how a day in space goes", ""),
        ("explain how a budget works", ""),
        ("why is the sky blue", ""),
    ],
)
def test_something_to_keep_is_made_as_a_file(words, kind):
    from pyxi.companion.filework import a_file_not_a_drawing

    assert a_file_not_a_drawing(words) == kind


def test_a_running_timer_is_not_work_under_way():
    async def go():
        manager = SimpleNamespace(jobs={}, _update=lambda job: asyncio.sleep(0))
        timer = await jobs.JobManager.track(manager, "Pyxi", "Timer, 2 minutes: stretch", role="reminder", data={"due": 5.0, "label": "stretch"})
        await jobs.JobManager.track(manager, "Scout", "Find a desk")
        return timer, jobs.JobManager.active(manager)

    timer, busy = asyncio.run(go())
    assert timer.data == {"due": 5.0, "label": "stretch"} and [j.agent_name for j in busy] == ["Scout"]


def test_notes_made_into_an_email_are_written_not_summed_up():
    for task in (
        "Read the team meeting notes and write a clear, friendly email to the whole team summarising the meeting",
        "turn the meeting notes into an email with who does what",
        "Draft a short letter from these notes",
    ):
        assert jobs._A_MESSAGE.search(task), task
    for task in ("write a summary of this email", "summarize the letter", "make the summary of the post shorter", "give me the key points of this message"):
        assert not jobs._A_MESSAGE.search(task), task


def test_an_email_is_shown_to_paste_not_saved_as_a_file():
    from pyxi.companion.brain import Brain

    text = "**Subject:** Team call\n\nHi all,\n\n- **Marcus:** the photos\n\nThanks,\nSam"
    assert jobs.an_email(text).startswith("Subject: Team call\n\nHi all,\n\n- Marcus: the photos")
    assert jobs.an_email("# Team call\n\nHi") == ""
    sent = []

    async def emit(event, **data):
        sent.append((event, data))

    def turn(said):
        sent.clear()
        brain = SimpleNamespace(hub=SimpleNamespace(emit=emit), history=[], _announce=lambda *a, **k: None)
        job = jobs.Job(agent_id="quill", agent_name="Quill", role="writer", task="write it", status="done", summary=text, params={"said": said})
        return asyncio.run(Brain._an_email(brain, job))

    assert turn("turn my notes into an email for everyone")
    assert [k for k, _ in sent] == ["action", "answer"] and sent[1][1]["card"]["kind"] == "written"
    assert not turn("turn my notes into an email and save it as a word document") and not sent


def test_when_the_pc_is_fine_the_next_step_is_somewhere_else():
    told = pc_check.told(["display"], [pc_check.Row("Screens in use", "2", "good")], 0, "i cant see my second monitor")
    assert "Windows+P isn't it" in told and "All of that is right" in told
    assert "All of that is right" not in pc_check.told(["display"], [pc_check.Row("Screens in use", "1", "look")], 0)


def test_an_email_is_asked_for_as_one():
    for task in ("write a short, clear follow-up email to everyone", "Draft an email to Kite Travel", "turn the notes into an email"):
        assert jobs._IS_EMAIL.search(task), task
    for task in ("write a guide to email marketing", "make an email template for invoices", "write a proposal and email it"):
        assert not jobs._IS_EMAIL.search(task), task


@pytest.mark.parametrize(
    ("task", "files"),
    [
        ('Create a new Excel workbook titled "Weekly Meal Plan" with two sheets.', ["new xlsx: Weekly Meal Plan"]),
        ("Build a new monthly budget workbook for Sam.", ["new xlsx: Monthly budget"]),
        ('Create a presentation called "Q4 update" from this', ["new pptx: Q4 update"]),
        ('Make a new Word document named "Notes: May.docx".', ["new docx: Notes May"]),
        ("Make a habit tracker for May 2027 as a new Excel workbook. One sheet.", ["new xlsx: Habit tracker for May 2027"]),
        ("Create a chart in the workbook", []),
        ("Make a copy of the spreadsheet with a new column", []),
        ("Add a new sheet titled 'May' to the workbook", []),
        ("Make a table in the open spreadsheet", []),
    ],
)
def test_a_new_file_described_is_never_the_one_that_happens_to_be_open(task, files):
    from pyxi.companion import filework

    assert filework._new_by_its_words(task) == files


def test_a_hot_pc_is_told_what_makes_the_heat():
    busy, card = pc_check.judge_heat(46, [("Python", 17), ("Chrome", 1)], (81, 20))
    assert busy.state == "look" and "Python 17%" in busy.note and "Chrome" not in busy.note
    assert card.state == "look" and "81" in card.value
    assert [r.state for r in pc_check.judge_heat(4, [], None)] == ["good"]
    assert "hot" in pc_check.AREAS and "hot" in pc_check.GUIDES


def test_pyxi_s_own_part_is_never_named_as_a_stranger():
    import os

    assert pc_check._named(os.getpid(), "python.exe") == "Pyxi" and pc_check._named(0, "chrome.exe") != "Pyxi"


def test_when_they_are_back_is_theirs_to_say():
    from pyxi.companion import claims

    asked = "write a slack message to my team that im off tomorrow afternoon for a dentist"
    note = "Hi team, I'm off tomorrow afternoon for a dentist appointment. I'll be back online after that. Thanks!"
    assert claims.without_a_return(note, asked) == "Hi team, I'm off tomorrow afternoon for a dentist appointment. Thanks!"
    assert claims.without_a_return(note, asked + ", back by 4") == note
    assert claims.without_a_return("I'll check the figures tonight.", "tell Ana I'll look tonight") == "I'll check the figures tonight."


def test_two_figures_set_against_each_other_are_the_slide():
    from pyxi.agents.deck_design import _figure_of

    assert _figure_of(["Revenue was 10800"]) == ("10,800", ["Revenue"])
    assert _figure_of(["Revenue is $12,400", "Up 14.8%"]) == ("$12,400", ["Revenue", "Up 14.8%"])
    assert _figure_of(["$99/month"]) == ("$99/month", [])
    assert _figure_of(["CA$18,200 in sales, up about 14.5%"]) == ("CA$18,200", ["In sales", "Up about 14.5%"])
    for items in (["Opened in 2019"], ["From 3 to 5"], ["Fast"], ["1 site", "2 staff", "3 cats"], []):
        assert _figure_of(items) is None, items


def test_wrong_letters_are_the_layout_or_a_helper_that_is_on():
    rows = pc_check.judge_keyboard("English (United Kingdom)", ["English (United States)", "English (United Kingdom)"], ["Sticky Keys"], True, 1, 1)
    assert [(r.label, r.state) for r in rows] == [("Typing as", "look"), ("Sticky Keys", "look"), ("Num Lock", "info"), ("Keyboard and mouse", "good")]
    assert "United States" in rows[0].note and "Windows+Space" in rows[0].note
    assert pc_check.judge_keyboard("English", ["English"], [], False, 0, 1)[-1].state == "bad"
    assert "keyboard" in pc_check.AREAS and "keyboard" in pc_check.GUIDES


def test_a_comparison_says_only_what_tells_the_sides_apart():
    from pyxi.agents.deck_build import _told_apart

    a, b = ["Sales: $15,900", "In Canadian dollars", "Baseline for comparison"], ["Sales: $18,200", "In Canadian dollars", "Up $2,300"]
    assert _told_apart({"heading": "Before"}, a, b)["points"] == ["Sales: $15,900"]
    assert _told_apart({"heading": "After"}, b, a)["points"] == ["Sales: $18,200", "Up $2,300"]
    assert _told_apart({}, ["Same"], ["Same"])["points"] == ["Same"]


def test_a_name_after_a_dropped_opener_is_not_left_on_its_own():
    from pyxi.companion.brain import strip_filler

    assert strip_filler("Sure, Sam. Ledger's on the tracker.", "Sam") == "Ledger's on the tracker."
    assert strip_filler("Sure, Sam.", "Sam") == "Sure, Sam."
    assert strip_filler("Sure, Paris. That's the capital.", "Sam") == "Paris. That's the capital."


def test_a_planned_slide_is_never_left_out_for_how_its_words_came_back():
    from pyxi.agents import deck_build, deck_design

    assert deck_design.as_point({"figure": "$21,000", "what": "sales", "icon": "chart"}).whole == "$21,000 sales"
    sales = deck_build.Slide(3, "comparison", "Sales rose by $2,800 this period", "Sales rose from $18,200 to $21,000.")
    drawn = deck_build._from_the_plan(sales)
    assert drawn["layout"] == "comparison" and drawn["left"]["points"] == ["$18,200"] and drawn["right"]["points"] == ["$21,000"]
    back = deck_build._from_the_plan(deck_build.Slide(3, "chart", "Sales", "Sales rose to $21,000, up from $18,200."))
    assert back["left"]["points"] == ["$18,200"] and back["right"]["points"] == ["$21,000"]
    blog = deck_build._from_the_plan(deck_build.Slide(4, "bullets", "Next month we start the blog", "The blog starts next month."))
    assert blog["layout"] == "statement" and blog["support"] == "The blog starts next month."
    assert deck_build._from_the_plan(deck_build.Slide(4, "bullets", "Costs", "")) is None
