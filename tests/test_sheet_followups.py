"""Faults from a live test on 28 November 2026: a sheet open in an office app that isn't
Excel, follow-ups on a file Pyxi had just saved, and a question naming two companies."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from openpyxl import Workbook

from pyxi.agents import penny_history as hist
from pyxi.agents.jobs import Job
from pyxi.agents.ledger import edited_name, open_local
from pyxi.agents.penny import Receipt


def test_a_copy_of_a_copy_keeps_one_edited_by_pyxi():
    assert edited_name(Path("budget.xlsx")) == "budget (edited by Pyxi).xlsx"
    assert edited_name(Path("budget (edited by Pyxi).xlsx")) == "budget (edited by Pyxi).xlsx"
    assert edited_name(Path("budget (edited by Pyxi) (2).xlsx")) == "budget (edited by Pyxi).xlsx"
    assert edited_name(Path("notes (edited by Pyxi).doc"), ".docx") == "notes (edited by Pyxi).docx"
    assert edited_name(Path("plan (2).docx")) == "plan (2) (edited by Pyxi).docx"  # their own "(2)" stays


def test_a_jobs_line_says_where_the_file_was_saved():
    job = Job(id="job_1", agent_id="ledger", agent_name="Ledger", role="documents", task="Add a Revenue column")
    job.status, job.summary = "done", "Added column Revenue."
    assert "saved as" not in job.brief()
    job.outputs = [r"C:\Users\sam\Documents\sales (edited by Pyxi).xlsx"]
    assert job.brief().endswith(r"(saved as C:\Users\sam\Documents\sales (edited by Pyxi).xlsx)")


def test_a_column_ledger_added_can_be_sorted_with_no_office_app(tmp_path, monkeypatch):
    # Live: the Revenue column was formulas with no stored results, so removing duplicates and
    # sorting by it failed unless LibreOffice was installed.
    monkeypatch.setattr("pyxi.agents.ledger._worked_out", lambda wb, suffix: None)
    wb = Workbook()
    ws = wb.active
    ws.append(["Item", "Units", "Price", "Revenue"])
    for n, (item, units, price) in enumerate([("Tea", 2, 3.0), ("Cake", 5, 4.0), ("Jam", 1, 2.5)], start=2):
        ws.append([item, units, price, f"=B{n}*C{n}*(1-10/100)"])
    path = tmp_path / "shop.xlsx"
    wb.save(path)
    book = open_local(path)
    sheet = book.wb.active
    assert [book.result(sheet, r, 4) for r in (2, 3, 4)] == [5.4, 18, 2.25]


def test_two_companies_in_one_question():
    assert hist.several("Uber and Lyft") == ["Uber", "Lyft"]
    assert hist.several("Uber as well as Lyft") == ["Uber", "Lyft"]
    assert hist.several("Bed Bath & Beyond") == ["Bed Bath & Beyond"]

    def r(merchant: str) -> Receipt:
        return Receipt("2026-01-01", merchant, 10.0, "CAD", "Transport", "receipt")

    assert hist.is_from(r("Lyft"), "Uber and Lyft") and hist.is_from(r("Uber Eats"), "Uber and Lyft")
    assert not hist.is_from(r("Bolt"), "Uber and Lyft")
    q = hist.merchant_query("Uber and Lyft", datetime(2025, 1, 1), datetime(2026, 1, 1))
    assert q.endswith('{from:"Uber" subject:"Uber" from:"Lyft" subject:"Lyft"}')


async def test_a_sheet_open_in_another_office_app_goes_to_ledger_as_a_file(settings, tmp_path, monkeypatch):
    from pyxi.companion import filework, opendoc
    from test_mailwatch import connected

    path = tmp_path / "sales (edited by Pyxi).xlsx"
    Workbook().save(path)
    brain, _, _ = connected(settings, [])
    started: list[dict] = []

    async def start(agent, task, **kw):
        started.append({"agent": agent, "task": task, **kw})
        return SimpleNamespace(id="job_9", agent_name="Ledger")

    async def no_app(brain, app):
        return None, "edit_document: Excel isn't open."  # the note that used to send it to the mouse

    async def found(brain, kinds=opendoc.ALL):
        return path

    async def nothing(brain, job_id):
        return None

    monkeypatch.setattr(brain.jobs, "start", start)
    monkeypatch.setattr(filework, "_open_app", no_app)
    monkeypatch.setattr(filework, "_open_when_done", nothing)
    monkeypatch.setattr(opendoc, "find", found)
    out = await filework.handle(brain, "edit_document", {"task": "Add a totals row.", "app": "excel"})
    assert out.startswith("Started job_9") and "sales (edited by Pyxi).xlsx" in out
    assert started == [{"agent": "ledger", "task": "Add a totals row.", "files": [str(path)], "params": {"google": []}}]

    async def none_found(brain, kinds=opendoc.ALL):
        return None

    monkeypatch.setattr(opendoc, "find", none_found)
    out = await filework.handle(brain, "edit_document", {"task": "Add a totals row.", "app": "excel"})
    assert out == "edit_document: Excel isn't open."  # nothing to find: the old answer stands
