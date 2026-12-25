"""Ledger changing the file itself when they ask for that (agents/ledger_inplace.py).

Live, 1 December: "Add a total row at the bottom" was saved as a copy, and "I want you to add
it on this file, not a separate file" as a second copy. Here: the wish is heard, the original
is changed with a copy of how it was kept in Pyxi's backups, a file an app holds gets a copy
and the truth about it, and "this file" said after a copy is the original, never the copy.
Every file is in pytest's own folder; no window is opened and no office app is started.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from docx import Document
from openpyxl import Workbook, load_workbook

from pyxi.agents import ledger_inplace
from pyxi.agents.ledger import run_ledger
from pyxi.companion import filework, opendoc
from test_brain_and_server import make_brain
from test_connectors_and_docs import Script

TOTALS = json.dumps({"edits": [{"file": 0, "op": "totals_row"}], "summary": "Totals added."})


def sales(path: Path) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "Sales"
    ws.append(["Region", "Amount"])
    for row in (["North", 120], ["South", 80], ["East", 45.5]):
        ws.append(row)
    wb.save(path)
    return path


async def ask(system: str, prompt: str) -> tuple[str, float]:
    return TOTALS, 0.001


def rows(path: Path) -> int:
    return load_workbook(path)["Sales"].max_row


# ---------------------------------------------------------------------------- hearing the wish
@pytest.mark.parametrize(
    "said",
    [
        "I want you to add it on this file, not a separate file. Can you do that?",
        "add a total row in this file",
        "put it on this file please",
        "not a separate file",
        "not a copy, please",
        "edit it in place",
        "do it in-place",
        "add the row to the same file",
        "change the original, not a copy",
        "don't make a copy",
        "without making a new file",
        "no copy this time",
        "overwrite it",
        "write it into the workbook itself",
        "Add a total row directly in the file",
        "add it to the original file",
    ],
)
def test_asking_for_the_file_itself_is_heard(said):
    assert ledger_inplace.wants_same_file(said), said
    assert ledger_inplace.wish(said) is True


@pytest.mark.parametrize(
    "said",
    [
        "Add a total row at the bottom.",
        "add a total row in this sheet",
        "put the chart on the same sheet as the data",
        "sum the Amount column",
        "put the totals in place of the blanks",
        "remove the rows with no duplicate",
        "make the header bold and not a new tab",
        "change the original heading to Sales 2026",
        "",
    ],
)
def test_words_that_say_neither_are_left_as_neither(said):
    assert ledger_inplace.wish(said) is None, said
    assert not ledger_inplace.wants_same_file(said)


@pytest.mark.parametrize(
    "said",
    [
        "save it as a copy",
        "make a copy and add the total there",
        "add a total row but keep the original",
        "don't touch the original",
        "save it as a new file, not in this file",
        "put it in a copy, leave the original alone",
    ],
)
def test_asking_for_a_copy_is_heard_too(said):
    assert ledger_inplace.wish(said) is False, said


def test_their_own_words_come_before_the_task_written_from_them():
    assert ledger_inplace.decide("add it on this file, not a separate file", "Add a total row")
    assert ledger_inplace.decide("yes please", "Add a total row in the original file, not a copy")
    assert not ledger_inplace.decide("save it as a copy", "Add a total row in this file")
    assert not ledger_inplace.decide("add a total row", "Add a total row at the bottom")


# ---------------------------------------------------------------------------- the save itself
async def test_the_original_is_changed_and_a_copy_of_how_it_was_is_kept(tmp_path):
    (tmp_path / "work").mkdir()
    src = sales(tmp_path / "work" / "sales 2026.xlsx")
    before = src.read_bytes()
    backups = tmp_path / "data" / "backups"
    r = await run_ledger("add a total row in this file", files=[str(src)], ask=ask, in_place=True, backups=backups)
    assert r.outputs == [str(src)]
    assert rows(src) == 5 and load_workbook(src)["Sales"]["A5"].value == "Total"
    [kept] = list(backups.iterdir())
    assert kept.read_bytes() == before  # exactly the file as it was
    assert kept.name.startswith("sales 2026 (") and kept.suffix == ".xlsx"
    assert [p.name for p in src.parent.iterdir()] == ["sales 2026.xlsx"]  # no copy, no leftovers
    [saved] = r.kept
    assert saved.in_place and saved.backup == kept and saved.why == ""
    said = ledger_inplace.sentences(r.outputs, r.kept, True)
    assert said == [
        "Close sales 2026.xlsx without saving and open it again to see the change.",
        "Changed sales 2026.xlsx itself (a copy of how it was is kept in Pyxi's backups).",
    ]
    assert ledger_inplace.sentences(r.outputs, r.kept)[1] == (
        "If it is open, close it without saving and open it again to see the change."
    )


async def test_a_second_change_keeps_a_second_backup(tmp_path):
    src = sales(tmp_path / "sales.xlsx")
    backups = tmp_path / "backups"
    for _ in range(2):
        await run_ledger("add a row", files=[str(src)], ask=ask, in_place=True, backups=backups)
    assert len(list(backups.iterdir())) == 2  # the first one is never written over


async def test_a_file_the_app_holds_gets_a_copy_and_the_truth(tmp_path, monkeypatch):
    src = sales(tmp_path / "sales 2026.xlsx")
    before = src.read_bytes()

    def held(tmp: Path, original: Path) -> None:
        raise PermissionError(13, "The process cannot access the file because it is being used by another process")

    monkeypatch.setattr(ledger_inplace, "_put", held)
    r = await run_ledger("add it on this file", files=[str(src)], ask=ask, in_place=True, backups=tmp_path / "b")
    copy = tmp_path / "sales 2026 (edited by Pyxi).xlsx"
    assert r.outputs == [str(copy)]
    assert src.read_bytes() == before  # the original is exactly as it was
    assert rows(copy) == 5
    assert sorted(p.name for p in tmp_path.iterdir() if p.is_file()) == [copy.name, src.name]
    [saved] = r.kept
    assert not saved.in_place and saved.why == "locked"
    assert ledger_inplace.sentences(r.outputs, r.kept, True) == [
        "sales 2026.xlsx is open and locked by the app, so the change is in the copy "
        "sales 2026 (edited by Pyxi).xlsx, beside it. Close the file and ask again, and I'll put it "
        "in the original."
    ]


async def test_a_file_open_for_writing_elsewhere_is_seen_before_anything_is_written(tmp_path, monkeypatch):
    src = sales(tmp_path / "sales.xlsx")
    monkeypatch.setattr(ledger_inplace, "_held", lambda original: "locked")
    r = await run_ledger("in this file", files=[str(src)], ask=ask, in_place=True, backups=tmp_path / "b")
    assert r.outputs == [str(tmp_path / "sales (edited by Pyxi).xlsx")]
    assert not (tmp_path / "b").exists()  # nothing was about to change, so no backup was needed
    assert rows(src) == 4 and r.kept[0].why == "locked"


async def test_a_read_only_file_says_read_only(tmp_path):
    src = sales(tmp_path / "sales.xlsx")
    src.chmod(0o444)
    try:
        r = await run_ledger("in this file", files=[str(src)], ask=ask, in_place=True, backups=tmp_path / "b")
    finally:
        src.chmod(0o666)
    assert rows(src) == 4 and r.kept[0].why == "read_only"
    [line] = ledger_inplace.sentences(r.outputs, r.kept)
    assert line.startswith("sales.xlsx is read-only, so the change is in the copy sales (edited by Pyxi).xlsx")


async def test_no_backup_means_the_original_is_left_alone(tmp_path, monkeypatch):
    src = sales(tmp_path / "sales.xlsx")

    def full(original: Path, folder: Path) -> Path:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(ledger_inplace, "keep_backup", full)
    r = await run_ledger("in this file", files=[str(src)], ask=ask, in_place=True, backups=tmp_path / "b")
    assert rows(src) == 4 and r.kept[0].why == "no_backup"
    [line] = ledger_inplace.sentences(r.outputs, r.kept)
    assert line == (
        "I couldn't keep a safety copy of sales.xlsx, so I left it alone. The change is in the "
        "copy sales (edited by Pyxi).xlsx, beside it."
    )


async def test_a_word_file_is_changed_itself_too(tmp_path):
    src = tmp_path / "letter.docx"
    doc = Document()
    doc.add_paragraph("Dear Rosa Example,")
    doc.save(str(src))
    reply = json.dumps({"edits": [{"file": 0, "op": "add_paragraph", "text": "Yours, Ilan Sample"}]})

    async def ask_doc(system: str, prompt: str) -> tuple[str, float]:
        return reply, 0.0

    r = await run_ledger("add a sign-off in this file", files=[str(src)], ask=ask_doc, in_place=True, backups=tmp_path / "b")
    assert r.outputs == [str(src)] and r.kept[0].in_place
    assert [p.text for p in Document(str(src)).paragraphs][-1] == "Yours, Ilan Sample"
    assert len(list((tmp_path / "b").iterdir())) == 1


async def test_without_the_wish_it_is_a_copy_as_before(tmp_path):
    src = sales(tmp_path / "sales.xlsx")
    before = src.read_bytes()
    r = await run_ledger("add a total row", files=[str(src)], ask=ask)
    assert r.outputs == [str(tmp_path / "sales (edited by Pyxi).xlsx")] and not r.kept
    assert src.read_bytes() == before
    # Even with a backups folder to hand, nothing is written over unasked.
    r = await run_ledger("add a total row", files=[str(src)], ask=ask, backups=tmp_path / "b")
    assert r.outputs == [str(tmp_path / "sales (edited by Pyxi) (2).xlsx")] and not r.kept
    assert src.read_bytes() == before and not (tmp_path / "b").exists()


# ---------------------------------------------------------------------------- which file "this file" is
def test_a_copy_leads_back_to_the_file_it_was_made_from(tmp_path):
    src = sales(tmp_path / "sales.xlsx")
    copy = sales(tmp_path / "sales (edited by Pyxi).xlsx")
    second = sales(tmp_path / "sales (edited by Pyxi) (2).xlsx")
    elsewhere = tmp_path / "out"
    elsewhere.mkdir()
    far = sales(elsewhere / "report (edited by Pyxi).xlsx")
    origin = sales(tmp_path / "report.xlsx")
    jobs = [
        SimpleNamespace(files=[str(src)], outputs=[str(copy)], ended_at=time.time() - 60),
        SimpleNamespace(files=[str(copy)], outputs=[str(second)], ended_at=time.time() - 30),
        SimpleNamespace(files=[str(origin)], outputs=[str(far)], ended_at=time.time() - 10),
    ]
    assert ledger_inplace.original_of(copy, jobs) == src
    assert ledger_inplace.original_of(second, jobs) == src  # a copy of a copy: all the way back
    assert ledger_inplace.original_of(far, jobs) == origin  # saved in another folder: the job knows
    assert ledger_inplace.original_of(src, jobs) == src  # not a copy at all
    assert ledger_inplace.original_of(copy) == src  # no job remembers: the file of that name beside it
    assert ledger_inplace.original_of(far) == far  # nothing says where it came from: left as it is
    lone = sales(elsewhere / "plan (edited by Pyxi).xlsx")
    assert ledger_inplace.original_of(lone, jobs) == lone


def test_only_a_copy_whose_original_is_there_too_is_passed_over():
    names = ["sales.xlsx", "sales (edited by Pyxi).xlsx", "sales (edited by Pyxi) (2).xlsx", "plan (edited by Pyxi).xlsx"]
    assert ledger_inplace.without_copies(names) == ["sales.xlsx", "plan (edited by Pyxi).xlsx"]
    assert ledger_inplace.without_copies(["a.xlsx", "b.xlsx"]) == ["a.xlsx", "b.xlsx"]


async def test_with_the_file_and_its_copy_both_open_this_file_is_the_file(tmp_path, monkeypatch):
    src = sales(tmp_path / "sales.xlsx")
    copy = sales(tmp_path / "sales (edited by Pyxi).xlsx")
    monkeypatch.setattr(opendoc, "recent_folder", lambda: tmp_path / "none")
    monkeypatch.setattr(opendoc, "_titles", lambda brain: ["SomeOffice"])
    monkeypatch.setattr(opendoc, "_open_programs", lambda: [])
    monkeypatch.setattr(opendoc, "app_records", lambda process: [src, copy])
    brain = SimpleNamespace(
        jobs=SimpleNamespace(jobs={}),
        _ctx=SimpleNamespace(window=SimpleNamespace(title="SomeOffice", process="someoffice.exe")),
    )
    assert await opendoc.find(brain) is None  # two files open and nothing says which: it asks
    assert sorted(opendoc.last(brain).choices) == sorted([src.name, copy.name])
    assert await opendoc.find_original(brain) == src


# ---------------------------------------------------------------------------- the whole road
def _on_screen(monkeypatch, path_of):
    async def found(brain, kinds=opendoc.ALL):
        return path_of()

    monkeypatch.setattr(opendoc, "find", found)


async def test_this_file_not_a_separate_file_after_a_copy_changes_the_original(settings, tmp_path, monkeypatch):
    """The live exchange, start to finish."""
    brain, _ = make_brain(settings, llm=Script(TOTALS, TOTALS))
    src = sales(tmp_path / "Example test 2 - sales 2026.xlsx")
    copy = tmp_path / "Example test 2 - sales 2026 (edited by Pyxi).xlsx"
    front = [src]
    _on_screen(monkeypatch, lambda: front[0])

    brain._user_text = "Add a total row at the bottom."
    note = await filework.handle(brain, "edit_document", {"task": "Add a total row at the bottom"})
    assert "changed copy is saved beside it" in note
    await brain.jobs.wait_all()
    [first] = [j for j in brain.jobs.jobs.values() if j.agent_id == "ledger"]
    assert first.status == "done", first.summary
    assert first.outputs == [str(copy)] and rows(src) == 4
    assert f"Saved as {copy.name}, beside the original." in first.summary
    assert first.summary.endswith(ledger_inplace.OFFER)  # the first time, the other way is offered

    # The copy is what is in front now (or what the model names): "this file" is still the file.
    front[0] = copy
    brain._user_text = "I want you to add it on this file, not a separate file. Can you do that?"
    note = await filework.handle(brain, "edit_document", {"task": "Add a total row at the bottom"})
    assert f"changing {src.name} itself, not a copy" in note and "promises neither" in note
    await brain.jobs.wait_all()
    [second] = [j for j in brain.jobs.jobs.values() if j.agent_id == "ledger" and j.id != first.id]
    assert second.status == "done", second.summary
    assert second.files == [str(src)] and second.outputs == [str(src)]
    assert rows(src) == 5 and load_workbook(src)["Sales"]["A5"].value == "Total"
    assert sorted(p.name for p in tmp_path.iterdir() if p.suffix == ".xlsx") == sorted([src.name, copy.name])  # no (2)
    assert f"Changed {src.name} itself (a copy of how it was is kept in Pyxi's backups)." in second.summary
    assert "open it again to see the change" in second.summary
    assert "Saved as" not in second.summary and ledger_inplace.OFFER not in second.summary
    [kept] = list((settings.data_dir / "backups").iterdir())
    assert rows(kept) == 4
    assert second.data["same_file"][0]["in_place"] == "yes"
    for text in (note, first.summary, second.summary):
        assert "—" not in text and "–" not in text


async def test_a_named_copy_is_not_this_file_either(settings, tmp_path):
    """The model passes the copy's path as the file: the change still goes to the original."""
    brain, _ = make_brain(settings, llm=Script(TOTALS, TOTALS))
    src = sales(tmp_path / "sales.xlsx")
    await filework.handle(brain, "edit_document", {"task": "add a total row", "files": [str(src)]})
    await brain.jobs.wait_all()
    copy = tmp_path / "sales (edited by Pyxi).xlsx"
    assert copy.is_file()
    brain._user_text = "yes"
    note = await filework.handle(
        brain, "edit_document", {"task": "Add the total row in the same file, not a copy", "files": [str(copy)]}
    )
    assert "changing sales.xlsx itself" in note
    await brain.jobs.wait_all()
    last = sorted(brain.jobs.jobs.values(), key=lambda j: j.created_at)[-1]
    assert last.status == "done", last.summary
    assert last.outputs == [str(src)] and rows(src) == 5
    assert not (tmp_path / "sales (edited by Pyxi) (2).xlsx").exists()
    # Not known to be on screen: the reload line is said as an "if".
    assert "If it is open, close it without saving and open it again to see the change." in last.summary


async def test_a_locked_file_ends_the_job_with_the_copy_named(settings, tmp_path, monkeypatch):
    brain, _ = make_brain(settings, llm=Script(TOTALS))
    src = sales(tmp_path / "sales.xlsx")
    _on_screen(monkeypatch, lambda: src)

    def held(tmp: Path, original: Path) -> None:
        raise PermissionError(13, "in use")

    monkeypatch.setattr(ledger_inplace, "_put", held)
    brain._user_text = "add a total row on this file, not a copy"
    await filework.handle(brain, "edit_document", {"task": "add a total row"})
    await brain.jobs.wait_all()
    [job] = [j for j in brain.jobs.jobs.values() if j.agent_id == "ledger"]
    assert job.status == "done", job.summary
    assert job.outputs == [str(tmp_path / "sales (edited by Pyxi).xlsx")] and rows(src) == 4
    assert (
        "sales.xlsx is open and locked by the app, so the change is in the copy "
        "sales (edited by Pyxi).xlsx, beside it." in job.summary
    )
    assert "Close the file and ask again, and I'll put it in the original." in job.summary
    assert "Changed sales.xlsx itself" not in job.summary
    assert job.data["same_file"][0]["why"] == "locked"


async def test_the_default_is_still_a_copy_and_the_offer_is_made_once(settings, tmp_path):
    brain, _ = make_brain(settings, llm=Script(TOTALS, TOTALS, TOTALS))
    src = sales(tmp_path / "sales.xlsx")
    before = src.read_bytes()
    summaries = []
    for _ in range(2):
        note = await filework.handle(brain, "edit_document", {"task": "add a totals row", "files": [str(src)]})
        assert "Ledger is on it" in note
        await brain.jobs.wait_all()
        summaries.append(sorted(brain.jobs.jobs.values(), key=lambda j: j.created_at)[-1].summary)
    assert src.read_bytes() == before and not (settings.data_dir / "backups").exists()
    assert "Saved as sales (edited by Pyxi).xlsx, beside the original." in summaries[0]
    assert summaries[0].endswith(ledger_inplace.OFFER)
    assert "Saved as sales (edited by Pyxi) (2).xlsx, beside the original." in summaries[1]
    assert ledger_inplace.OFFER not in summaries[1]
    # Asked for as a copy: a copy, and nothing offered.
    (settings.data_dir / ledger_inplace.TOLD).unlink()
    brain._user_text = "add a totals row and save it as a copy"
    await filework.handle(brain, "edit_document", {"task": "add a totals row", "files": [str(src)]})
    await brain.jobs.wait_all()
    last = sorted(brain.jobs.jobs.values(), key=lambda j: j.created_at)[-1]
    assert last.params.get("in_place") is False and ledger_inplace.OFFER not in last.summary
    assert src.read_bytes() == before


async def test_a_job_started_without_the_tool_reads_its_own_task(settings, tmp_path):
    """No flag on the job (a handoff, an older caller): the task's own words still count."""
    brain, _ = make_brain(settings, llm=Script(TOTALS))
    src = sales(tmp_path / "sales.xlsx")
    job = await brain.jobs.start("ledger", "Add a total row in this file, not a copy", files=[str(src)], params={"google": []})
    job = await brain.jobs.wait(job.id)
    assert job.status == "done", job.summary
    assert job.outputs == [str(src)] and rows(src) == 5
    assert "Changed sales.xlsx itself" in job.summary


async def test_this_file_is_the_one_open_in_an_app_that_shows_no_name(settings, tmp_path, monkeypatch):
    """With GenOffice open (its window is just called that), "add it on this file" was refused as
    if a new file had been asked for."""
    from pyxi import windows

    monkeypatch.setattr(windows, "available", lambda: True)
    monkeypatch.setattr(windows, "open_windows", lambda minimized=False: [(5, "GenOffice", "genoffice.exe")])
    brain, _ = make_brain(settings, llm=Script(TOTALS))
    src = sales(tmp_path / "Sales 2026.xlsx")
    _on_screen(monkeypatch, lambda: src)
    brain._user_text = "Add a total row on this file, not a separate file."
    note = await filework.handle(brain, "edit_document", {"task": "Add a total row at the bottom"})
    assert f"changing {src.name} itself" in note
    await brain.jobs.wait_all()
