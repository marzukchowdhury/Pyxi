"""A chart asked for in a Google Doc, which Ledger can't draw there: said plainly, never a table
reported as done. Live, 2 December: "insert a bar chart" came back twice as a table with
empty cells, and Pyxi said "Added a paragraph and four more changes"."""

from __future__ import annotations

from pyxi.agents.ledger import NO_CHART_IN_DOCS, GoogleDoc, WordDoc, chart_not_drawn
from pyxi.companion.answers import spoken_line


def a_doc() -> GoogleDoc:
    return GoogleDoc.__new__(GoogleDoc)


def test_a_chart_asked_for_in_a_doc_and_not_drawn_is_said():
    made = ["Added a paragraph", "added a 6 x 2 table"]
    said = chart_not_drawn("On the second page, insert a bar chart of AI users since 2012", [a_doc()], made)
    assert said.startswith(NO_CHART_IN_DOCS) and "The figures are in a table." in said
    # Not a chart, not a Doc, or a picture of one went in: nothing to say.
    assert chart_not_drawn("Add a table of AI milestones", [a_doc()], made) == ""
    assert chart_not_drawn("Insert a bar chart", [object()], made) == ""  # a sheet or deck charts it
    assert chart_not_drawn("Insert a bar chart", [WordDoc.__new__(WordDoc)], made).startswith(NO_CHART_IN_DOCS)
    # Live, 17 December: "the figures are in a table" was said, and no table had gone in.
    nothing = chart_not_drawn("Insert a chart of how fast AI is growing", [a_doc()], [])
    assert nothing.startswith(NO_CHART_IN_DOCS) and "table" not in nothing
    assert chart_not_drawn("Insert a bar chart", [a_doc()], ["Added an image"]) == ""


def test_they_hear_that_there_is_no_chart_not_what_was_added():
    said = spoken_line("Ledger", ok=True, title="Ledger finished", summary=f"{NO_CHART_IN_DOCS} Added a paragraph; added a 6 x 2 table.", on_card=True, role="documents", made="Added a paragraph and four more changes")
    assert said == NO_CHART_IN_DOCS
