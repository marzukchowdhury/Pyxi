"""The file behind a document open in any office app (companion/opendoc.py), and a question
about a sheet's numbers answered from it (ask_sheet)."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from openpyxl import Workbook

from pyxi.companion import opendoc


def test_the_file_name_is_read_off_a_windows_title():
    assert opendoc.named_in("sales-test (edited by Pyxi).xlsx - SomeOffice") == "sales-test (edited by Pyxi).xlsx"
    assert opendoc.named_in("Budget 2026.xlsx - Excel") == "Budget 2026.xlsx"
    assert opendoc.named_in("SomeOffice Calc - [report.csv]") == "report.csv"
    assert opendoc.named_in("notes.docx* | Writer") == "notes.docx"
    assert opendoc.named_in("Inbox - Mail") == "" and opendoc.named_in("") == ""


def brain_with(title: str, outputs: list[tuple[Path, float]]):
    jobs = {
        f"j{i}": SimpleNamespace(outputs=[str(p)], ended_at=time.time() - ago, created_at=time.time() - ago - 5)
        for i, (p, ago) in enumerate(outputs)
    }
    return SimpleNamespace(jobs=SimpleNamespace(jobs=jobs), _ctx=SimpleNamespace(window=SimpleNamespace(title=title)))


async def test_the_file_they_are_looking_at_is_the_one_pyxi_saved(tmp_path, monkeypatch):
    monkeypatch.setattr(opendoc, "recent_folder", lambda: tmp_path / "none")
    monkeypatch.setattr("pyxi.windows.open_windows", lambda minimized=False: [])
    older, newer = tmp_path / "budget.xlsx", tmp_path / "sales (edited by Pyxi).xlsx"
    older.write_bytes(b"x")
    newer.write_bytes(b"x")
    brain = brain_with("sales (edited by Pyxi).xlsx - SomeOffice", [(older, 30), (newer, 400)])
    assert await opendoc.find(brain) == newer  # the one named in the title, not the newest
    # Nothing named on screen: the file a teammate saved most lately.
    assert await opendoc.find(brain_with("Inbox - Mail", [(older, 30), (newer, 400)])) == older
    # Saved too long ago, and not named anywhere Windows remembers: not guessed.
    assert await opendoc.find(brain_with("Inbox - Mail", [(older, 4000)])) is None
    # Only spreadsheets are wanted: a document saved lately is not one.
    doc = tmp_path / "letter.docx"
    doc.write_bytes(b"x")
    assert await opendoc.find(brain_with("Inbox - Mail", [(doc, 10)]), opendoc.SHEETS) is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows shortcuts")
async def test_a_file_opened_from_explorer_is_found_through_windows_recent_list(tmp_path, monkeypatch):
    target = tmp_path / "docs" / "Q3 report.xlsx"
    target.parent.mkdir()
    target.write_bytes(b"x")
    recent = tmp_path / "Recent"
    recent.mkdir()
    lnk = recent / "Q3 report.xlsx.lnk"
    made = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-Command",
            f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{lnk}'); $s.TargetPath='{target}'; $s.Save()",
        ],
        capture_output=True,
        timeout=60,
    )
    if made.returncode != 0 or not lnk.is_file():
        pytest.skip("this machine can't make a shortcut")
    assert opendoc.shortcut_target(lnk) == target
    assert opendoc.from_recent("Q3 report.xlsx", recent) == target
    assert opendoc.from_recent("other.xlsx", recent) is None
    monkeypatch.setattr(opendoc, "recent_folder", lambda: recent)
    monkeypatch.setattr("pyxi.windows.open_windows", lambda minimized=False: [])
    assert await opendoc.find(brain_with("Q3 report.xlsx - SomeOffice", [])) == target
    assert opendoc.shortcut_target(target) is None  # not a shortcut at all


async def test_a_question_about_the_sheet_on_screen_is_answered_in_code(settings, tmp_path, monkeypatch):
    from pyxi.companion import specialists
    from test_mailwatch import connected, until

    wb = Workbook()
    ws = wb.active
    ws.append(["Rep", "Units", "Price", "Revenue"])
    for n, (rep, units, price) in enumerate([("Sam", 2, 10.0), ("Alex", 5, 10.0), ("sam", 1, 10.0)], start=2):
        ws.append([rep, units, price, f"=B{n}*C{n}"])
    path = tmp_path / "orders (edited by Pyxi).xlsx"
    wb.save(path)
    brain, rec, _ = connected(settings, [])
    monkeypatch.setattr(opendoc, "recent_folder", lambda: tmp_path / "none")

    async def found(brain, kinds=opendoc.ALL):
        return path

    monkeypatch.setattr(opendoc, "find", found)
    out = await specialists.handle(brain, "ask_sheet", {"op": "sum", "value": "Revenue", "by": "Rep"})
    assert out.startswith("ask_sheet, from orders (edited by Pyxi).xlsx")
    assert "Highest is Alex with 50" in out and "Sam: 30 (2 rows)" in out and "Counted as one" in out
    [card] = await until(rec, "job_ready")
    assert card["changes"] == ["Alex: 50 (1 row), highest", "Sam: 30 (2 rows)"]
    # A heading that isn't there comes back with the headings that are, for another try.
    out = await specialists.handle(brain, "ask_sheet", {"op": "sum", "value": "Profit", "file": str(path)})
    assert "no column called 'Profit'" in out and "Revenue (D)" in out
    # Nothing on screen and nothing saved: it asks, it doesn't guess.
    async def nothing(brain, kinds=opendoc.ALL):
        return None

    monkeypatch.setattr(opendoc, "find", nothing)
    out = await specialists.handle(brain, "ask_sheet", {"op": "sum", "value": "Revenue"})
    assert "can't tell which spreadsheet" in out
