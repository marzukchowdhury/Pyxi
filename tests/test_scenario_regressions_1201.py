"""Three things the scenario check found after the changes of 1 December.

1. A walk-through on a Settings page whose next row, Recovery, is under the bottom edge.
   The right step is a scroll. The new guard against scrolling to what is already in view
   refused it: "'System' is on screen now, so there is nothing to scroll for". 'System' was
   where the scroll was marked (the page's own heading), not what it was for, and the next
   step given was a click on the wrong row. The guard reads the screen for the thing being
   scrolled TO, wholly in view, and for nothing else.
2. "In Google Docs, make a heading called Weekly Report", with no Doc open: Pyxi opened a
   blank doc by its address and went on with the mouse. Work in a Google file is Ledger's,
   which makes the file itself.
3. "Turn sales.csv into an Excel file" went to Ledger through edit_document. Ledger cannot
   open a .csv at all; the conversion is Pixel's.

Every name and address here is made up.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import fake_context
from pyxi.companion import filework
from pyxi.companion.brain import scroll_words
from pyxi.companion.notes import names_more, same_thing
from pyxi.screen import UIElement
from pyxi.screen.ocr import TextLine
from test_audit_guide import Scripted, quiet
from test_brain_and_server import make_brain

BOOT = "Open UEFI firmware settings (BIOS) from Windows Recovery, without the Delete key"


def line(text: str, rect: tuple[int, int, int, int], id: int) -> TextLine:
    x, y, w, h = rect
    words = text.split()
    each = w // max(len(words), 1)
    return TextLine(text, rect, [(wd, (x + i * each, y, each - 4, h)) for i, wd in enumerate(words)], id=id)


def system_page():
    """Settings, System: the heading, the rows down to Troubleshoot, Recovery not in view."""
    ctx = fake_context(title="Settings")
    ctx.elements += [
        UIElement(45, "System", "Button", (435, 38, 65, 27), 1, 1),
        UIElement(55, "Display", "ListItem", (432, 157, 716, 51), 1, 1),
        UIElement(61, "Sound", "ListItem", (432, 208, 716, 51), 1, 1),
    ]
    ctx.text = [
        line("System", (435, 46, 63, 18), 104),
        line("Display", (477, 173, 31, 10), 115),
        line("Activation", (476, 634, 43, 8), 143),
        line("Troubleshoot", (476, 686, 58, 7), 145),
    ]
    return ctx


def marks(rec) -> list[dict]:
    return [a for e in rec.of("annotate") for a in e["annotations"]]


# ====================================================================== 1: scrolled to, or from
def test_the_words_of_a_scroll_are_the_thing_scrolled_to():
    ctx = system_page()
    # The heading's id, and a label that names what is below it: no words to look for.
    assert scroll_words(ctx, {"element_id": 45}, "System page, Recovery below") == ""
    assert scroll_words(ctx, {"element_id": 45, "quote": "System"}, "Recovery") == ""
    # A quote with an id that is no control on screen, or another control, and no label.
    assert scroll_words(ctx, {"element_id": 2376, "quote": "Troubleshoot"}, "here") == ""
    assert scroll_words(ctx, {"element_id": 2376, "quote": "Troubleshoot"}, "Troubleshoot") == ""
    assert scroll_words(ctx, {"element_id": 55, "quote": "Troubleshoot"}, "Display") == ""
    # What it always was: the quote, the row's own name, the label that is its name.
    assert scroll_words(ctx, {"quote": "Recovery"}, "Recovery") == "Recovery"
    assert scroll_words(ctx, {"quote": "Recovery"}, "here") == "Recovery"
    assert scroll_words(ctx, {"element_id": 55}, "Display") == "Display"
    assert scroll_words(ctx, {"element_id": 55}, "the Display row") == "Display"
    assert scroll_words(ctx, {"element_id": 55, "quote": "Display"}, "Display") == "Display"
    assert scroll_words(ctx, {"element_id": 145, "quote": "Troubleshoot"}, "here") == "Troubleshoot"  # a line of text


def test_a_label_that_names_more_than_the_words():
    assert names_more("System page, Recovery below", "System")
    assert names_more("Recovery", "Troubleshoot")
    assert not names_more("Recovery (scroll down)", "Recovery")
    assert not names_more("the Recovery row", "Recovery options")
    assert not names_more("the list", "Recovery") and not names_more("", "Recovery")
    assert same_thing(UIElement(1, "Recovery options", "ListItem", (0, 0, 9, 9)), "Recovery")
    assert not same_thing(UIElement(1, "System", "Button", (0, 0, 9, 9)), "Recovery")
    assert not same_thing(None, "Recovery")


@pytest.mark.parametrize(
    "step",
    [
        {"element_id": 45, "label": "System page, Recovery below"},
        {"element_id": 2376, "quote": "Troubleshoot"},
        {"element_id": 2376, "quote": "Troubleshoot", "label": "Troubleshoot"},
        {"element_id": 45, "quote": "System", "label": "Recovery"},
    ],
)
async def test_a_scroll_for_what_is_under_the_edge_is_not_refused(settings, step):
    """'System' and 'Troubleshoot' are in plain view; Recovery, which the scroll is for, is
    not. The step is marked as given, the first time."""
    scroll = [("say", {"text": "Scroll down to Recovery."}), ("guide", {"goal": BOOT, "action": "scroll", "direction": "down", **step})]
    llm = Scripted(scroll)
    brain, rec = make_brain(settings, llm=llm)
    brain.screen.ctx = system_page()
    brain.screen.foreground_title = lambda: "Settings"
    await brain.turn("how do I get to the BIOS from Windows?")
    assert not any("is on screen now" in p for p in llm.prompts)
    assert len(llm.prompts) == 1 and len(marks(rec)) == 1 and marks(rec)[0]["action"] == "scroll"
    assert brain._guide is not None and brain._guide.words == ""  # nothing to read the screen for
    quiet(brain)


async def test_a_scroll_to_a_row_that_is_wholly_in_view_is_still_sent_back(settings):
    scroll = [("say", {"text": "Scroll down to Display."}), ("guide", {"goal": BOOT, "action": "scroll", "direction": "down", "element_id": 55, "label": "Display"})]
    llm = Scripted(scroll, scroll)
    brain, _ = make_brain(settings, llm=llm)
    brain.screen.ctx = system_page()
    brain.screen.foreground_title = lambda: "Settings"
    await brain.turn("how do I get to the BIOS from Windows?")
    assert "'Display' is on screen now, so there is nothing to scroll for" in llm.prompts[1]
    quiet(brain)


def test_the_guide_tool_asks_for_a_scroll_by_its_element():
    """Today's "for a scroll, `quote` is the words you are scrolling to" stood where it read
    as another way to give a scroll: the id was left out two times in seven, and the words
    quoted were the last row in view."""
    from pyxi.companion.tools import COMPANION_TOOLS

    text = next(t.description for t in COMPANION_TOOLS if t.name == "guide")
    assert "action 'scroll' with its element_id and the direction" in text
    assert "(given with it, `quote` is the words you are scrolling to, never a row already in view)" in text


# ====================================================================== 2: a blank doc for work in one
HEADING = "In Google Docs, make a heading called Weekly Report."


def test_a_blank_google_file_is_not_opened_for_work_in_one():
    note = filework.blank_for_work("https://docs.new", HEADING)
    assert note and note.startswith("open_url: not opened") and '["new doc: <a title>"]' in note
    assert "edit_document" in note and "Never use_computer" in note
    assert '"new sheet:' in filework.blank_for_work("https://sheets.new/", "Make a table in Google Sheets of my expenses.")
    assert '"this deck"' in filework.blank_for_work("https://docs.google.com/presentation/create", "Add a slide about pricing.")
    # They asked for the blank file: it opens, as it always did.
    for asked in ("Create a new Google doc.", "Open up blank spreadsheet.", "Can you open a blank one for me?", "Open a new Google Doc and write a short welcome note for my team.", "Start a doc for my notes.", "Make me a Google Doc."):
        assert filework.blank_for_work("https://docs.new", asked) is None, asked
    assert filework.blank_for_work("https://sheets.new", "Make a spreadsheet of my monthly expenses.")  # work, and Ledger's
    # Nothing they said asks for work (a turn of Pyxi's own, "yes"), or it is another address.
    assert filework.blank_for_work("https://docs.new", "") is None
    assert filework.blank_for_work("https://docs.new", "Yes, go ahead.") is None
    assert filework.blank_for_work("https://docs.google.com/document/d/1AbCdEfGh/edit", HEADING) is None
    assert filework.blank_for_work("https://example.com/docs.new", HEADING) is None


async def test_the_brain_does_not_open_a_blank_doc_for_a_heading(settings):
    brain, rec = make_brain(settings)
    brain._user_text = HEADING
    note = await brain._quick_action("open_url", "https://docs.new")
    assert note and note.startswith("open_url: not opened") and "new doc" in note
    assert not rec.of("action")  # nothing was opened


# ====================================================================== 3: a .csv is Pixel's
class Jobs:
    """Stands in for the job manager: keeps what was started."""

    def __init__(self) -> None:
        self.started: list[dict] = []

    async def start(self, agent, task, **kw):
        self.started.append({"agent": agent, "task": task, **kw})
        return SimpleNamespace(id="job_1", agent_name=str(agent).title())


def csv_file(tmp_path: Path, name: str = "sales.csv") -> str:
    path = tmp_path / name
    path.write_bytes(b"Region,Revenue\nNorth,1200\nSouth,900\n")
    return str(path)


async def test_a_csv_handed_to_ledger_is_converted_by_pixel(settings, tmp_path):
    brain, _ = make_brain(settings)
    brain.jobs = Jobs()
    brain._user_text = "Turn sales.csv on my desktop into an Excel file."
    task = "Convert this CSV file into an Excel workbook (.xlsx) with the header row kept and column widths fitted."
    note = await filework.handle(brain, "edit_document", {"task": task, "files": [csv_file(tmp_path)]})
    [job] = brain.jobs.started
    assert job["agent"] == "pixel" and job["task"] == "csv to excel: sales.csv"
    assert job["params"]["operation"] == "csv_to_excel" and job["then"] is None
    assert [Path(f).name for f in job["files"]] == ["sales.csv"]
    assert note.startswith("Started job_1: Pixel (not Ledger)")


async def test_a_csv_into_excel_is_never_the_pdf_operation(settings, tmp_path):
    """Seen in the same check: convert_files with pdf_to_excel, on sales.csv."""
    brain, _ = make_brain(settings)
    brain.jobs = Jobs()
    await filework.handle(brain, "convert_files", {"operation": "pdf_to_excel", "files": [csv_file(tmp_path)]})
    [job] = brain.jobs.started
    assert job["task"] == "csv to excel: sales.csv" and job["params"]["operation"] == "csv_to_excel"


async def test_work_asked_on_a_csv_follows_the_conversion(settings, tmp_path):
    brain, _ = make_brain(settings)
    brain.jobs = Jobs()
    brain._user_text = "Turn sales.csv into an Excel file and add a totals row."
    note = await filework.handle(brain, "edit_document", {"task": "Add a totals row under the data.", "files": [csv_file(tmp_path)]})
    [job] = brain.jobs.started
    assert job["agent"] == "pixel" and job["params"]["operation"] == "csv_to_excel"
    assert job["then"].agent == "Ledger" and job["then"].task == "Add a totals row under the data."
    assert "goes straight to Ledger" in note


async def test_a_workbook_is_still_ledgers(settings, tmp_path):
    book = tmp_path / "budget.xlsx"
    book.write_bytes(b"PK")
    brain, _ = make_brain(settings)
    brain.jobs = Jobs()
    brain._user_text = "Add a totals row to budget.xlsx."
    await filework.handle(brain, "edit_document", {"task": "Add a totals row.", "files": [str(book)]})
    assert [j["agent"] for j in brain.jobs.started] == ["ledger"]
    # A deck made from a .csv is Ledger's build, with the file beside it.
    brain.jobs.started.clear()
    await filework.handle(brain, "edit_document", {"task": "A deck of the quarter's sales for the board, 6 slides.", "files": ["new pptx: Sales", csv_file(tmp_path)]})
    assert [j["agent"] for j in brain.jobs.started] == ["ledger"]
