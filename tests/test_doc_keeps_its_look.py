"""A table added to a doc adds up its own total row and takes the doc's look; a task's guessed
figures go back to be read (agents/ledger_google.py, agents/ledger.py, companion/filework.py).

Live, 19 December: Messi's goals by calendar year added to an essay whose headings were bold,
blue and Times New Roman. The task carried "~44" style guesses, the Total row was blank, and
the new heading and table came out in the plain defaults.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from pyxi.agents.ledger_google import filled_totals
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
    assert set(looks[0]["fields"].split(",")) == set(HEAD)
    await d.apply({"op": "add_paragraph", "text": "The figures by year."})
    looks = [r["updateTextStyle"] for r in g.sent[-1] if "updateTextStyle" in r]
    assert looks and looks[0]["textStyle"] == BODY  # the body's font, not the heading's bold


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

MESSI = (
    "Add a table of goals by year. Club goals: 2008 16, 2009 38, 2010 ~44, 2011 ~54, 2012 ~64, "
    "2013 ~50. International goals: 2008 2, 2009 3."
)


def test_guessed_figures_go_back_once():
    brain: Any = SimpleNamespace(_calls=[])
    note = filework._guessed_figures(brain, MESSI, "")
    assert note and "~44" in note and "read_page" in note and "missing" in note
    assert filework._guessed_figures(brain, MESSI, "") is None  # once a turn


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
    out = await filework.handle(brain, "edit_document", {"google": ["this doc"], "task": MESSI})
    assert out and "guesses" in out and not started
