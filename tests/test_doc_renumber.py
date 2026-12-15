"""A Google Doc edit's paragraph numbers mean the outline the model was shown, whatever the
edits before it added or took away.

Live, 3 December: "tidy the whole doc, keep all the wording" was planned as deletions of
empty lines and some styling, each by its outline number. Every deletion moved the lines
below it up one, and the last two deletions took two of the essay's paragraphs.
"""

from __future__ import annotations

import pytest

from pyxi.agents.ledger import LedgerError, renumber

ESSAY = [
    "Artificial Intelligence",
    "",
    "Artificial intelligence, or AI, is the field of building computer systems.",
    "",
    "The benefits are considerable.",
    "",
    "Today AI is part of everyday life. It fills in search boxes.",
    "",
    "Looking ahead, AI will likely become more capable.",
]


def without(lines: list[str], *gone: int) -> list[str]:
    return [t for n, t in enumerate(lines) if n not in gone]


def test_deleting_empty_lines_one_by_one_never_takes_the_words():
    now = list(ESSAY)
    for n in (1, 3, 5, 7):  # the plan: delete each empty line, by its outline number
        op = renumber({"op": "delete_paragraph", "i": n}, ESSAY, now)
        assert now[op["i"]] == ""
        now = without(now, op["i"])
    assert now == [t for t in ESSAY if t]


def test_a_style_after_deletions_lands_on_the_line_it_named():
    now = without(ESSAY, 1, 3)
    op = renumber({"op": "set_style", "i": 4, "style": "normal"}, ESSAY, now)
    assert now[op["i"]] == "The benefits are considerable."


def test_a_paragraph_already_taken_away_is_not_edited():
    now = without(ESSAY, 6)
    with pytest.raises(LedgerError):
        renumber({"op": "delete_paragraph", "i": 6}, ESSAY, now)


def test_once_lines_are_added_numbers_are_left_as_they_came():
    now = ["New title", *ESSAY]
    now[3] = "Artificial intelligence, or AI, is the field of building smart computer systems."
    op = {"op": "format_text", "from": 2, "to": 4}
    assert renumber(op, ESSAY, now) == op


def test_a_heading_then_its_words_stay_where_the_model_put_them():
    # add_heading after 4, then add_paragraph after 5: the model counts the new heading.
    now = [*ESSAY[:5], "Benefits", *ESSAY[5:]]
    op = {"op": "add_paragraph", "after": 5, "text": "More on the benefits."}
    assert renumber(op, ESSAY, now) == op
    style = {"op": "set_style", "i": 5, "style": "Heading 2"}  # the line just added
    assert renumber(style, ESSAY, now) == style


def test_a_reworded_line_alone_moves_nothing():
    now = list(ESSAY)
    now[2] = "Artificial intelligence, or AI, is the field of building smart computer systems."
    op = {"op": "delete_paragraph", "i": 4}
    assert renumber(op, ESSAY, now) == op


def test_a_deletion_and_a_reworded_line_are_followed():
    now = without(ESSAY, 1)
    now[1] = "Artificial intelligence, or AI, is the field of building smart computer systems."
    op = renumber({"op": "format_text", "from": 2, "to": 4}, ESSAY, now)
    assert (now[op["from"]], now[op["to"]]) == (now[1], "The benefits are considerable.")


def test_a_spacing_edits_after_is_points_not_a_paragraph():
    now = without(ESSAY, 1, 3)
    op = renumber({"op": "spacing", "i": 4, "after": 6, "before": 6}, ESSAY, now)
    assert op["after"] == 6 and op["before"] == 6
    assert now[op["i"]] == "The benefits are considerable."


def test_words_and_new_lines_are_left_alone():
    now = without(ESSAY, 1)
    for op in (
        {"op": "add_paragraph", "after": "end", "text": "x"},
        {"op": "add_paragraph", "after": "start", "text": "x"},
        {"op": "set_style", "i": 12, "style": "normal"},  # past the outline: a line an edit adds
        {"op": "add_table_row", "table": 1, "after": 2},  # a row, not a paragraph
    ):
        assert renumber(op, ESSAY, now) == op


def test_nothing_changed_nothing_moves():
    op = {"op": "delete_paragraph", "i": 3}
    assert renumber(op, ESSAY, list(ESSAY)) is op
