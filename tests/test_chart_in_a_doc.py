"""A chart in a document: drawn on this PC and placed as a picture (agents/chartpic.py).

Live, 2 and 17 December: "insert a bar chart of how fast AI is growing" in a Google Doc came back
as a table, with "I can't draw a chart inside a document yet". A Doc has no chart of its own, but
it takes a picture; Ledger draws one from the figures and puts it in."""

from __future__ import annotations

import io
from typing import Any

import pytest
from PIL import Image

from pyxi.agents import chartpic
from pyxi.agents.ledger import GoogleDoc, chart_not_drawn
from pyxi.agents.ledger_common import LedgerError

YEARS = ["2020", "2021", "2022", "2023"]
USERS = [{"name": "Users (millions)", "values": [50, 90, 180, 400]}]


def test_each_kind_of_chart_is_a_picture():
    for kind in ("bar", "column", "line"):
        png = chartpic.render(kind, "How fast AI is growing", YEARS, USERS)
        assert Image.open(io.BytesIO(png)).size == (chartpic.W, chartpic.H)
    pie = chartpic.render("pie", "Share", ["A", "B", "C"], [50, 30, "20%"], "%")
    assert pie.startswith(b"\x89PNG")


def test_figures_are_checked_never_guessed():
    with pytest.raises(chartpic.ChartError, match="3 values for 4 labels"):
        chartpic.render("bar", "x", YEARS, [{"name": "a", "values": [1, 2, 3]}])
    with pytest.raises(chartpic.ChartError, match="isn't a number"):
        chartpic.render("bar", "x", ["a"], [["lots"]])
    with pytest.raises(chartpic.ChartError, match="kind should be"):
        chartpic.render("radar", "x", ["a"], [[1]])
    with pytest.raises(chartpic.ChartError, match="one series"):
        chartpic.render("pie", "x", ["a", "b"], [{"values": [1, 2]}, {"values": [3, 4]}])
    # Written as people write them: "1.2K", "$300", "45%".
    assert chartpic.parse(["a", "b", "c"], [["1.2K", "$300", "45%"]])[1][0].values == [1200, 300, 45]


class Docs:
    """A Google that keeps what it was asked to do."""

    def __init__(self, fail_insert: bool = False) -> None:
        self.sent: list[dict[str, Any]] = []
        self.uploaded: list[tuple[int, str]] = []
        self.done: list[tuple[str, str]] = []
        self.fail_insert = fail_insert

    async def docs_get(self, did):
        return {"title": "Essay", "body": {"content": [{"endIndex": 1, "sectionBreak": {}}, {"startIndex": 1, "endIndex": 7, "paragraph": {"elements": [{"startIndex": 1, "endIndex": 7, "textRun": {"content": "Hello\n"}}], "paragraphStyle": {"namedStyleType": "NORMAL_TEXT"}}}]}}

    async def docs_batch(self, did, requests):
        if self.fail_insert and any("insertInlineImage" in r for r in requests):
            raise RuntimeError("Google said 400: the picture couldn't be fetched")
        self.sent += requests
        return {}

    async def picture_for_docs(self, png: bytes, name: str):
        self.uploaded.append((len(png), name))
        return "f1", "p1", "https://drive.google.com/uc?export=view&id=f1"

    async def picture_done(self, file_id: str, permission_id: str):
        self.done.append((file_id, permission_id))


async def test_a_chart_goes_into_a_google_doc_and_its_link_is_closed():
    g = Docs()
    doc = GoogleDoc(g, "d1")
    await doc.load()
    said = await doc.apply({"op": "add_chart", "kind": "bar", "title": "AI users", "labels": YEARS, "series": USERS})
    assert said == "Added a bar chart of AI users"
    image = next(r["insertInlineImage"] for r in g.sent if "insertInlineImage" in r)
    assert image["uri"].endswith("id=f1") and image["objectSize"]["width"]["magnitude"] == 432
    assert g.uploaded[0][1] == "Chart - AI users.png" and g.done == [("f1", "p1")]
    # And it counts as the chart they asked for: no "there is no chart" note.
    assert chart_not_drawn("Insert a bar chart of AI users", [doc], [said]) == ""


async def test_the_link_is_closed_even_when_the_picture_is_refused():
    g = Docs(fail_insert=True)
    doc = GoogleDoc(g, "d1")
    await doc.load()
    with pytest.raises(RuntimeError):
        await doc.apply({"op": "add_chart", "kind": "line", "labels": YEARS, "series": USERS})
    assert g.done == [("f1", "p1")]


def test_a_chart_goes_into_a_word_file(tmp_path):
    from docx import Document

    from pyxi.agents.ledger import WordDoc

    path = tmp_path / "report.docx"
    Document().save(path)
    doc = WordDoc(path)
    said = doc.apply({"op": "add_chart", "kind": "pie", "title": "Share", "labels": ["A", "B"], "series": [60, 40]})
    assert said == "Added a pie chart of Share"
    assert len(Document(doc.save()).inline_shapes) == 1


async def test_a_chart_goes_into_word_and_powerpoint_open_in_the_app():
    from office_fakes import PowerPoint, Word
    from pyxi.agents.ledger_live_docs import DeckLive, WordLive
    from test_ledger_live import NOTES, opened, run

    app = Word(NOTES)
    t = await opened(WordLive, app)
    said = await run(t, op="add_chart", kind="line", title="Apples", labels=["Mon", "Tue"], series=[3, 5], after=0)
    assert said == "Added a line chart of Apples"
    assert any(line.startswith("InlineShapes.AddPicture(a picture, False, True") for line in app.log)
    assert "Picture.Width = 432.0" in app.log  # 6 inches, and the height follows
    with pytest.raises(LedgerError, match=r"add_chart: .*labels"):
        await t.apply({"op": "add_chart", "kind": "bar", "series": [1]})

    deck = PowerPoint()
    d = await opened(DeckLive, deck)
    await run(d, op="add_slide", title="Sales")
    said = await run(d, op="add_chart", slide=1, kind="pie", title="Share", labels=["A", "B"], series=[60, 40])
    assert said == "Put a pie chart of Share on slide 1"
    # 8 inches wide on a 13.33 x 7.5 slide, 5 tall: the picture's own shape, in the middle.
    assert "Slide.AddPicture(0, -1, 192.0, 90.0, 576.0, 360.0)" in deck.log
