"""A table added to a doc adds up its own total row and takes the doc's look; a task's guessed
figures go back to be read (agents/ledger_google.py, agents/ledger.py, companion/filework.py).

Live, 19 December: a footballer's goals by calendar year added to an essay whose headings were bold,
blue and Times New Roman. The task carried "~44" style guesses, the Total row was blank, and
the new heading and table came out in the plain defaults.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from pyxi.agents.ledger_google import _LOOK_ALL, computed_cells, filled_totals, table_values
from pyxi.companion import filework, pages

# ------------------------------------------------------------------ totals


def test_a_blank_total_row_is_added_up():
    rows = [
        ["Year", "Goals", "Assists", "Value"],
        ["2008", "16", "n/a", "$1,200.50"],
        ["2009", "38", "n/a", "$800.25"],
        ["2010", "", "n/a", "$1,000.00"],
        ["Total", "", "", ""],
    ]
    out = filled_totals(rows)
    assert out[-1] == ["Total", "54", "", "$3,000.75"]  # words in a column: its sum isn't known
    assert rows[-1] == ["Total", "", "", ""]  # the rows given are left as they were


def test_a_total_already_written_is_kept():
    rows = [["Name", "Pts"], ["A", "3"], ["B", "4"], ["Totals", "9"]]
    assert filled_totals(rows)[-1] == ["Totals", "9"]


def test_years_ranks_and_rates_are_not_added_up():
    rows = [
        ["Player", "Season start", "Rank", "Goals per game", "Goals"],
        ["A", "2008", "1", "0.8", "30"],
        ["B", "2009", "2", "0.5", "20"],
        ["Career", "", "", "", ""],
    ]
    assert filled_totals(rows)[-1] == ["Career", "", "", "", "50"]
    plain = [["When", "Count"], ["x", "2008"], ["y", "2009"], ["Total", ""]]
    assert filled_totals(plain)[-1] == ["Total", ""]  # every value a year: not added


def test_a_table_with_no_total_row_is_left_alone():
    rows = [["Name", "Pts"], ["A", "3"], ["B", "4"], ["C", "5"]]
    assert filled_totals(rows) == rows
    assert filled_totals([["Total", ""]]) == [["Total", ""]]


def test_a_word_table_gets_its_total_too(tmp_path):
    from docx import Document

    from pyxi.agents.ledger import WordDoc

    path = tmp_path / "t.docx"
    Document().save(path)
    w = WordDoc(path)
    w.apply({"op": "add_table", "rows": [["Item", "Cost"], ["A", "2"], ["B", "3"], ["Total", ""]]})
    table = w.doc.tables[-1]
    assert table.cell(3, 1).text == "5"


# ------------------------------------------------------------------ the doc's look

BLUE = {"color": {"rgbColor": {"blue": 1.0}}}
HEAD = {"bold": True, "foregroundColor": BLUE, "weightedFontFamily": {"fontFamily": "Times New Roman"}}
BODY = {"weightedFontFamily": {"fontFamily": "Times New Roman"}, "fontSize": {"magnitude": 12, "unit": "PT"}}


def para(start: int, text: str, style: str, look: dict[str, Any]) -> dict[str, Any]:
    end = start + len(text) + 1
    return {
        "startIndex": start,
        "endIndex": end,
        "paragraph": {
            "paragraphStyle": {"namedStyleType": style},
            "elements": [{"startIndex": start, "endIndex": end, "textRun": {"content": text + "\n", "textStyle": look}}],
        },
    }


def styled_doc() -> dict[str, Any]:
    content = [{"endIndex": 1, "sectionBreak": {}}]
    at = 1
    for text, style, look in (
        ("Early Life", "HEADING_2", HEAD),
        ("He was born in Rosario.", "NORMAL_TEXT", BODY),
        ("Conclusion", "HEADING_2", HEAD),
        ("A legend of the game.", "NORMAL_TEXT", BODY),
    ):
        content.append(para(at, text, style, look))
        at = content[-1]["endIndex"]
    return {"title": "Essay", "body": {"content": content}}


class Google:
    def __init__(self, doc: dict[str, Any]) -> None:
        self.doc = doc
        self.sent: list[list[dict[str, Any]]] = []

    async def docs_get(self, did: str) -> dict[str, Any]:
        return self.doc

    async def docs_batch(self, did: str, requests: list[dict[str, Any]]) -> dict[str, Any]:
        self.sent.append(requests)
        if "insertTable" in requests[0]:  # a 2 x 2 table at the end
            content = self.doc["body"]["content"]
            end = content[-1]["endIndex"]
            rows = [
                {"tableCells": [{"content": [{"startIndex": end + 2 + 3 * (2 * r + c), "endIndex": end + 3 + 3 * (2 * r + c)}]} for c in range(2)]}
                for r in range(2)
            ]
            content.append({"startIndex": end, "endIndex": end + 14, "table": {"tableRows": rows}})
        elif "insertText" in requests[0] and len(requests) > 1 and "updateParagraphStyle" not in requests[1]:
            # the cells filled: each now holds its words
            for t in (b for b in self.doc["body"]["content"] if "table" in b):
                for row in t["table"]["tableRows"]:
                    for cell in row["tableCells"]:
                        cell["content"][0]["endIndex"] = cell["content"][0]["startIndex"] + 4
        return {}


async def test_a_new_heading_looks_like_the_doc_headings():
    from pyxi.agents.ledger import GoogleDoc

    g = Google(styled_doc())
    d = GoogleDoc(g, "doc1")
    await d.load()
    await d.apply({"op": "add_heading", "text": "Year-by-Year Statistics", "level": 2})
    looks = [r["updateTextStyle"] for r in g.sent[-1] if "updateTextStyle" in r]
    assert looks and looks[0]["textStyle"] == HEAD
    assert set(looks[0]["fields"].split(",")) == set(_LOOK_ALL)  # the rest back to the named style
    await d.apply({"op": "add_paragraph", "text": "The figures by year."})
    looks = [r["updateTextStyle"] for r in g.sent[-1] if "updateTextStyle" in r]
    assert looks and looks[0]["textStyle"] == BODY  # the body's font, not the heading's bold
    assert "bold" in looks[0]["fields"]  # and the heading's bold, typed beside, is taken off


async def test_a_new_table_is_set_in_the_body_font():
    from pyxi.agents.ledger import GoogleDoc

    g = Google(styled_doc())
    d = GoogleDoc(g, "doc1")
    await d.load()
    await d.apply({"op": "add_table", "rows": [["Year", "Goals"], ["2009", "38"]]})
    last = g.sent[-1]
    assert last and all("updateTextStyle" in r for r in last) and len(last) == 4
    assert last[0]["updateTextStyle"]["textStyle"] == BODY


async def test_a_plain_doc_gets_nothing_extra():
    from pyxi.agents.ledger import GoogleDoc

    doc = styled_doc()
    for b in doc["body"]["content"][1:]:
        b["paragraph"]["elements"][0]["textRun"]["textStyle"] = {}
    g = Google(doc)
    d = GoogleDoc(g, "doc1")
    await d.load()
    await d.apply({"op": "add_heading", "text": "More", "level": 2})
    assert not [r for r in g.sent[-1] if "updateTextStyle" in r]


# ------------------------------------------------------------------ guessed figures

KADE = (
    "Add a table of goals by year. Club goals: 2008 16, 2009 38, 2010 ~44, 2011 ~54, 2012 ~64, "
    "2013 ~50. International goals: 2008 2, 2009 3."
)


def test_guessed_figures_go_back_once():
    brain: Any = SimpleNamespace(_calls=[])
    note = filework._guessed_figures(brain, KADE, "")
    assert note and "~44" in note and "read_page" in note and "missing" in note
    assert filework._guessed_figures(brain, KADE, "") is None  # once a turn


def test_figures_none_of_the_reads_hold_go_back():
    brain: Any = SimpleNamespace(_calls=[], _user_text="goals by year")
    task = "Add a table: " + ", ".join(f"Season {n} {10 + n * 7}" for n in range(10))
    read = "\n\nWhat Pyxi read:\nSeason | Goals\n2004-05 | 1\n2005-06 | 6"
    assert filework._guessed_figures(brain, task, read)
    held = "\n".join(f"Season {n} | {10 + n * 7}" for n in range(10))
    assert filework._guessed_figures(SimpleNamespace(_calls=[]), task, held) is None  # all read


def test_ordinary_tasks_go_ahead():
    for task in (
        "Write about 500 words on Messi, in about 3 paragraphs.",
        "Make the headings bold and blue.",
        "Add a table of these: Alpha 799, Beta 699, Gamma 599.",
    ):
        assert filework._guessed_figures(SimpleNamespace(_calls=[]), task, "") is None, task


async def test_the_guard_runs_before_ledger_starts():
    started: list[Any] = []
    brain: Any = SimpleNamespace(_calls=[], jobs=SimpleNamespace(start=lambda *a, **k: started.append(a)))
    pages.reads(brain)
    out = await filework.handle(brain, "edit_document", {"google": ["this doc"], "task": KADE})
    assert out and "guesses" in out and not started


# ------------------------------------------------------------------ formulas in a doc table


def test_formulas_in_a_doc_table_become_numbers():
    rows = [
        ["Year", "Club", "Intl", "Total", "Assists"],
        ["2008", "16", "2", "=B2+C2", "4"],
        ["2009", "38", "3", "=B3+C3", "5"],
        ["Total", "=SUM(B2:B3)", "=SUM(C2:C3)", "=SUM(D2:D3)", ""],
        ["Average", "=AVERAGE(B2:B3)", "=B2/0", "=$D$2*2", "=MAX(E2:E3)"],
    ]
    out = table_values(rows)
    assert out[1][3] == "18" and out[2][3] == "41"
    assert out[3] == ["Total", "54", "5", "59", "9"]  # the blank one added up too
    assert out[4] == ["Average", "27", "", "36", "5"]  # what can't be worked out is blank
    assert not any(c.startswith("=") for r in out for c in r)


def test_a_table_without_formulas_is_untouched():
    rows = [["A", "B"], ["x", "1"]]
    assert computed_cells(rows) is rows


def test_a_formula_loop_is_left_blank():
    assert computed_cells([["a", "b"], ["=B2", "=A2"]])[1] == ["", ""]


async def test_set_table_cells_works_out_formulas():
    from pyxi.agents.ledger import GoogleDoc

    g = Google(styled_doc())
    d = GoogleDoc(g, "doc1")
    await d.load()
    await d.apply({"op": "add_table", "rows": [["Year", "Goals"], ["2009", "38"]]})
    await d.apply({"op": "set_table_cells", "start": "B2", "rows": [["=10+5"]]})
    typed = [r["insertText"]["text"] for b in g.sent[-2:] for r in b if "insertText" in r]
    assert "15" in typed and not any(t.startswith("=") for t in typed)


# ------------------------------------------------------------------ giving up after one search


def test_a_task_giving_up_on_asked_figures_goes_back_to_search():
    """Sent back to search only when nothing was searched: after a search, a second search for
    the missing figures has been made already, and sent back again the model ended the turn on
    "Okay." with no table (live, 19 December)."""
    task = "Add a table of goals by year: 2008 16, 2009 38, 2010 47. Club assists: leave the cells as Not sourced."
    brain: Any = SimpleNamespace(_calls=[])
    note = filework._guessed_figures(brain, task, "")
    assert note and "web_search" in note and "never a column" in note
    assert filework._guessed_figures(brain, task, "") is None  # once: then it goes ahead
    looked: Any = SimpleNamespace(_calls=[{"tool": "web_search", "arguments": {}}])
    assert filework._guessed_figures(looked, task, "") is None


def test_a_season_called_a_year_goes_back():
    task = (
        "Add a table: 2008 club goals 16 (2007-08 season; calendar-year approximation), "
        "2009 38, 2010 47, 2011 53. 2022: club 11 (2021-22 season; calendar approximation)."
    )
    note = filework._guessed_figures(SimpleNamespace(_calls=[]), task, "")
    assert note and "approximation" in note and "season" in note


async def test_headings_typed_as_normal_text_are_matched_by_their_look():
    # Live: an essay's section names were plain lines, made bold and blue by hand.
    from pyxi.agents.ledger import GoogleDoc

    doc = styled_doc()
    for b in doc["body"]["content"][1:]:
        b["paragraph"]["paragraphStyle"]["namedStyleType"] = "NORMAL_TEXT"
    end = doc["body"]["content"][-1]["endIndex"]
    doc["body"]["content"].append(para(end, "He won the World Cup in 2022.", "NORMAL_TEXT", BODY))
    g = Google(doc)
    d = GoogleDoc(g, "doc1")
    await d.load()
    await d.apply({"op": "add_heading", "text": "Year by year", "level": 2})
    looks = [r["updateTextStyle"] for r in g.sent[-1] if "updateTextStyle" in r]
    assert looks and looks[0]["textStyle"] == HEAD


async def test_figures_wikipedia_lacks_are_read_from_a_results_table(monkeypatch):
    # Live: assists by season were asked; Wikipedia's tables have none; a results page had them.
    from pyxi.companion import wikifacts

    async def wiki(query: str) -> str:
        return "Season | Club | Apps | Goals\n2008-09 | Example FC | 51 | 38"

    monkeypatch.setattr(wikifacts, "figures", wiki)
    stats = "<html><main><table><tr><th>Season</th><th>Goals</th><th>Assists</th></tr>" + "".join(
        f"<tr><td>20{n:02d}-{n + 1:02d}</td><td>{30 + n}</td><td>{10 + n}</td></tr>" for n in range(8, 14)
    ) + "</table></main></html>"
    words = "<html><main><p>A long article about the player and nothing in a table at all.</p></main></html>"

    async def fetch(url: str) -> tuple[str, str, bool]:
        return url, stats if "stats.example" in url else words, True

    found = (
        "web_search results:\n- Wiki (en.wikipedia.org) https://en.wikipedia.org/wiki/Player\n"
        "- News (news.example.com) https://news.example.com/a\n"
        "- Stats (stats.example.com) https://stats.example.com/player\n"
    )
    brain = SimpleNamespace(_user_text="year by year goals and assists of the player in a table")
    out = await pages.search_and_read(brain, "player goals assists by season", found, fetch=fetch)
    assert "stats.example.com" in out and "2010-11 | 40 | 20" in out
    assert "2008-09 | Example FC | 51 | 38" in out  # Wikipedia's tables still there


def test_a_pasted_table_of_given_up_figures_goes_back_too():
    rows = [["Year", "Goals", "Assists"], ["2008", "16", "not in source"], ["2009", "38", "not in source"]]
    brain: Any = SimpleNamespace(_calls=[{"tool": "web_search", "arguments": {}}])
    note = filework.guessed_table(brain, rows)
    assert note and note.startswith("paste_table: not") and "'Assists' has no figures" in note
    assert filework.guessed_table(SimpleNamespace(_calls=[]), [["Name", "Score"], ["Ana", "12"]]) is None
    assert filework.guessed_table(SimpleNamespace(_calls=[]), "not a table") is None


# ------------------------------------------------------------------ columns they asked for

ASKED = "Build an Excel sheet of the 5 biggest Canadian universities with city, year founded, number of students and website"


def test_a_column_they_asked_for_is_not_dropped():
    """Live, 24 December: the sheet came without the year founded and the website."""
    brain: Any = SimpleNamespace(_calls=[], _user_text=ASKED)
    task = "Columns: Rank, University. Leave the Year Founded and Website columns out entirely, because they were not in the source."
    note = filework._dropped_columns(brain, task, "edit_document")
    assert note and "Year Founded and Website" in note and "web_search" in note
    assert filework._dropped_columns(brain, task, "edit_document") is None  # once a turn
    for fine in ("Leave the Notes column out.", "Bold the header row.", "Do not add a total row."):
        assert filework._dropped_columns(SimpleNamespace(_calls=[], _user_text=ASKED), fine, "edit_document") is None


def test_years_and_addresses_are_not_guessed_figures():
    rows = [("Toronto", 1827, "102,431"), ("Montreal", 1878, "69,176"), ("Ottawa", 1848, "49,000"),
            ("Queen's", 1841, "28,142"), ("McGill", 1821, "39,513"), ("Laval", 1852, "43,000")]
    task = "Add a table for Fall 2024/25: " + "; ".join(f"{n}, founded {y}, {s} students, https://example.com/{y}77" for n, y, s in rows)
    read = " ".join(f"{n} {s}" for n, _, s in rows)
    assert filework._guessed_figures(SimpleNamespace(_calls=[], _user_text=ASKED), task, read) is None


def test_a_timetable_is_not_a_page_of_guesses():
    """Live, 24 December: a study timetable came back as "guesses, not read: 28, 29, 30 ..."."""
    task = (
        "Create a study timetable for Mon 28 Dec 2026 to Fri 1 Jan 2027. Columns Time, Mon 28 Dec, Tue 29 Dec, "
        "Wed 30 Dec, Thu 31 Dec. Rows: 9:00-10:30, 11:00-12:30, 14:00-15:30, 16:00-17:30, 7pm to 8:30pm. Three "
        "45 minute blocks a day, chapters 10 to 14, the last on December 31."
    )
    assert filework._guessed_figures(SimpleNamespace(_calls=[]), task, "The Human Heart 122.5%") is None
    task = "Create a table of goals: Kade 344, Orla 512, Finn 611, Mara 45, Jude 78, Rhea 93, Sol 71, Tam 88, Una 64."
    assert filework._guessed_figures(SimpleNamespace(_calls=[]), task, "The Human Heart 122.5%")
