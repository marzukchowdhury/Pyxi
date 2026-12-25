"""A student's day with Pyxi (live, 24 December): the day a reminder is for, the answer they asked
to have written in, the essay that must not get lost, and how it is laid out."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from docx import Document
from docx.shared import Pt

from pyxi import alarms, docs
from pyxi.agents import draft_copy
from pyxi.agents.jobs import Handoff
from pyxi.companion import filework, graphfile, toolgroups
from pyxi.companion.tools import COMPANION_TOOLS
from pyxi.routines import Routine, asked_once, names_a_day, right_weekdays, split_when
from pyxi.scenes.diagram import DiagramError, parse_diagram
from test_brain_and_server import make_brain


def test_a_reminder_keeps_the_day_however_it_was_written():
    assert split_when("2027-01-14T09:00", None) == ("2027-01-14", "09:00")
    assert split_when(None, "2027-01-14 18:30") == ("2027-01-14", "18:30")
    assert split_when("2027-01-14", "6pm") == ("2027-01-14", "6pm")
    assert split_when(None, "6pm") == (None, "6pm") and split_when(None, None) == (None, None)
    with pytest.raises(ValueError):
        split_when("next friday", "9")
    far = datetime.now() + timedelta(days=400)
    assert str(far.year) in Routine(task="x", on=far.date().isoformat(), time="09:00").describe()


@pytest.mark.parametrize(
    ("task", "yes"),
    [
        ("Proofread it, then answer the question at the end", True),
        ("Fix the grammar and add a conclusion", True),
        ("Proofread this and write an introduction", True),
        ("Fix the spelling and grammar, keep the layout", False),
        ("Proofread it but don't answer the question", False),
    ],
)
def test_what_counts_as_something_to_write(task, yes):
    assert docs.asks_to_add(task) is yes


class Model:
    def __init__(self, reply) -> None:
        self.reply = reply

    async def complete(self, **k):
        return SimpleNamespace(text=self.reply, usage=SimpleNamespace(cost_usd=0.01))


async def test_the_answer_is_written_into_the_copy_in_its_place(tmp_path):
    path = tmp_path / "work (fixed by Pyxi).docx"
    doc = Document()
    doc.add_heading("Question", 1)
    doc.add_paragraph("Why do plants grow slowly at 45 C?").runs[0].font.size = Pt(13)
    doc.add_paragraph("Hand in on paper.")
    doc.save(str(path))
    reply = json.dumps({"add": [{"after": 1, "what": "answer to the question", "paragraphs": ["Enzymes denature.", "So the rate falls."]}]})
    did, cost = await docs.add_asked(path, "answer the question", Model(reply))
    assert did == ["answer to the question"] and cost == 0.01
    assert [p.text for p in Document(str(path)).paragraphs] == [
        "Question", "Why do plants grow slowly at 45 C?", "Enzymes denature.", "So the rate falls.", "Hand in on paper.",
    ]  # fmt: skip
    assert (await docs.add_asked(path, "answer the question", Model("Sorry"))) == ([], 0.01)


def _brain():
    team = {"Ledger": SimpleNamespace(name="Ledger", role="documents"), "Pixel": SimpleNamespace(name="Pixel", role="files")}
    return SimpleNamespace(registry=SimpleNamespace(get=team.get))


def test_an_essay_needs_no_second_teammate_to_be_a_word_file():
    b = _brain()
    task, then = filework.writer_alone(b, "Write the essay.", Handoff(agent="Ledger", task="Format it as APA, double spaced."))
    assert then is None and "double spaced" in task
    for keep in (
        Handoff(agent="Pixel", task="Make it a PDF."),
        Handoff(agent="Ledger", task="Turn it into slides."),
        Handoff(agent="Ledger", task="Put it in the Doc.", params={"google": ["x"]}),
    ):
        assert filework.writer_alone(b, "Write it.", keep) == ("Write it.", keep)


def test_a_paper_with_sources_is_laid_out_as_one(tmp_path):
    md = "The Causes of the War\n\nIt had *many* causes (Example, 2012).\n\nReferences\n\nExample, A. (2012). *A made-up book*. Press."
    path = tmp_path / "essay.docx"
    draft_copy._docx(md, path)
    doc = Document(str(path))
    title, body, heading, source = doc.paragraphs
    assert title.alignment == 1 and heading.text == "References" and heading.alignment == 1
    assert doc.styles["Normal"].font.name == "Times New Roman" and doc.styles["Normal"].paragraph_format.line_spacing == 2
    assert body.text == "It had many causes (Example, 2012)." and any(r.italic for r in source.runs)
    assert source.paragraph_format.first_line_indent < 0 and "*" not in source.text


def test_a_note_about_the_word_count_is_not_part_of_the_piece():
    assert draft_copy.the_piece("An essay.\n\n[Word count and page length may vary]") == "An essay."
    assert draft_copy.the_piece("The word count matters here.") == "The word count matters here."


def test_reminder_words_bring_the_reminder_tools():
    for words in ("remind me two days before it's due", "cancel my biology reminder", "set an alarm for 7"):
        assert "routines" in toolgroups.wanted(words), words


def test_a_tool_called_blind_with_the_wrong_arguments_is_not_run():
    def guess(args, offered=frozenset()):
        return toolgroups.on_a_guess("cancel_routine", args, COMPANION_TOOLS, offered)

    assert guess({"label": "biology"}) == "routines"
    assert guess({"routine": "biology"}) == ""
    assert guess({"label": "biology"}, {"cancel_routine"}) == ""


def test_a_day_named_and_a_reminder_that_happens_once():
    assert names_a_day("remind me two days before it's due") and names_a_day("on 14 January")
    assert not names_a_day("every day before breakfast") and not names_a_day("remind me at 6 to call mum")
    assert asked_once("remind me at 6 to call mum") and not asked_once("remind me every day at 6")


async def test_cancelling_finds_a_reminder_by_what_it_is_about(settings):
    brain = make_brain(settings)[0]
    for day in ("14", "15"):
        brain.routines.add(f"Reminder: Biology 101 assignment due 16 January {day}", on=f"2099-01-{day}", time="09:00")
    brain.routines.add("Water the plants", days=["every day"], time="09:00")
    said = await brain._act("cancel_routine", {"label": "my biology reminder"})
    assert "2 match" in said and len(brain.routines.items) == 3
    await brain._act("cancel_routine", {"routine": "biology reminder", "all": True})
    assert [r.task for r in brain.routines.items] == ["Water the plants"]


async def test_a_reminder_for_one_day_is_not_saved_without_the_day(settings):
    brain = make_brain(settings)[0]
    brain._user_text = "remind me two days before it's due"
    said = await brain._act("schedule_routine", {"task": "Biology is due", "time": "09:00"})
    assert "nothing was saved" in said and not brain.routines.items
    brain._user_text = "remind me at 6pm to call mum"
    await brain._act("schedule_routine", {"task": "Call mum", "time": "18:00"})
    assert brain.routines.items[0].on


def test_a_weekday_beside_a_date_is_the_calendars():
    now = datetime(2026, 12, 24)
    assert right_weekdays("due Wednesday 14 January at 9", now) == "due Thursday 14 January at 9"
    assert right_weekdays("on Friday, 25 December 2026", now) == "on Friday, 25 December 2026"
    assert right_weekdays("every Friday", now) == "every Friday" and right_weekdays("Friday 31 February", now) == "Friday 31 February"


# ---------------------------------------------------------------- 24 December, the rest of the week
def test_a_focus_timer_is_a_timer():
    """Live: "start a 25 minute focus timer" was told that Pyxi doesn't run timers."""
    for said, minutes, label in (
        ("start a 25 minute focus timer", 25, "Focus time"),
        ("Set a study timer for 45 minutes", 45, "Study time"),
        ("start a 50-minute study session", 50, "Study time"),
        ("start a pomodoro", 25, "Pomodoro, take a 5 minute break"),
        ("set a timer for 10 minutes", 10, ""),
        ("set a 10 minute timer for the pasta", 10, "the pasta"),
    ):
        timer = alarms.timer_request(said)
        assert timer is not None and (timer.seconds, timer.label) == (minutes * 60, label), said
    for said in ("what is a pomodoro", "book a 30 minute session", "make a study timetable", "a 90 minute exam session on Friday"):
        assert alarms.timer_request(said) is None, said


def test_lab_results_are_a_graph_with_number_axes_and_an_excel_file(tmp_path):
    """Live: five readings were drawn as five boxes of words and called a bar graph."""
    from openpyxl import load_workbook

    readings = [(10, 2.1), (30, 8.8), (20, 4.3), (40, 12.5), (50, 6.2)]
    args = {
        "type": "graph", "title": "Rate and temperature", "x_name": "Temperature (°C)", "y_name": "Rate",
        "items": [{"id": str(x), "x": x, "value": y, "step": 0} for x, y in readings], "steps": [{"narration": "It climbs, then falls."}],
    }  # fmt: skip
    d = parse_diagram(args)
    assert d.type == "line" and [it.x for it in d.items] == [10, 20, 30, 40, 50]
    assert d.as_board()["diagram"]["x_name"] == "Temperature (°C)"
    asked = "make a graph of my lab results: at 10 C the rate was 2.1, 20 C 4.3, 30 C 8.8, 40 C 12.5, 50 C 6.2"
    assert graphfile.wanted(asked, d) and not graphfile.wanted("which temperature was fastest, 10 C at 2.1 or 40 C at 12.5?", d)
    assert not graphfile.wanted("make a chart of how fast AI is growing", d)  # not their numbers
    sheet = load_workbook(graphfile.write(d, tmp_path)).active
    said = [r for row in sheet.iter_rows(values_only=True) if (r := tuple(v for v in row if v is not None))]
    assert said[0] == ("Rate and temperature",)
    top = said.index(next(r for r in said if r[:2] == ("Temperature (°C)", "Rate")))
    assert [r[:2] for r in said[top + 1 : top + 6]] == sorted(readings)
    assert any(isinstance(v, str) and v.startswith("=MAX(") for r in said for v in r)  # a key figure that follows the readings
    chart = sheet._charts[0]
    assert (chart.x_axis.axPos, chart.y_axis.axPos) == ("b", "l")  # both on the left: GenOffice drew the heights to the x scale
    assert (chart.x_axis.scaling.max, chart.y_axis.scaling.max, chart.y_axis.majorUnit) == (50, 14, 2)
    assert sheet.print_area and sheet.sheet_properties.pageSetUpPr.fitToPage  # printed, the chart was cut off
    with pytest.raises(DiagramError):
        parse_diagram({**args, "type": "line", "items": [{"id": "a", "label": "A", "step": 0, "x": 1}, {"id": "b", "label": "B", "step": 0, "x": 2}]})


def test_a_short_email_is_written_by_pyxi_not_as_a_file():
    from pyxi.companion.brain import short_letter

    for said in ("write an email draft to my professor asking for two more days", "draft a text to my landlord about the heating"):
        assert short_letter(said), said
    for said in ("write an email to my professor and save it as a word file", "write an essay on sleep", "email Sam that I'm late", ""):
        assert not short_letter(said), said


@pytest.mark.parametrize(("kind", "along"), [("bar", "x_axis"), ("line", "x_axis"), ("area", "x_axis"), ("horizontal bar", "y_axis")])
def test_a_chart_in_a_sheet_shows_its_axes_the_right_way_round(tmp_path, kind, along):
    from openpyxl import Workbook as Book

    from pyxi.agents.ledger import Workbook

    book = Book()
    for row in [("Month", "Sales"), ("Jan", 12), ("Feb", 30), ("Mar", 22)]:
        book.active.append(row)
    book.save(tmp_path / "sales.xlsx")
    work = Workbook(tmp_path / "sales.xlsx")
    work.op_chart({"type": kind, "labels": "Month", "values": "Sales"})
    chart = work.wb.active._charts[0]
    assert chart.x_axis.delete is False and chart.y_axis.delete is False  # hidden in Excel otherwise
    assert [a for a in ("x_axis", "y_axis") if getattr(chart, a).axPos == "b"] == [along]
