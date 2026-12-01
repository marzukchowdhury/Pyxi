"""How background jobs are reported, after the live test of 1 December.

Four things the founder saw and heard that day, each from Pyxi's own record of the session:

* a pivot table, a totals row and a chart were each only "Ledger's done." (8);
* a notice said the same sentence twice, as its line and as its list (17);
* the task tray showed the instruction Pyxi wrote for Ledger, word for word (18);
* "Ledger couldn't finish that. Google said 400: This operation is not supported for this
  document..." was shown and read out (19).

No model, no network. Names and addresses here are made up.
"""

from __future__ import annotations

import json
import re

import httpx
import pytest

from pyxi import plainwords as pw
from pyxi.agents.jobs import Job, describe_failure, job_title, made_line, said_once
from pyxi.companion import answers
from pyxi.companion.brain import Brain, friendly_error
from pyxi.connectors.google import google_error
from test_answer_card import make_brain, settle
from test_finished_jobs import spoken

LINK = "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcdEFG/edit"
NOTE = (
    " (The user is in Canada: prices are in Canadian dollars, written CA$. Say which money a "
    "price column is in, in its heading, and never call a price US$ unless it came from a US "
    "shop.)"
)
# What must never be read or heard: a provider's status, Python's names, an API's address, a blob.
RAW = re.compile(
    r"said \d{3}|\b[45]\d\d\b|Error\b|Exception|Traceback|googleapis|https?://|[{}\[\]]|"
    r"Drive API|Office file|not supported for this document|—"
)


@pytest.fixture(autouse=True)
def no_wait_for_silence(monkeypatch):
    monkeypatch.setattr(Brain, "QUIET_BEFORE_SPEAKING_S", 0.0)


def ledger_job(brain: Brain, changes: list[str], summary: str = "", **over) -> Job:
    job = Job(
        agent_id="ledger",
        agent_name="Ledger",
        role="documents",
        task="On Sheet1, make a pivot table of the sales by region.",
        status="done",
        summary=summary or "; ".join(changes) + f". Edited in Google (File > Version history has the old one): {LINK}",
        data={"changes": changes, "notes": [], "links": [LINK], "outputs": [], "edited": []},
        **over,
    )
    brain.jobs.jobs[job.id] = job
    return job


def plain(line: str) -> str:
    assert line and not RAW.search(line), line
    assert line[0].isupper() and line.rstrip()[-1] in ".?", line
    return line


# ------------------------------------------------------------------ 8: what was made, and where
PIVOT = "Made a pivot table beside the data on Sheet1, from H1: sum of Revenue (CA$) by Region"
TOTAL = "Added a Total row (row 8) on Sheet1: Units 61, Revenue (CA$) 5,480"
CHART = "Added a bar chart of Revenue (CA$) by Region on Sheet1"


@pytest.mark.parametrize(
    "changes,line",
    [
        ([PIVOT], "The pivot is on Sheet1, starting at H1."),
        (["Made a pivot table on tab Pivot: sum of Sales by Region"], "The pivot is on the Pivot tab."),
        (["Set 4 cells on Sheet1", TOTAL], "The total row is row 8 on Sheet1."),
        ([CHART], "The bar chart is on Sheet1."),
        (["Added a pie chart of Units by Product on Q1 Sales"], "The pie chart is on Q1 Sales."),
        # The same edits when they also say the cell, and that another one was asked for.
        (
            ["Made a pivot table beside the data on Sheet1, from K1 (H1 was asked for, but something is there already): sum of Sales by Region"],
            "The pivot is on Sheet1, starting at K1.",
        ),
        (["Made a pivot table on Pivot, at A1: sum of Sales by Region"], "The pivot is on Pivot, starting at A1."),
        (
            ["Added a line chart of Sales by Month on Sheet1, at H10 (J2 was asked for, but something is there already)"],
            "The line chart is on Sheet1, at H10.",
        ),
        (
            ["Added a bar chart of Sales by Region on Totals. Region repeats down the column, so the bars are its totals on a new sheet"],
            "The bar chart is on Totals.",
        ),
        (["Set 21 cells on Data", "Added tab Summary"], "The new tab is Summary."),
        (["Formatted A1:F1 on Sheet1"], "Formatted A1:F1 on Sheet1."),
        (["Set 4 cells on Sheet1", "Formatted A1:F1 on Sheet1"], "Set 4 cells on Sheet1, and 1 more change."),
    ],
)
async def test_a_finished_sheet_job_says_what_was_made_and_where(settings, changes, line):
    """Live: "Ledger's done." three times, for a pivot, a totals row and a chart."""
    brain, rec = make_brain(settings)
    await brain._job_done(ledger_job(brain, changes))
    await settle(brain)
    assert spoken(rec) == line
    assert len(line) <= 60 and line.count(".") == 1  # one short sentence


async def test_the_spoken_line_is_one_thing_never_the_list_of_edits(settings):
    """13 November's fix survives: "It's all the same thing again and again. When you're done
    with the work, just tell that you're done." One sentence about where to look is said;
    the edits themselves stay on the notice."""
    brain, rec = make_brain(settings)
    job = ledger_job(brain, ["Set 21 cells on Sheet1", PIVOT, CHART, "Formatted A1:F1 on Sheet1"])
    await brain._job_done(job)
    await settle(brain)
    assert spoken(rec) == "The pivot is on Sheet1, starting at H1."
    assert "Set 21 cells" not in spoken(rec) and "chart" not in spoken(rec)


def test_a_file_that_was_made_says_its_name_and_folder(tmp_path):
    folder = tmp_path / "Downloads"
    made = Job(agent_id="pixel", agent_name="Pixel", role="files", task="Turn it into a PDF", status="done")
    made.outputs = [str(folder / "Trip plan.pdf")]
    assert made_line(made) == "Trip plan.pdf is in your Downloads folder."
    made.outputs = [str(folder / "page-1.png"), str(folder / "page-2.png")]
    assert made_line(made) == "2 files are in your Downloads folder."
    # Ledger's copy of a workbook: the thing it made, and the file it is in.
    book = Job(agent_id="ledger", agent_name="Ledger", role="documents", task="Pivot it", status="done")
    book.outputs = [str(folder / "Sales (edited by Pyxi).xlsx")]
    book.data = {"changes": ["Made a pivot on sheet Pivot: sum of Sales by Region, 4 groups"]}
    assert made_line(book) == "The pivot is on the Pivot sheet, in Sales (edited by Pyxi).xlsx."
    line = answers.spoken_line(
        "Ledger", ok=True, title="Ledger finished", summary="x", on_card=False, role="documents", made=made_line(book)
    )
    assert line == made_line(book)
    assert "\\" not in line and "/" not in line and str(tmp_path) not in line  # never a path aloud


def test_a_job_that_recorded_nothing_is_still_only_done():
    job = Job(agent_id="ledger", agent_name="Ledger", role="documents", task="x", status="done")
    assert made_line(job) == ""
    line = answers.spoken_line("Ledger", ok=True, title="Ledger finished", summary="", on_card=False, role="documents")
    assert line == "Ledger's done."
    # Not for a job that failed, and not for a teammate whose answer is the point.
    job.status = "failed"
    job.data = {"changes": [PIVOT]}
    assert made_line(job) == ""
    scout = Job(agent_id="scout", agent_name="Scout", role="browser", task="x", status="done", outputs=["a.pdf"])
    assert made_line(scout) == ""


# ------------------------------------------------------------------ 17: said once on a notice
async def test_a_notice_never_lists_the_sentence_it_has_just_said(settings):
    """Live: "Formatted A1:F1 on Sheet1." and, under it, "Formatted A1:F1 on Sheet1"."""
    brain, rec = make_brain(settings)
    await brain._job_done(ledger_job(brain, ["Formatted A1:F1 on Sheet1"]))
    await settle(brain)
    [ready] = rec.of("job_ready")
    assert ready["body"] == "Formatted A1:F1 on Sheet1."
    assert ready["changes"] == []
    assert rec.of("answer") == []  # and no second copy on a card either


async def test_a_list_that_adds_something_stays(settings):
    brain, rec = make_brain(settings)
    changes = ["Added a paragraph", "Added a paragraph", "Added a paragraph"]
    job = ledger_job(brain, changes, summary="Added 3 paragraphs. Saved as Letter (edited by Pyxi).docx, beside the original.")
    await brain._job_done(job)
    await settle(brain)
    [ready] = rec.of("job_ready")
    assert ready["changes"] == changes


async def test_any_notice_drops_a_detail_that_is_its_title_again(settings):
    brain, rec = make_brain(settings)
    await brain._notify("n1", ok=True, title="3 files renamed.", body="3 files renamed", changes=["3 Files renamed!"])
    await brain._notify("n2", ok=True, title="Reminder", body="Call Dana at 3", changes=["Bring the forms"])
    first, second = rec.of("job_ready")
    assert (first["title"], first["body"], first["changes"]) == ("3 files renamed.", "", [])
    assert (second["body"], second["changes"]) == ("Call Dana at 3", ["Bring the forms"])


def test_said_once_compares_words_not_punctuation():
    assert said_once("Ledger finished", "Formatted A1:F1 on Sheet1.", ["formatted a1:f1 on sheet1"]) == (
        "Formatted A1:F1 on Sheet1.",
        [],
    )
    body, lines = said_once("Ledger finished", "Set 4 cells on Sheet1; made a chart.", ["Set 4 cells on Sheet1", "Froze 1 row"])
    assert lines == ["Set 4 cells on Sheet1", "Froze 1 row"] and body  # one new line keeps the list


# ------------------------------------------------------------------ 18: a job's own title
INSTRUCTIONS = [
    (
        "Format the heading row A1:F1 (Date, Region, Product, Units, Unit price (CA$), Revenue (CA$)) "
        "as bold with red text (font colour red, #FF0000). Leave the data rows unchanged." + NOTE,
        "Format heading row A1:F1 as bold",
    ),
    (
        "On the open Google Sheet (Sheet1), the data is in A1:F7 with headers Date, Region, Product. "
        "Make a pivot table of this data placed beside the data on the same sheet (for example "
        "starting at column H). Rows: Region. Values: sum of Revenue (CA$).",
        "Make pivot table of data",
    ),
    (
        'On Sheet1, add a totals row directly under the data (row 8). Label A8 "Total". Put '
        "=SUM(D2:D7) in D8 (Units). Make row 8 bold.",
        "Add totals row directly under data",
    ),
    (
        "On Sheet1 of this Google Sheet, add a bar chart of the sample sales data: Revenue (CA$) by "
        "Region, using the data in A1:F7." + NOTE,
        "Add bar chart of sample sales data",
    ),
    (
        "Do not change anything. Read-only answer needed: total of Unit price times Units (less "
        "Discount %) for rows where Rep is Robin and Paid is Yes. Report the total in CA$." + NOTE,
        "Total of Unit price times Units",
    ),
    (
        "Read-only answer needed, do not change anything. The sheet 'Orders' open in the window has "
        "columns: Order ID, Date, Region. Determine which month had the lowest total Revenue (group "
        "by month of Date). Report the month name.",
        "Determine which month had lowest total Revenue",
    ),
    ("On Amazon.ca, compare the IKEA tables and find the best value.", "Compare IKEA tables and find best value"),
]


@pytest.mark.parametrize("task,title", INSTRUCTIONS)
def test_a_job_has_a_short_title_of_its_own(task, title):
    """Live: the tray showed "Do not change anything. Read-only answer needed..." and "(The
    user is in Canada: prices are in Canadian dollars...)"."""
    got = job_title(task)
    assert got == title
    assert 3 <= len(got.split()) <= 7 and got[0].isupper() and not got.endswith(".")
    for told in ("Do not", "Read-only", "The user is in", "(", "Leave the"):
        assert told not in got


def test_words_that_are_already_a_title_stay_as_they_are():
    for own in (
        "Explaining your Maplewave bill",
        "Receipts to a spreadsheet: October",
        "Looking for subscriptions in your mail",
        "Meeting notes (live)"[:13],
        "Timer, 5 minutes: tea",
    ):
        assert job_title(own) == own
    # The tray words these three itself, from the line that names them.
    assert job_title("Check in: Skyward Air SK 482\nBooking reference on file.") == "Check in: Skyward Air SK 482"
    assert job_title("Go to the clinic's site.\nBook: a dental cleaning") == "Book: a dental cleaning"
    assert job_title("") == ""


async def test_the_tray_is_sent_the_title_and_the_teammate_keeps_the_instruction(settings):
    """The tray, the notch and the panel all show the job record's ``task``."""
    brain, rec = make_brain(settings)
    task, title = INSTRUCTIONS[4]
    job = await brain.jobs.track("Ledger", task, role="documents")
    assert job.task == task  # what the teammate works from, and the model sees, is unchanged
    assert task[:60] in job.brief()
    [event] = rec.of("job")
    sent = event["job"]
    assert sent["task"] == sent["title"] == title
    assert sent["instruction"] == task
    for shown in (sent["task"], sent["title"]):
        assert "Do not change" not in shown and "Canada" not in shown
    # The list a window gets when it opens is the same record.
    [listed] = [j for j in brain.public_state()["jobs"] if j["id"] == job.id]
    assert listed["task"] == title and listed["instruction"] == task
    # A title the caller gives wins over the one made from the instruction.
    assert Job(agent_id="a", agent_name="A", role="files", task=task, title="Casey's total").model_dump()["task"] == "Casey's total"
    assert json.loads(Job(agent_id="a", agent_name="A", role="files", task=task).model_dump_json())["task"] == title


# ------------------------------------------------------------------ the whole job, as the app runs it
async def test_a_real_pivot_job_from_start_to_the_spoken_line(settings, tmp_path, monkeypatch):
    """A real workbook, the real Ledger and job manager (the model's one reply is scripted):
    the tray is sent the title, the notice says its sentence once, and the voice says where
    the pivot is."""
    from openpyxl import Workbook, load_workbook

    from test_connectors_and_docs import Script

    monkeypatch.setattr("pyxi.made.record", lambda *a, **k: None)
    book = tmp_path / "Sales.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "Orders"
    for row in (["Region", "Sales"], ["North", 420], ["South", 210], ["North", 480], ["West", 150]):
        ws.append(row)
    wb.save(book)
    reply = json.dumps({"edits": [{"file": 0, "op": "pivot", "sheet": "Orders", "group_by": "Region", "value": "Sales", "agg": "sum"}]})
    brain, rec = make_brain(settings, llm=Script(reply, '{"edits": []}'))
    task = "Do not change the data rows. On the Orders sheet, make a pivot table of the sales by region." + NOTE
    job = await brain.jobs.start("ledger", task, files=[str(book)])
    job = await brain.jobs.wait(job.id)
    await settle(brain)
    assert job.status == "done", job.summary
    assert job.task == task  # Ledger was handed the instruction, whole
    sent = [e["job"] for e in rec.of("job")]
    assert {j["task"] for j in sent} == {"Make pivot table of sales by region"}
    [out] = job.outputs
    assert "Pivot" in load_workbook(out).sheetnames
    [ready] = rec.of("job_ready")
    assert ready["ok"] and ready["files"] == [out]
    above = f"{ready['title']} {ready['body']}".lower()
    assert not any(str(c).lower().rstrip(".") in above for c in ready["changes"])
    assert spoken(rec) == "The pivot is on the Pivot sheet, in Sales (edited by Pyxi).xlsx."


# ------------------------------------------------------------------ 19: no raw error, anywhere
OFFICE_400 = (
    "This operation is not supported for this document. The document must not be an Office "
    "file. Please use the Drive API to access this file."
)
RAW_FAILURES = [
    google_error(400, json.dumps({"error": {"code": 400, "message": OFFICE_400, "status": "FAILED_PRECONDITION"}})),
    google_error(400, json.dumps({"error": {"message": "Unable to parse range: Sheet9!A1:B2"}})),
    google_error(403, json.dumps({"error": {"message": "The caller does not have permission"}})),
    google_error(404, json.dumps({"error": {"message": "Requested entity was not found."}})),
    google_error(429, json.dumps({"error": {"message": "Quota exceeded for quota metric 'Read requests'"}})),
    google_error(503, json.dumps({"error": {"message": "The service is currently unavailable."}})),
    "Notion said 400: {\"object\": \"error\", \"message\": \"body failed validation\"}",
    "Notion said 502: Bad Gateway",
    "HTTPStatusError: Client error '404 Not Found' for url 'https://sheets.googleapis.com/v4/spreadsheets/1AbC'",
    "Client error '429 Too Many Requests' for url 'https://api.example.com/v1/items'",
    "Server error '500 Internal Server Error' for url 'https://api.example.com/v1/items'",
    "httpx.ReadTimeout: timed out",
    "ConnectError: [Errno 11001] getaddrinfo failed",
    "PermissionError: [Errno 13] Permission denied: 'C:\\\\Users\\\\dana\\\\Documents\\\\Budget.xlsx'",
    "FileNotFoundError: [Errno 2] No such file or directory: 'C:\\\\Users\\\\dana\\\\Budget.xlsx'",
    "KeyError: 'sheetId'",
    'Traceback (most recent call last):\n  File "ledger.py", line 3163, in run_ledger\nValueError: bad',
    '{"error": {"code": 400, "message": "Invalid requests[0].updateCells", "status": "INVALID_ARGUMENT"}}',
    "The request failed with status code 500",
]


@pytest.mark.parametrize("raw", RAW_FAILURES)
def test_every_failure_text_becomes_one_plain_line(raw):
    line = plain(pw.for_person(raw))
    assert "dana" not in line
    assert re.search(r"(?i)\b(ask|try|check|press|choose|close|tell me|restart|sign)", line), line  # what to do next
    # The same through the three doors a failure comes in by.
    assert plain(describe_failure(RuntimeError(raw)))
    assert plain(friendly_error(RuntimeError(raw)))

    class LedgerError(Exception):
        pass

    assert plain(describe_failure(LedgerError(raw)))


def test_the_plain_line_matches_the_failure():
    assert pw.for_person(RAW_FAILURES[0]) == pw.OFFICE_IN_GOOGLE
    assert pw.for_person(RAW_FAILURES[1]) == pw.GOOGLE_REJECTED
    assert pw.for_person(RAW_FAILURES[2]) == pw.GOOGLE_NOT_YOURS
    assert pw.for_person(RAW_FAILURES[4]) == pw.GOOGLE_BUSY
    assert pw.for_person(RAW_FAILURES[5]) == pw.GOOGLE_DOWN
    assert pw.for_person(RAW_FAILURES[8]) == pw.GOOGLE_NOT_YOURS  # Google's 404, from the HTTP client
    assert pw.for_person(RAW_FAILURES[9]).startswith("That service is asking me to slow down")
    assert "internet connection" in pw.for_person(RAW_FAILURES[12])
    assert pw.for_person(RAW_FAILURES[13]).startswith("Windows won't let me open or save Budget.xlsx")
    assert pw.for_person(RAW_FAILURES[15]) == pw.UNKNOWN
    assert pw.for_person(httpx.ReadTimeout("")) == pw.SLOW


def test_pyxis_own_words_pass_untouched_and_the_raw_text_is_only_logged(caplog):
    for own in (
        "That sheet is view only.",
        "Budget 2026.xlsx is locked. Close it in Excel, then ask again.",
        "I couldn't reach the airline's site. Sam said 200 people were ahead of him in the queue.",
        pw.GOOGLE_PERMISSION,
        pw.UNKNOWN,
        "",
    ):
        assert pw.for_person(own) == own
    # Their own sentence before the raw part is kept; the raw part goes to the log.
    with caplog.at_level("INFO", logger="pyxi.plainwords"):
        line = pw.for_person("The pivot didn't work. " + RAW_FAILURES[1])
    assert line == "The pivot didn't work. " + pw.GOOGLE_REJECTED
    assert "Unable to parse range" in caplog.text


async def test_a_failed_job_never_shows_or_says_the_providers_words(settings):
    """Live: "Ledger couldn't finish that. Google said 400: This operation is not supported
    for this document. The document must not be an Office file. Please use the Drive API to
    access this file." On the card, in the tray, and read out."""
    brain, rec = make_brain(settings)
    raw = f"Google said 400: {OFFICE_400}"
    job = Job(agent_id="ledger", agent_name="Ledger", role="documents", task="Add up the paid orders.", status="running")
    brain.jobs.jobs[job.id] = job
    await brain.jobs.settle(job, ok=False, summary=raw)  # the tray and the panel show this record
    [event] = rec.of("job")
    assert plain(event["job"]["summary"]) == pw.OFFICE_IN_GOOGLE
    job.summary = raw  # and were a teammate to hand the brain raw words all the same
    await brain._job_done(job)
    await settle(brain)
    [ready] = rec.of("job_ready")
    assert not ready["ok"] and plain(ready["body"])
    assert ready["body"].startswith("That's an Excel, Word or PowerPoint file open in Google's editor")
    said = plain(spoken(rec))
    assert said.startswith("Ledger couldn't finish that. That's an Excel, Word or PowerPoint file")
    for card in rec.of("answer"):  # the card that holds what the notice had to cut
        assert not re.search(r"said \d{3}|Drive API|Office file|not supported", json.dumps(card))
    assert not RAW.search(brain.history[-1][1])  # nor does a later turn get it to repeat


async def test_a_failure_notice_from_anywhere_is_plain(settings):
    brain, rec = make_brain(settings)
    await brain._notify("n1", ok=False, title="Couldn't finish that", body=RAW_FAILURES[1])
    line = await brain.failure_card(RuntimeError(RAW_FAILURES[6]))
    [ready] = rec.of("job_ready")
    assert ready["body"] == pw.GOOGLE_REJECTED
    assert plain(line) == "Notion turned that request down. Ask me again, worded another way."
    spoken_fail = answers.spoken_line(
        "Ledger", ok=False, title="Ledger couldn't finish", summary=RAW_FAILURES[10], on_card=False, role="documents"
    )
    assert plain(spoken_fail).startswith("Ledger couldn't finish that. That service is having trouble")
