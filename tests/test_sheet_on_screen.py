"""The sheet in front of them, wherever it is open (live, 1 December: seven questions about a
sheet on screen, none answered).

* an office app whose title names no file (GenOffice's is just "GenOffice"): the file's tab,
  the active one of several, and never a file that is not the one on screen
  (companion/opendoc.py);
* a Google Sheet in their browser, and an Excel file open in Google Sheets
  (companion/sheetsource.py);
* when it can't be read: the true reason and one next step, said once, and the turn ends.
"""

from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from openpyxl import Workbook
from otto.types import ToolCall
from PIL import Image, ImageDraw

from pyxi.companion import opendoc, sheetsource, specialists
from pyxi.screen.context import ScreenContext, UIElement, WindowInfo
from pyxi.screen.ocr import TextLine
from test_answer_card import Scripted, say, settle
from test_mailwatch import connected, until


def workbook(path: Path, rows: list[tuple[str, str, float]] | None = None) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "Orders"
    ws.append(["Date", "Region", "Revenue"])
    for row in rows or [("2026-01-05", "West", 540.0), ("2026-01-09", "East", 756.0), ("2026-02-02", "West", 1590.0), ("2026-03-11", "North", 1260.0)]:
        ws.append(list(row))
    wb.save(path)
    return path


def office_window(tabs: list[tuple[str, bool]], *, lit: str = "", title: str = "GenOffice", process: str = "GenOffice.exe") -> ScreenContext:
    """A window like GenOffice's, as the look at the screen gives it: the title names no
    file, and each open file is a tab along the top (a plain text, and its close button).
    ``lit``: the tab drawn on the lighter background, as the active one is."""
    img = Image.new("RGB", (1600, 900), (32, 33, 36))
    draw = ImageDraw.Draw(img)
    els = [
        UIElement(1, "Menu", "Button", (8, 6, 28, 28), 3),
        UIElement(2, "GenOffice", "Text", (82, 12, 55, 16), 5),
    ]
    x = 170
    for name, chosen in tabs:
        if name == lit:
            draw.rectangle((x - 30, 4, x + 200, 40), fill=(60, 64, 72))
        group = UIElement(len(els) + 1, "", "Group", (x - 30, 6, 240, 34), 4, chosen=chosen)
        els += [
            group,
            UIElement(group.id + 1, name, "Text", (x, 12, 150, 16), 5, group.id),
            UIElement(group.id + 2, "Close tab", "Button", (x + 180, 12, 17, 16), 5, group.id),
        ]
        x += 250
    # Further down, inside the document: a file's name in a cell is not a tab.
    els.append(UIElement(len(els) + 1, "old budget.xlsx", "Text", (300, 500, 150, 16), 9))
    return ScreenContext(time.time(), WindowInfo(title, process, (0, 0, 1600, 900), 77), els, img)


def brain_looking_at(ctx: ScreenContext, saved: list[Path] | None = None):
    jobs = {
        f"j{i}": SimpleNamespace(outputs=[str(p)], ended_at=time.time() - 30, created_at=time.time() - 40)
        for i, p in enumerate(saved or [])
    }
    return SimpleNamespace(jobs=SimpleNamespace(jobs=jobs), _ctx=ctx)


@pytest.fixture
def recent(tmp_path, monkeypatch):
    """Windows' recent list, as a plain table of name -> path for the test."""
    known: dict[str, Path] = {}
    monkeypatch.setattr(opendoc, "from_recent", lambda name, folder=None: known.get(name.casefold()))
    monkeypatch.setattr("pyxi.windows.open_windows", lambda minimized=False: [])

    def add(name: str) -> Path:
        path = workbook(tmp_path / name)
        known[name.casefold()] = path
        return path

    return add


# ------------------------------------------------------------------ item 1: the file is found
async def test_the_file_in_an_app_whose_title_names_nothing_is_found_by_its_tab(recent):
    path = recent("north - orders 2026.xlsx")
    brain = brain_looking_at(office_window([("north - orders 2026.xlsx", False)]))
    assert opendoc.named_in("GenOffice") == ""  # the title says nothing: this is what failed live
    assert await opendoc.find(brain, opendoc.SHEETS) == path
    # A name in a cell further down the window is not a tab, and is never taken for one.
    recent("old budget.xlsx")
    assert [t.name for t in opendoc.tabs_shown(brain._ctx)] == ["north - orders 2026.xlsx"]


async def test_of_several_tabs_it_is_the_active_one_and_it_asks_when_nothing_says(recent):
    a, b, c = recent("alpha.xlsx"), recent("beta.xlsx"), recent("gamma.xlsx")
    # The app says which tab is chosen.
    brain = brain_looking_at(office_window([("alpha.xlsx", False), ("beta.xlsx", True), ("gamma.xlsx", False)]))
    assert await opendoc.find(brain, opendoc.SHEETS) == b
    # It doesn't (GenOffice's tabs are plain boxes): the one on the lit background.
    brain = brain_looking_at(office_window([("alpha.xlsx", False), ("beta.xlsx", False), ("gamma.xlsx", False)], lit="gamma.xlsx"))
    assert await opendoc.find(brain, opendoc.SHEETS) == c
    brain = brain_looking_at(office_window([("alpha.xlsx", False), ("beta.xlsx", False)], lit="alpha.xlsx"))
    assert await opendoc.find(brain, opendoc.SHEETS) == a
    # Nothing tells them apart: no file is picked, and what it saw is kept for the asking.
    brain = brain_looking_at(office_window([("alpha.xlsx", False), ("beta.xlsx", False)]))
    assert await opendoc.find(brain, opendoc.SHEETS) is None
    assert opendoc.last(brain).choices == ["alpha.xlsx", "beta.xlsx"]


async def test_a_file_that_is_not_the_one_on_screen_is_never_picked(recent, tmp_path):
    other = workbook(tmp_path / "something else.xlsx")
    # The tab names a file that can't be found: not the workbook a teammate saved a minute
    # ago instead (before, find() fell back to that one whatever was on screen).
    brain = brain_looking_at(office_window([("quarter three.xlsx", False)]), saved=[other])
    assert await opendoc.find(brain, opendoc.SHEETS) is None
    assert opendoc.last(brain).seen == "quarter three.xlsx"
    # A file named on a web page is not a file open on this PC.
    recent("attachment.xlsx")
    page = office_window([("attachment.xlsx", False)], title="Inbox - Mail", process="firefox.exe")
    assert opendoc.tabs_shown(page) == []
    # A Google Sheet in front: a file of the same name on this PC may be an older copy.
    recent("sales.xlsx")
    web = office_window([], title="sales.xlsx - Google Sheets", process="firefox.exe")
    assert await opendoc.find(brain_looking_at(web, saved=[other]), opendoc.SHEETS) is None
    assert opendoc.last(brain_looking_at(web)).web == "" and (await opendoc.locate(brain_looking_at(web))).web


async def test_the_tab_is_read_off_the_picture_when_the_window_gives_no_controls(recent):
    path = recent("north orders 2026.xlsx")
    ctx = office_window([])
    ctx.elements = []
    ctx.text = [TextLine("GenOffice north orders 2026.xlsx x", (82, 12, 400, 16)), TextLine("totals.xlsx", (300, 600, 90, 16))]
    assert await opendoc.find(brain_looking_at(ctx), opendoc.SHEETS) == path


async def test_where_the_name_is_found_on_disk(tmp_path, monkeypatch):
    monkeypatch.setattr(opendoc, "from_recent", lambda name, folder=None: None)
    monkeypatch.setattr("pyxi.windows.open_windows", lambda minimized=False: [])
    brain = brain_looking_at(office_window([("plan.xlsx", False)]))
    # The app's own list of what it has open (GenOffice writes one).
    folder = tmp_path / "GenOffice"
    folder.mkdir()
    mine = workbook(tmp_path / "work" / "plan.xlsx") if (tmp_path / "work").mkdir() is None else None
    (folder / "open-documents.json").write_text('{{"pid": 1, "paths": [{}, "C:/gone/away.xlsx"]}}'.format(__import__("json").dumps(str(mine))), encoding="utf-8")
    assert opendoc.genoffice_open(folder) == [mine]
    monkeypatch.setattr(opendoc, "app_records", lambda process: opendoc.genoffice_open(folder) if "genoffice" in process.lower() else [])
    assert await opendoc.find(brain, opendoc.SHEETS) == mine
    # That list alone is enough when the window could not be read at all.
    bare = office_window([])
    bare.elements = []
    assert await opendoc.find(brain_looking_at(bare), opendoc.SHEETS) == mine
    # The usual folders: one file of that name is it; one in two places is not guessed between.
    monkeypatch.setattr(opendoc, "app_records", lambda process: [])
    desk, docs = tmp_path / "Desktop", tmp_path / "Documents"
    desk.mkdir(), docs.mkdir()
    monkeypatch.setattr(opendoc, "usual_folders", lambda: [desk, docs])
    assert await opendoc.find(brain, opendoc.SHEETS) is None
    on_desk = workbook(desk / "plan.xlsx")
    assert await opendoc.find(brain, opendoc.SHEETS) == on_desk
    workbook(docs / "plan.xlsx")
    assert await opendoc.find(brain, opendoc.SHEETS) is None and len(opendoc.last(brain).choices) == 2
    # Windows Search, by the exact name, when it is in none of those.
    monkeypatch.setattr(opendoc, "usual_folders", lambda: [])
    monkeypatch.setattr(opendoc, "search_by_name", lambda name, limit=5: [mine] if name == "plan.xlsx" else [])
    assert await opendoc.find(brain, opendoc.SHEETS) == mine


def test_a_name_with_a_dash_in_it_is_one_name():
    assert opendoc.names_in("north - orders 2026.xlsx - SomeOffice")[:2] == ["north - orders 2026.xlsx", "orders 2026.xlsx"]
    assert opendoc.names_in("SomeOffice Calc - [report.csv]")[-1] == "report.csv"


# ------------------------------------------------------------------ items 1 and 2, in a turn
def asks(**query) -> ToolCall:
    return ToolCall(id="a", name="ask_sheet", arguments={"op": "sum", "value": "Revenue", "by": "Region", "top": 1, **query})


async def a_turn(settings, ctx: ScreenContext, *replies):
    llm = Scripted(*replies)
    brain, rec, _ = connected(settings, [], llm=llm)
    brain.screen.ctx = ctx
    await brain.turn("which region has the most revenue?")
    await settle(brain)
    return brain, rec, llm


async def test_a_question_about_the_sheet_in_genoffice_is_answered(settings, recent):
    recent("north - orders 2026.xlsx")
    ctx = office_window([("north - orders 2026.xlsx", False)])
    brain, rec, llm = await a_turn(settings, ctx, [say("Working it out from every row."), asks()], [say("West has the most, 2,130.")])
    assert "Highest is West with 2,130" in llm.prompts[1] and "north - orders 2026.xlsx" in llm.prompts[1]
    # Item 7: the card ranks every region, with the winner marked.
    [card] = [e for e in rec.of("job_ready") if e["job_id"] == "sheet-answer"]
    assert card["changes"] == ["West: 2,130 (2 rows), highest", "North: 1,260 (1 row)", "East: 756 (1 row)"]
    assert "West has the most" in " ".join(brain._said)


async def test_a_sheet_it_cannot_read_is_said_once_with_the_true_reason(settings, recent):
    # The tab names a file that isn't anywhere Pyxi can find.
    ctx = office_window([("quarter three.xlsx", False)])
    brain, _rec, llm = await a_turn(settings, ctx, [say("Working it out from every row."), asks()], [say("Google won't let my tool read it.")])
    said = " ".join(brain._said)
    assert len(llm.prompts) == 1  # one failed attempt, then they hear something true: no second round
    assert "quarter three.xlsx" in said and "can't find where it's saved" in said
    assert "Google" not in said and "drag" not in said.lower() and "Working it out" not in said
    # Two tabs and nothing to tell them apart: it asks which, by name.
    recent("alpha.xlsx"), recent("beta.xlsx")
    ctx = office_window([("alpha.xlsx", False), ("beta.xlsx", False)])
    brain, _rec, llm = await a_turn(settings, ctx, [asks()], [say("x")])
    assert "alpha.xlsx and beta.xlsx" in " ".join(brain._said) and len(llm.prompts) == 1
    # And naming one then answers from it.
    out = await specialists.handle(brain, "ask_sheet", {"op": "count", "file": "beta.xlsx"})
    assert out.startswith("ask_sheet, from beta.xlsx")
    # Nothing open at all: it says so and what to do, and never "drag it into the chat box".
    brain, _rec, llm = await a_turn(settings, office_window([], title="Inbox - Mail", process="mail.exe"), [asks()], [say("x")])
    said = " ".join(brain._said)
    assert "can't tell which spreadsheet" in said and "drag" not in said.lower() and len(llm.prompts) == 1
    # A file that is found and won't open says which file and why.
    line = sheetsource.unreadable(Path("locked.xlsx"), PermissionError("in use"))
    assert "locked.xlsx" in line and "another program" in line and "Google" not in line


# ------------------------------------------------------------------ item 3: Google Sheets
SHEET = "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/edit?gid=7#gid=7"


def google_window(title: str) -> ScreenContext:
    return ScreenContext(time.time(), WindowInfo(f"{title} - Google Sheets — Mozilla Firefox", "firefox.exe", (0, 0, 1600, 900), 55), [], Image.new("RGB", (1600, 900)))


class Sheets:
    """Google, for these tests: one native sheet with two tabs, or an Excel file."""

    def __init__(self, office: bool = False) -> None:
        self.office, self.calls = office, []

    async def __call__(self, method: str, url: str, **kw):
        from pyxi.connectors.google import OFFICE_IN_GOOGLE, OfficeInGoogle

        self.calls.append(url)
        if self.office:
            raise OfficeInGoogle(OFFICE_IN_GOOGLE)
        if "/values/" in url:
            assert "%27Sales%27" in url  # the tab open in their browser (gid 7), not the first
            return {"values": [["Date", "Region", "Revenue (CA$)"], ["2026-11-02", "West", 540], ["2026-11-05", "East", 756], ["2026-11-14", "West", 1590]]}
        return {"properties": {"title": "Untitled spreadsheet"}, "sheets": [{"properties": {"title": "Notes", "sheetId": 0}}, {"properties": {"title": "Sales", "sheetId": 7}}]}


async def google_turn(settings, monkeypatch, title: str, office: bool, download=None):
    llm = Scripted([say("Checking the totals by region."), ToolCall(id="a", name="ask_sheet", arguments={"op": "sum", "value": "Revenue (CA$)", "by": "Region", "top": 1})], [say("West, CA$2,130.")])
    brain, rec, _ = connected(settings, [], llm=llm)
    g = brain.connectors.google
    g._api = Sheets(office)
    g.missing_scopes = lambda: []

    async def no_door(file_id):
        raise RuntimeError("Google said 404: File not found")

    g.drive_download = download or no_door

    async def link(brain, hwnd):
        return SHEET

    monkeypatch.setattr(sheetsource, "sheet_link", link)
    monkeypatch.setattr("pyxi.windows.open_windows", lambda minimized=False: [])
    brain.screen.ctx = google_window(title)
    await brain.turn("which region has the most revenue?")
    await settle(brain)
    return brain, rec, llm


async def test_a_google_sheet_in_the_browser_is_added_up_from_its_cells(settings, monkeypatch):
    _brain, rec, llm = await google_turn(settings, monkeypatch, "Untitled spreadsheet", office=False)
    assert "Highest is West with 2,130" in llm.prompts[1]
    assert "the Sales tab of the Google Sheet Untitled spreadsheet" in llm.prompts[1]
    [card] = [e for e in rec.of("job_ready") if e["job_id"] == "sheet-answer"]
    assert card["changes"] == ["West: 2,130 (2 rows), highest", "East: 756 (1 row)"]


async def test_an_excel_file_in_google_sheets_is_fetched_through_drive_when_pyxi_may(settings, monkeypatch, tmp_path):
    data = workbook(tmp_path / "made by pyxi.xlsx").read_bytes()

    async def mine(file_id):
        return data

    brain, _rec, llm = await google_turn(settings, monkeypatch, "sales-test (edited by Pyxi).xlsx", office=True, download=mine)
    assert "Highest is West with 2,130" in llm.prompts[1] and "as it is in Google Drive now" in llm.prompts[1]
    assert not [u for u in brain.connectors.google._api.calls if "sheets.googleapis" in u]  # known from its name: the Sheets door is not tried


async def test_an_excel_file_with_no_door_is_said_in_one_sentence_with_the_offer(settings, monkeypatch, tmp_path):
    brain, rec, llm = await google_turn(settings, monkeypatch, "sales-test.xlsx", office=True)
    said = " ".join(brain._said)
    assert len(llm.prompts) == 1 and "Checking the totals" not in said
    assert said == "That's an Excel file open in Google Sheets, which Google won't let me read directly. Want me to download it and answer from the download?"
    offer = sheetsource.offered(brain)
    assert offer and offer["name"] == "sales-test.xlsx" and offer["query"]["by"] == "Region"
    # "Yes": the file comes out of their own browser by Google's download address (no mouse),
    # and the question they asked is answered from it.
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    monkeypatch.setattr(sheetsource, "downloads_folder", lambda: downloads)
    opened: list[str] = []

    async def open_it(brain, url, hwnd):
        opened.append(url)
        workbook(downloads / "sales-test (1).xlsx")
        return True

    monkeypatch.setattr(sheetsource, "_open_in_their_browser", open_it)
    spoken: list[str] = []

    async def free(line, *a, **kw):
        spoken.append(line)

    brain._say_when_free = free
    assert not await sheetsource.agreed(brain, "what's the weather")
    await brain.turn("Yes, go ahead.")
    await settle(brain, 200)
    assert opened == ["https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/export?format=xlsx"]
    assert spoken and "Highest is West with 2,130" in spoken[0]
    assert len(llm.prompts) == 1 and sheetsource.offered(brain) is None  # no model call for the yes
    cards = [e for e in rec.of("job_ready") if e["job_id"] == "sheet-answer"]
    assert cards[-1]["changes"][0] == "West: 2,130 (2 rows), highest"


async def test_a_download_is_matched_by_name_and_time(tmp_path):
    old = workbook(tmp_path / "sales-test.xlsx")
    since = time.time() + 5
    assert sheetsource.new_download("sales-test.xlsx", since, tmp_path) is None  # an older copy is not it
    assert sheetsource.new_download("sales-test.xlsx", old.stat().st_mtime - 1, tmp_path) == old
    workbook(tmp_path / "other 2026 (2).xlsx")
    assert sheetsource.new_download("other 2026.xlsx", 0, tmp_path).name == "other 2026 (2).xlsx"
    assert sheetsource.new_download("other.xlsx", 0, tmp_path) is None


async def test_ledger_is_told_up_front_that_an_excel_file_in_sheets_is_not_a_google_sheet(settings, monkeypatch):
    from pyxi.companion import filework

    llm = Scripted([say("ok")])
    brain, rec, _ = connected(settings, [], llm=llm)
    g = brain.connectors.google
    g._api = Sheets(office=True)
    g.missing_scopes = lambda: []
    brain._ctx = google_window("sales-test.xlsx")
    out = await filework.handle(brain, "edit_document", {"task": "Add a totals row.", "google": [SHEET]})
    assert out.startswith("edit_document:") and "Excel file open in Google Sheets" in out and "Save as Google Sheets" in out
    assert not brain.jobs.jobs  # no job started to fail a second later with "Google said 400"
    assert (await until(rec, "job_ready", 0)) == []
