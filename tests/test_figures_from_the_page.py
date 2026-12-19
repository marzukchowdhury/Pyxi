"""The figures a table was asked for come from the page Pyxi read, in code; seasons stay
seasons; "here" is the document they last used, on any screen.

Live, 19 December: year-by-year goals and assists for a Google Doc on the other screen. The
stats page with the assists was read, but sideways and cut off after 2010; the task said
"leave the assists blank"; season totals went under calendar years; and "over here" was
taken for Notepad, then for a new spreadsheet. (Names here are made up.)"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from pyxi.agents import source_fill as sf
from pyxi.companion import filework, here, pages

ASSISTS = {2008: 18, 2009: 15, 2010: 17, 2011: 37, 2012: 22, 2013: 16, 2014: 21, 2015: 26}


def _blocks() -> list[str]:
    """A stats page's table as it is read: a block a year, two players side by side."""
    lines = []
    for y, a in ASSISTS.items():
        lines += [
            f"Club and country stats, {y} | KADE | ORLO",
            f"Appearances | {40 + y % 9} | {50 + y % 7}",
            f"Goals | {20 + y % 11} | {30 + y % 5}",
            f"Assists | {a} | {a // 2}",
            "Trophies won | League, Cup | _",
        ]
    return lines


def _task(words: str = "Kade's goals and assists for club and international, year by year") -> str:
    return (
        f"Build the table.\n\nTheir own words: \u00ab{words}\u00bb\n\n"
        "What Pyxi read for this, word for word:\nFrom https://stats.example.com/kade:\n"
        + "\n".join(sf.pivot_lines(_blocks()))
    )


def _years(cells: int = 3, fill: str = "n/a") -> list[list[str]]:
    rows = [["Year", "Club goals", "International goals", "Club assists", "International assists"][: cells + 2]]
    for y in ASSISTS:
        rows.append([str(y), "30", "4", fill, fill][: cells + 2])
    return rows


def test_a_table_read_in_blocks_becomes_one_row_a_year():
    rows = sf.pivot_lines(_blocks())
    assert rows[0].startswith("Club and country stats (year) | KADE Appearances | KADE Goals | KADE Assists")
    assert "Trophies" not in rows[0]  # a list of trophies is no column of figures
    assert rows[4].split(" | ")[:4] == ["2011", str(40 + 2011 % 9), str(20 + 2011 % 11), "37"]
    assert len(rows) == 1 + len(ASSISTS)


def test_an_assists_column_left_na_is_filled_from_the_page():
    task = _task()
    got = sf.filled(_years(), task, sf.OWN_WORDS.search(task).group(1))
    head = got[0]
    # Read only for club and country together: one column that says so, not two of n/a.
    assert head == ["Year", "Club goals", "International goals", "Assists (club and country)"]
    assert [r[3] for r in got[1:]] == [str(a) for a in ASSISTS.values()]


def test_the_figure_is_the_one_whose_table_it_is():
    """Two players on the page: the one named in their words."""
    task = _task("Orlo's assists by year")
    rows = [["Year", "Assists"], *([str(y), ""] for y in ASSISTS)]
    got = sf.filled(rows, task, "Orlo's assists by year")
    assert [r[1] for r in got[1:]] == [str(a // 2) for a in ASSISTS.values()]


def test_no_player_named_and_two_on_the_page_fills_nothing():
    rows = [["Year", "Assists"], *([str(y), ""] for y in ASSISTS)]
    got = sf.filled(rows, _task("assists by year"), "assists by year")
    assert all(r[1] == "" for r in got[1:])


def test_a_figure_they_asked_for_that_the_table_left_out_is_added():
    rows = [["Year", "Assists"], *([str(y), "1"] for y in ASSISTS)]
    got = sf.filled(rows, _task(), "Kade's goals and assists")
    assert got[0] == ["Year", "Assists", "Goals (club and country)"]
    assert got[1][2] == str(20 + 2008 % 11)


def test_a_figure_given_is_never_overwritten():
    rows = [["Year", "Assists"], *([str(y), "99"] for y in ASSISTS)]
    got = sf.filled(rows, _task(), "Kade's assists")
    assert all(r[1] == "99" for r in got[1:])


def test_a_seasons_figure_never_fills_a_calendar_year():
    task = (
        "Their own words: \u00abKade's assists by year\u00bb\nWhat Pyxi read for this:\n"
        "Season | Club | Assists\n" + "\n".join(f"{y}-{str(y + 1)[2:]} | Club | {a}" for y, a in ASSISTS.items())
    )
    rows = [["Year", "Assists"], *([str(y), "n/a"] for y in ASSISTS)]
    got = sf.filled(rows, task, "Kade's assists by year")
    assert all(r[1] == "n/a" for r in got[1:])
    # ...and a season's table is filled from it.
    seasons = [["Season", "Assists"], *([f"{y}-{str(y + 1)[2:]}", ""] for y in ASSISTS)]
    assert [r[1] for r in sf.filled(seasons, task, "Kade's assists")[1:]] == [str(a) for a in ASSISTS.values()]


def test_two_rows_of_one_year_on_the_page_give_no_figure_for_it():
    lines = _blocks()
    at = lines.index("Club and country stats, 2012 | KADE | ORLO")
    lines[at] = "Club and country stats, 2011 | KADE | ORLO"  # the page's own slip: 2011 twice
    task = "Their own words: \u00abKade's assists\u00bb\nWhat Pyxi read for this:\n" + "\n".join(sf.pivot_lines(lines))
    rows = [["Year", "Assists"], *([str(y), ""] for y in ASSISTS)]
    got = dict(sf.filled(rows, task, "Kade's assists")[1:])
    assert got["2011"] == "" and got["2012"] == "" and got["2010"] == "17"


def test_season_figures_under_years_are_labelled_as_seasons():
    rows = [["Year", "Club goals", "International goals"]]
    rows += [[str(y), f"{30 + y % 7} ({y}-{str(y + 1)[2:]} season)", "4"] for y in ASSISTS]
    got = sf.seasons_named(rows)
    assert got[0][1] == "Club goals (season starting that year)"
    assert got[1][1] == "36" and got[0][2] == "International goals"


def test_a_season_that_isnt_the_rows_year_keeps_its_note():
    rows = [["Year", "Club goals"]] + [[str(y), f"30 ({y - 1}-{str(y)[2:]} season)"] for y in ASSISTS]
    got = sf.seasons_named(rows)
    assert got[0][1] == "Club goals" and "season" in got[1][1]


def test_a_sheet_gets_blank_cells_filled_and_no_column_moved():
    token = sf.SOURCES.set(_task())
    try:
        rows = [["Year", "Assists", "Notes"], *([y, None, "x"] for y in ASSISTS)]
        got = sf.sheet_rows(rows)
    finally:
        sf.SOURCES.reset(token)
    assert got[0] == ["Year", "Assists (club and country)", "Notes"]
    assert [r[1] for r in got[1:]] == list(ASSISTS.values())
    assert all(r[2] == "x" for r in got[1:])


def test_a_doc_table_is_filled_through_table_values():
    from pyxi.agents.ledger_google import table_values

    token = sf.SOURCES.set(_task("Kade's assists by year"))
    try:
        got = table_values([["Year", "Assists"], *([str(y), "not sourced"] for y in ASSISTS), ["Total", "n/a"]])
    finally:
        sf.SOURCES.reset(token)
    assert got[1][1] == "18" and got[-1] == ["Total", str(sum(ASSISTS.values()))]


def test_a_page_is_read_whole_for_its_table():
    """The table further down than a page read for its prose keeps (6,000 characters)."""
    rows = "".join(
        f"<tr><td>Club and country stats, {y}</td><td>KADE</td><td>ORLO</td></tr>"
        f"<tr><td>Goals</td><td>{y % 50}</td><td>3</td></tr><tr><td>Assists</td><td>{a}</td><td>2</td></tr>"
        for y, a in {**ASSISTS, 2016: 31, 2017: 16, 2018: 26, 2019: 18}.items()
    )
    page = "<html><body><main>" + "<p>A long story about two players, sentence after sentence.</p>" * 400
    page += f"<table>{rows}</table></main></body></html>"

    async def fetch(url):
        return url, page, True

    _, text = asyncio.run(pages._tables(["https://stats.example.com/kade"], fetch=fetch, want=("assists",)))
    assert "2019 | " in text and "KADE Assists" in text


def test_the_writer_gets_their_words_and_where_each_figure_is(monkeypatch):
    read = pages.Read("https://stats.example.com/kade", "\n".join(sf.pivot_lines(_blocks())), "tables")
    monkeypatch.setattr(pages, "reads", lambda brain: [read])
    brain = SimpleNamespace(_user_text="Kade's goals and assists year by year, put it over here")
    got = filework._their_words(brain, "read")
    assert "Their own words: \u00abKade's goals and assists year by year, put it over here\u00bb" in got
    assert "- assists: 'KADE Assists' in the table from https://stats.example.com/kade" in got


def test_gave_up_on_figures_that_were_read_goes_ahead(monkeypatch):
    read = pages.Read("https://stats.example.com/kade", "\n".join(sf.pivot_lines(_blocks())), "tables")
    monkeypatch.setattr(pages, "reads", lambda brain: [read])
    brain = SimpleNamespace(_user_text="Kade's assists by year", _calls=[{"tool": "web_search"}])
    task = "Add a table of Kade's goals by year: 2008 30, 2009 30. Assists column: not available."
    assert filework._guessed_figures(brain, task, "read") is None


# ------------------------------------------------------------------ "here"
DOC = (11, "Season notes - Google Docs \u2014 Mozilla Firefox", "firefox.exe")
PAD = (12, "Profile.txt - Notepad", "notepad.exe")
PYXI = (10, "Pyxi", "electron.exe")
CHAT = (13, "Inbox - Mail", "olk.exe")


def test_here_is_the_google_doc_used_last_on_any_screen():
    got = here.find([PYXI, DOC, PAD])
    assert got.window == DOC[:2] and got.google == "this doc"


def test_a_text_file_last_and_a_google_doc_open_is_asked_about():
    got = here.find([PYXI, PAD, DOC])
    assert got.window is None and got.choices == [PAD[:2], DOC[:2]]
    note = here.ask_which("paste_table", got.choices)
    assert "'Profile.txt - Notepad' or 'Season notes - Google Docs'" in note


def test_the_one_document_open_is_here_when_the_last_window_holds_none():
    assert here.find([PYXI, CHAT, DOC]).window == DOC[:2]
    assert here.find([PYXI, CHAT]).window is None


def test_here_is_only_for_what_they_said():
    assert here.asks_here("insert it by organizing over here with a table")
    assert here.asks_here("put this into this doc")
    assert not here.asks_here("here's what I need: a summary")
    assert not here.asks_here("make a table of the scores")


def _brain(words: str):
    google = SimpleNamespace(connected=lambda: True, expired=False)
    return SimpleNamespace(_user_text=words, _calls=[], connectors=SimpleNamespace(google=google))


def test_a_new_sheet_asked_over_here_goes_into_their_doc(monkeypatch):
    from pyxi import windows

    monkeypatch.setattr(windows, "available", lambda: True)
    monkeypatch.setattr(windows, "open_windows", lambda minimized=False: [PYXI, CHAT, DOC])

    async def link(hwnd):
        return "https://docs.google.com/document/d/abc123/edit" if hwnd == DOC[0] else ""

    monkeypatch.setattr(filework, "_here_link", link)
    got = asyncio.run(filework._new_or_here(_brain("insert it over here with a table")))
    assert got == ["https://docs.google.com/document/d/abc123/edit"]
    assert asyncio.run(filework._new_or_here(_brain("make a new sheet of it"))) is None


def test_a_paste_here_with_two_that_fit_asks(monkeypatch):
    from pyxi import windows

    monkeypatch.setattr(windows, "available", lambda: True)
    monkeypatch.setattr(windows, "open_windows", lambda minimized=False: [PYXI, PAD, DOC])
    note = asyncio.run(filework.table_here(_brain("put it over here"), {"rows": [["a", "b"], ["1", "2"]]}))
    assert note and "two windows could be meant" in note


def test_a_paste_here_goes_to_the_document_used_last(monkeypatch):
    from pyxi import windows

    monkeypatch.setattr(windows, "available", lambda: True)
    monkeypatch.setattr(windows, "open_windows", lambda minimized=False: [PYXI, CHAT, PAD])
    brain = _brain("paste it here")
    assert asyncio.run(filework.table_here(brain, {"rows": [["a"], ["1"]]})) is None
    assert brain._here_window == (brain._calls, PAD[0])


def test_a_column_named_club_holding_club_and_country_figures_is_renamed():
    """Live: the page's club-and-country figures went in as "Club goals", and international
    goals were then added on top of them."""
    rows = [["Year", "Club goals", "Club assists", "International goals"]]
    rows += [[str(y), str(20 + y % 11), str(a), "3"] for y, a in ASSISTS.items()]
    got = sf.filled(rows, _task(), "Kade's goals and assists", reshape=False)
    assert got[0] == ["Year", "Goals (club and country)", "Assists (club and country)", "International goals"]
    assert got[1][1:] == rows[1][1:]


def test_a_sheets_cells_are_filled_and_renamed_where_they_are():
    cells = {"A1": "Year", "B1": "Club assists", "C1": "International assists"}
    for i, (y, a) in enumerate(ASSISTS.items(), 2):
        cells[f"A{i}"], cells[f"B{i}"] = y, a
    token = sf.SOURCES.set(_task())
    try:
        got = sf.sheet_cells(cells)
    finally:
        sf.SOURCES.reset(token)
    assert got["B1"] == "Assists (club and country)" and "C2" not in got and got["B2"] == 18


def test_a_new_google_sheet_asked_over_here_goes_into_their_doc(monkeypatch):
    from pyxi import windows

    monkeypatch.setattr(windows, "available", lambda: True)
    monkeypatch.setattr(windows, "open_windows", lambda minimized=False: [PYXI, CHAT, DOC])

    async def link(hwnd):
        return "https://docs.google.com/document/d/abc123/edit"

    started = {}

    async def start(agent, task, **kw):
        started.update(agent=agent, task=task, **kw)
        return SimpleNamespace(id="job_1", agent_name="Ledger")

    monkeypatch.setattr(filework, "_here_link", link)
    brain = _brain("insert it over here with a table")
    brain.jobs = SimpleNamespace(start=start)
    brain.registry = None
    brain._spawn = lambda coro: coro.close()
    asyncio.run(filework.handle(brain, "edit_document", {"google": ["new sheet: Scores"], "task": "A table of scores."}))
    assert started["params"]["google"] == ["https://docs.google.com/document/d/abc123/edit"]
    assert "not in a new file" in started["task"]


def test_a_column_with_no_figures_never_goes_into_a_doc():
    from pyxi.agents.ledger_google import table_values

    rows = [["Year", "Club goals", "International goals", "Total goals", "Source"]]
    rows += [[str(y), "", "4", "", "Wikipedia"] for y in ASSISTS]
    got = table_values(rows)
    assert got[0] == ["Year", "International goals", "Source"]
    # ...but an empty table they asked for, to fill in, stays as it is.
    empty = [["Name", "Goals", "Assists"], ["", "", ""], ["", "", ""], ["", "", ""]]
    assert table_values(empty)[0] == ["Name", "Goals", "Assists"]


def test_a_pasted_table_with_an_empty_column_by_year_goes_back_once():
    rows = [["Year", "Club goals", "International goals"]] + [[str(y), "", "4"] for y in ASSISTS]
    brain = SimpleNamespace(_user_text="goals by year", _calls=[])
    note = filework.guessed_table(brain, rows)
    assert note and "'Club goals' has no figures" in note and "by season" in note
    assert filework.guessed_table(brain, rows) is None or "no figures" not in filework.guessed_table(brain, rows)


def test_a_second_search_names_the_figures_still_missing(monkeypatch):
    from pyxi import web
    from pyxi.companion import wikifacts

    async def wiki(query):
        return "## Kade Orlo (Wikipedia, https://en.wikipedia.org/wiki/Kade)\nSeason | Club | Goals\n" + "\n".join(
            f"{y}-{str(y + 1)[2:]} | Club | 30" for y in ASSISTS
        )

    searched = []

    async def search(q):
        searched.append(q)
        return "Web:\n- Stats (stats.example.com) https://stats.example.com/kade"

    html = "<table>" + "".join(
        f"<tr><td>Club and country stats, {y}</td><td>KADE</td><td>ORLO</td></tr><tr><td>Assists</td><td>{a}</td><td>1</td></tr>"
        for y, a in ASSISTS.items()
    ) + "</table>"

    async def fetch(url):
        return url, (html if "stats.example.com" in url else "<p>nothing</p>"), True

    monkeypatch.setattr(wikifacts, "figures", wiki)
    monkeypatch.setattr(web, "search_text", search)
    monkeypatch.setattr(pages, "record", lambda *a, **k: None)
    brain = SimpleNamespace(_user_text="Kade's goals and assists by year table")
    found = "Web:\n- A story (news.example.com) https://news.example.com/kade-story"
    out = asyncio.run(pages.search_and_read(brain, "Kade goals assists by year", found, fetch=fetch))
    assert searched == ["Kade Orlo assists year by year statistics"]
    assert "KADE Assists" in out


def test_a_total_column_keeps_its_name_and_its_sum_after_a_column_goes():
    """Live: an empty column taken out before =SUM(F2:F20) was worked out made the total 0,
    and "Total goals" was renamed "Goals ()"."""
    from pyxi.agents.ledger_google import table_values

    token = sf.SOURCES.set(_task("Kade's goals and assists"))
    try:
        rows = [["Year", "Club goals", "Club assists", "International goals", "International assists", "Total goals"]]
        rows += [[str(y), "20", "not in source", "2", "not in source", "22"] for y in ASSISTS]
        n = len(rows)
        rows.append(["Total", f"=SUM(B2:B{n})", "", f"=SUM(D2:D{n})", "", f"=SUM(F2:F{n})"])
        got = table_values(rows)
    finally:
        sf.SOURCES.reset(token)
    assert got[0][-1] == "Total goals" and got[-1][-1] == str(22 * len(ASSISTS))
    assert "International assists" not in got[0]


def test_a_column_mostly_not_in_source_is_left_out_but_words_stay():
    rows = [["Year", "Assists", "Trophies won"]] + [[str(y), "not in source", "League"] for y in ASSISTS]
    rows[-1][1] = "17 (league only)"
    got = sf.without_empty(rows)
    assert got[0] == ["Year", "Trophies won"]


def test_a_word_file_that_isnt_there_asked_over_here_goes_into_their_doc(monkeypatch):
    from pyxi import windows

    monkeypatch.setattr(windows, "available", lambda: True)
    monkeypatch.setattr(windows, "open_windows", lambda minimized=False: [PYXI, CHAT, DOC])

    async def link(hwnd):
        return "https://docs.google.com/document/d/abc123/edit"

    started = {}

    async def start(agent, task, **kw):
        started.update(agent=agent, task=task, **kw)
        return SimpleNamespace(id="job_1", agent_name="Ledger")

    monkeypatch.setattr(filework, "_here_link", link)
    brain = _brain("insert it over here with a table")
    brain.jobs = SimpleNamespace(start=start)
    brain.registry = None
    brain._spawn = lambda coro: coro.close()
    asyncio.run(filework.handle(brain, "edit_document", {"files": ["new docx: Scores"], "task": "A table of scores."}))
    assert started["params"]["google"] == ["https://docs.google.com/document/d/abc123/edit"]


def test_any_words_for_a_missing_figure_count_as_missing():
    for cell in ("not available in source", "Not in the tables read", "unknown (not published)", "n/a", "No data"):
        assert sf._BLANKISH.match(cell), cell
    for cell in ("17", "not 17", "Champions League", "38 (2008-09 season)"):
        assert not sf._BLANKISH.match(cell), cell


def test_a_sources_column_naming_seasons_keeps_its_name():
    rows = [["Year", "Club goals", "Sources"]]
    rows += [[str(y), f"30 ({y}-{str(y + 1)[2:]} season)", f"Wikipedia ({y}-{str(y + 1)[2:]} season table)"] for y in ASSISTS]
    got = sf.seasons_named(rows)
    assert got[0] == ["Year", "Club goals (season starting that year)", "Sources"]


def _doc_with_table(cells: list[list[str]]) -> dict:
    at, rows = 3, []
    for r in cells:
        row = []
        for text in r:
            end = at + len(text) + 1
            row.append({"content": [{"startIndex": at, "endIndex": end, "paragraph": {"elements": [{"textRun": {"content": text + "\n"}}]}}]})
            at = end + 1
        rows.append({"tableCells": row})
    return {"body": {"content": [{"endIndex": 1, "sectionBreak": {}}, {"startIndex": 2, "endIndex": at, "table": {"rows": len(rows), "columns": len(cells[0]), "tableRows": rows}}]}}


class _Docs:
    def __init__(self, doc):
        self.doc, self.sent = doc, []

    async def docs_get(self, did):
        return self.doc

    async def docs_batch(self, did, requests):
        self.sent.append(requests)
        return {}


def test_a_table_filled_a_cell_at_a_time_loses_its_empty_columns_and_adds_up():
    """Live: an empty table filled cell by cell kept two columns of nothing and zero totals."""
    from pyxi.agents.ledger import GoogleDoc

    years = list(ASSISTS)[:4]
    g = _Docs(_doc_with_table([["Year", "Goals", "Assists"], *([str(y), "", ""] for y in years), ["Total", "", ""]]))
    d = GoogleDoc(g, "doc1")
    asyncio.run(d.load())
    rows = [[str(10 + i), "not in source"] for i in range(len(years))] + [["", ""]]
    asyncio.run(d.apply({"op": "set_table_cells", "start": "B2", "rows": rows}))
    sent = [r for batch in g.sent for r in batch]
    typed = [r["insertText"]["text"] for r in sent if "insertText" in r]
    assert str(sum(10 + i for i in range(len(years)))) in typed  # the total, added up
    deleted = [r["deleteTableColumn"]["tableCellLocation"]["columnIndex"] for r in sent if "deleteTableColumn" in r]
    assert deleted == [2]  # the assists column, which had nothing in it


def test_a_row_put_under_another_year_takes_the_sources_label():
    rows = [["Season", "Club", "Goals"], ["2008 (2007-08)", "Club", "16"], ["2024 (2023 MLS)", "Club", "11"], ["2023 (2023 season)", "Club", "11"]]
    got = sf.source_labels(rows)
    assert [r[0] for r in got[1:]] == ["2007-08", "2023 MLS", "2023 (2023 season)"]


def test_columns_left_out_are_named_for_the_summary():
    token = sf.LEFT_OUT.set([])
    try:
        sf.without_empty([["Year", "Goals", "Assists"]] + [[str(y), "3", "n/a"] for y in ASSISTS])
        assert sf.LEFT_OUT.get() == ["Assists"]
    finally:
        sf.LEFT_OUT.reset(token)
