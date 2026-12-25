"""A new look for a file someone already has ("make this PowerPoint more beautiful"), and the
photo layouts of new decks: every word, picture, link, note, formula and drawing is still there."""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from io import BytesIO
from itertools import pairwise
from pathlib import Path

import pytest

from pyxi.agents import deck_build, deck_photos, deck_restyle, file_looks, ledger, pictures
from pyxi.agents import deck_design as design
from pyxi.agents.deck_read import read, words


def _jpeg(size=(640, 420), colour=(30, 90, 140)) -> bytes:
    from PIL import Image

    out = BytesIO()
    Image.new("RGB", size, colour).save(out, "JPEG")
    return out.getvalue()


async def _silent(system: str, prompt: str) -> tuple[str, float]:
    return "", 0.0


@pytest.fixture
def messy(tmp_path) -> Path:
    """A deck as they really are: 4:3, two columns, a flowchart, a scatter chart, a link, a
    lowered 2, a table, a picture, notes, and a hidden slide."""
    from pptx import Presentation
    from pptx.chart.data import XyChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
    from pptx.util import Inches

    p = Presentation()

    def slide(layout: int, title: str):
        x = p.slides.add_slide(p.slide_layouts[layout])
        x.shapes.title.text = title
        return x

    slide(0, "Climate and Energy").placeholders[1].text = "Period 3\nSam Lee, Ana Ruiz"
    x = slide(3, "Old power against new power")
    for i, lines in ((1, ["Coal and oil", "Cheap to build", "Run out one day"]), (2, ["Wind and solar", "No fuel to buy", "Need storage"])):
        frame = x.placeholders[i].text_frame
        frame.text = lines[0]
        for line in lines[1:]:
            par = frame.add_paragraph()
            par.text, par.level = line, 1
    x = slide(1, "The greenhouse effect")
    frame = x.placeholders[1].text_frame
    for text, low in (("CO", ""), ("2", "-25000"), (" traps heat near the ground", "")):
        run = frame.paragraphs[0].add_run()
        run.text = text
        if low:
            run.font._element.set("baseline", low)
    par = frame.add_paragraph()
    par.add_run().text = "Read more at "
    run = par.add_run()
    run.text = "the science page"
    run.hyperlink.address = "https://example.com/science"
    x.notes_slide.notes_text_frame.text = "Say this slowly."
    x = slide(5, "How a turbine makes power")
    boxes = []
    for i, text in enumerate(("Wind", "Blades", "Grid")):
        boxes.append(x.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.5 + 2.5 * i), Inches(3), Inches(1.7), Inches(1)))
        boxes[-1].text = text
    for a, b in pairwise(boxes):
        line = x.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, 0, 0, 0, 0)
        line.begin_connect(a, 3)
        line.end_connect(b, 1)
    x = slide(5, "Wind speed against power")
    data = XyChartData()
    series = data.add_series("Power")
    for u, v in ((3, 1), (6, 8), (9, 27)):
        series.add_data_point(u, v)
    x.shapes.add_chart(XL_CHART_TYPE.XY_SCATTER, Inches(1), Inches(1.8), Inches(8), Inches(5), data)
    x = slide(5, "What it costs")
    table = x.shapes.add_table(3, 2, Inches(1), Inches(2), Inches(8), Inches(1.5)).table
    for r, row in enumerate((("Source", "Cost"), ("Coal", "$70"), ("Wind", "$40"))):
        for c, text in enumerate(row):
            table.cell(r, c).text = text
    x = slide(5, "The coast")
    x.shapes.add_picture(BytesIO(_jpeg()), Inches(1), Inches(2), width=Inches(5))
    x = slide(1, "Only if asked")
    x.placeholders[1].text = "A spare slide"
    x._element.set("show", "0")
    path = tmp_path / "Climate.pptx"
    p.save(path)
    return path


def _said(path: Path) -> list[Counter]:
    out = []
    for s in read(path):
        parts = [s.title, *(ln.text for ln in s.lines), *(c for t in s.tables for row in t for c in row)]
        out.append(words(" ".join(parts)))
    return out


# ------------------------------------------------------------------------- is it asked for?
@pytest.mark.parametrize("asked", [
    "edit this ppt slide and amke it more beuaiktful",
    "make my Coral Reefs powerpoint more beautiful",
    "redesign these slides", "give it a new look", "fix the design of my presentation",
    "make the slides more creative and add a slide about costs",
    "can you make a more beautiful version of this deck",
])  # fmt: skip
def test_a_new_look_is_heard(asked) -> None:
    assert deck_restyle.wanted(asked)


@pytest.mark.parametrize("asked", [
    "make slide 3 prettier", "change the title to Hello", "make a nice chart of sales", "add a professional table",
    "make the title bigger", "translate it to French", "make the chart look nicer", "",
])  # fmt: skip
def test_a_smaller_change_is_not_a_new_look(asked) -> None:
    assert not deck_restyle.wanted(asked)


# ------------------------------------------------------------------------- a deck
def test_nothing_is_lost_from_a_messy_deck(messy, tmp_path) -> None:
    from pptx import Presentation

    out = tmp_path / "out.pptx"
    before, original = _said(messy), messy.read_bytes()
    done = asyncio.run(deck_restyle.restyle(messy, "make it beautiful", ask=_silent, target=out))
    assert done.slides == 8 and messy.read_bytes() == original
    after = _said(out)
    for i, (was, now) in enumerate(zip(before, after, strict=True), 1):
        assert not was - now, f"slide {i} lost {was - now}"
    new = Presentation(str(out))
    slides = list(new.slides)
    links = [r.hyperlink.address for s in slides for sh in s.shapes if sh.has_text_frame for p in sh.text_frame.paragraphs for r in p.runs]
    assert "https://example.com/science" in links
    assert slides[2].notes_slide.notes_text_frame.text == "Say this slowly."
    assert slides[-1]._element.get("show") == "0"
    assert any(sh.has_chart for sh in slides[4].shapes if hasattr(sh, "has_chart"))
    assert any(sh.shape_type == 13 for sh in slides[6].shapes)
    assert new.slide_width > new.slide_height * 1.7


def test_a_kept_flowchart_is_big_flat_and_whole(messy, tmp_path) -> None:
    from pptx import Presentation

    out = tmp_path / "out.pptx"
    asyncio.run(deck_restyle.restyle(messy, "", ask=_silent, target=out))
    slide = list(Presentation(str(out)).slides)[3]
    boxes = [sh for sh in slide.shapes if sh.has_text_frame and sh.text_frame.text in ("Wind", "Blades", "Grid")]
    assert len(boxes) == 3
    assert boxes[0].width > 1.7 * 914400  # grown to fill its card
    assert all(b.fill.type == 1 for b in boxes)  # a plain colour the white words can be read on
    assert len(slide._element.xpath(".//p:cxnSp")) == 2


def test_the_designer_names_lines_and_never_writes_them(messy, tmp_path) -> None:
    async def ask(system: str, prompt: str):
        if "art director" not in system:
            return "", 0.0
        assert "1. Coal and oil" in prompt
        plan = {"theme": "slate", "colours": "leaf", "icon": "leaf", "cover": "none", "slides": [
            {"n": 2, "layout": "comparison", "left": {"head": 1, "lines": [2, 3], "icon": "factory"}, "right": {"head": 4, "lines": [5, 6], "icon": "sun"}},
            {"n": 3, "layout": "points", "points": [{"line": 1, "icon": "cloud"}, {"line": 99, "text": "made up"}]},
        ]}  # fmt: skip
        return json.dumps(plan), 0.01

    out = tmp_path / "out.pptx"
    done = asyncio.run(deck_restyle.restyle(messy, "nicer", ask=ask, target=out))
    assert done.look == "leaf" and done.cost_usd == pytest.approx(0.01)
    assert not _said(messy)[2] - _said(out)[2]
    assert "made" not in _said(out)[2]


def test_a_new_look_goes_through_ledger(messy) -> None:
    done = asyncio.run(ledger.run_ledger("make it more beautiful", files=[str(messy)], ask=_silent, asked="amke it more beuaiktful"))
    assert done.kind == "look" and done.changes and "8 slides" in done.headline
    assert Path(done.outputs[0]).name == "Climate (edited by Pyxi).pptx" and Path(done.outputs[0]).is_file()


def test_the_same_file_keeps_a_backup(messy, tmp_path) -> None:
    was = messy.read_bytes()
    done = asyncio.run(ledger.run_ledger("redesign it in this file", files=[str(messy)], ask=_silent, in_place=True, backups=tmp_path / "backups", restyle=True))
    assert done.outputs == [str(messy)] and messy.read_bytes() != was
    assert [b.read_bytes() for b in (tmp_path / "backups").iterdir()] == [was]


def test_what_else_they_asked_for_is_done_first(messy) -> None:
    asked = []

    async def ask(system: str, prompt: str):
        asked.append(system[:40])
        if "done by someone else" in prompt and "These edits failed" not in prompt:
            return json.dumps({"edits": [{"file": 0, "op": "add_slide", "title": "Planting trees", "bullets": ["Trees store carbon"]}], "summary": "Added it."}), 0.0
        return "", 0.0

    done = asyncio.run(ledger.run_ledger("x", files=[str(messy)], ask=ask, asked="redesign it and add a slide about planting trees", restyle=True))
    said = sum(_said(Path(done.outputs[0])), Counter())
    assert said["planting"] and said["carbon"] and "9 slides" in done.headline


def test_one_named_slide_is_not_the_whole_deck(messy) -> None:
    async def ask(system: str, prompt: str):
        assert "art director" not in system
        return json.dumps({"edits": [], "summary": "Nothing to do."}), 0.0

    done = asyncio.run(ledger.run_ledger("nicer", files=[str(messy)], ask=ask, asked="make slide 3 more beautiful", restyle=True))
    assert done.kind != "look"


# ------------------------------------------------------------------------- a Word document
@pytest.fixture
def report(tmp_path) -> Path:
    from docx import Document
    from docx.enum.text import WD_BREAK
    from docx.shared import Pt, RGBColor

    d = Document()
    run = d.add_paragraph().add_run("Reef Club Report")
    run.bold, run.font.size, run.font.name = True, Pt(20), "Comic Sans MS"
    d.add_paragraph()
    d.add_paragraph("By Sam Lee and Ana Ruiz")
    d.add_paragraph().add_run("What we did").bold = True
    p = d.add_paragraph("    We counted fish on ")
    p.runs[0].font.color.rgb = RGBColor(255, 0, 0)
    p.add_run("three").italic = True
    p.add_run(" reefs over the summer, and wrote down the temperature of the water each time.")
    d.add_paragraph("- Counted clownfish")
    d.add_paragraph("Tip: go early, before the wind picks up.")
    d.add_picture(BytesIO(_jpeg()))
    for text in ("Clean the numbers.", "Draw the graph."):
        d.add_paragraph(text, style="List Number")
    t = d.add_table(4, 3, style="Table Grid")
    for r, row in enumerate((("Reef", "June", "July"), ("North", "12", "15"), ("West", "8", "9"), ("Total", "20", "24"))):
        for c, text in enumerate(row):
            t.cell(r, c).text = text
    d.add_paragraph("Turn over.").add_run().add_break(WD_BREAK.PAGE)
    d.add_heading("Next year", 1)
    last = d.add_paragraph()
    last.add_run().add_break(WD_BREAK.PAGE)
    last.add_run("On a page of its own.")
    d.add_paragraph("We would like a second boat.")
    path = tmp_path / "Report.docx"
    d.save(path)
    return path


def test_a_word_file_gets_the_look_and_keeps_its_words(report, tmp_path) -> None:
    from docx import Document

    out = tmp_path / "out.docx"
    done = asyncio.run(file_looks.document(report, out, None))
    d = Document(str(out))
    by_text = {p.text.strip(): p for p in d.paragraphs}
    assert by_text["Reef Club Report"].style.name == "Title" and "2B2F38" not in by_text["Reef Club Report"]._p.xml
    assert by_text["What we did"].style.name == "Heading 1"
    assert by_text["Counted clownfish"].style.name == "List Bullet"
    assert by_text["Tip: go early, before the wind picks up."].style.name == "Note"
    assert by_text["Clean the numbers."].style.name == "List Number"
    assert 'w:type="page"' in by_text["Turn over."]._p.xml and by_text["On a page of its own."].paragraph_format.page_break_before
    body = next(p for t, p in by_text.items() if t.startswith("We counted"))
    assert body.runs[0].font.color.rgb is None and any(r.italic and r.text == "three" for r in body.runs)
    assert "Comic Sans" not in d.element.xml
    assert len(d.inline_shapes) == 1 and d.tables[0].cell(3, 2).text == "24"
    assert d.tables[0].cell(1, 1).paragraphs[0].alignment == 2  # figures to the right
    assert "Page" in d.sections[0].footer.paragraphs[0].text
    assert "2 headings" in done.what


def test_colours_that_mean_something_in_a_table_stay(report, tmp_path) -> None:
    from docx import Document
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    d = Document(str(report))
    for r, colour in ((1, "FF9999"), (2, "99FF99"), (3, "9999FF")):
        d.tables[0].cell(r, 1)._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:fill="{colour}"/>'))
    d.save(report)
    asyncio.run(file_looks.document(report, tmp_path / "out.docx", None))
    xml = Document(str(tmp_path / "out.docx")).tables[0]._tbl.xml
    assert all(c in xml for c in ("FF9999", "99FF99", "9999FF"))


def test_a_letter_gets_no_title_band(tmp_path) -> None:
    from docx import Document

    d = Document()
    for line in ("Dear Ms Ruiz,", "Thank you for the tour of the lab last week. We learned a lot from it.", "It was kind of you to answer all of our questions.", "Yours sincerely,", "Sam Lee"):
        d.add_paragraph(line)
    d.save(tmp_path / "letter.docx")
    asyncio.run(file_looks.document(tmp_path / "letter.docx", tmp_path / "out.docx", None))
    out = Document(str(tmp_path / "out.docx"))
    assert out.paragraphs[0].text == "Dear Ms Ruiz," and not any(p.style.name.startswith("Title") for p in out.paragraphs)


# ------------------------------------------------------------------------- a spreadsheet
@pytest.fixture
def budget(tmp_path) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import PatternFill

    w = Workbook()
    s = w.active
    s.title = "Sales"
    s["A1"] = "Bake sale 2026"
    for row in ((), ("Item", "Sold", "Price", "Income"), ("Brownies", 24, 1.5, "=B4*C4"), ("Cookies", 40, 1, "=B5*C5"), ("Total", "=SUM(B4:B5)", None, "=SUM(D4:D5)"),
                (), ("Helpers",), ("Name", "Status"), ("Ana", "Done"), ("Ben", "Not started")):  # fmt: skip
        s.append(row)
    rota = w.create_sheet("Rota")
    for row in (("Day", "Who"), ("Mon", "Ana"), ("Tue", "Ben"), ("Wed", "Cy")):
        rota.append(row)
    for r, colour in ((2, "FF9999"), (3, "99FF99"), (4, "9999FF")):
        rota.cell(r, 2).fill = PatternFill("solid", fgColor=colour)
    w.create_sheet("Empty")
    path = tmp_path / "Bake sale.xlsx"
    w.save(path)
    return path


def test_a_sheet_gets_the_look_and_keeps_every_cell(budget) -> None:
    from openpyxl import load_workbook

    done = asyncio.run(ledger.run_ledger("make my spreadsheet look beautiful", files=[str(budget)], ask=_silent))
    assert done.kind == "look" and "3 tables" in done.headline
    was, now = load_workbook(budget), load_workbook(done.outputs[0])
    for ws in was.worksheets:
        assert {k: c.value for k, c in ws._cells.items() if c.value is not None} == {k: c.value for k, c in now[ws.title]._cells.items() if c.value is not None}
    s = now["Sales"]
    assert s["A3"].fill.fill_type == "solid" and s["A9"].fill.fgColor.rgb == s["A3"].fill.fgColor.rgb
    assert s["C5"].number_format == s["D4"].number_format == "#,##0.00" and s["B4"].number_format == "General"
    assert s["A6"].font.bold and not s.sheet_view.showGridLines
    assert [now["Rota"].cell(r, 2).fill.fgColor.rgb[-6:] for r in (2, 3, 4)] == ["FF9999", "99FF99", "9999FF"]


@pytest.mark.parametrize("asked", ["make the header row look nicer", "make column B look professional"])
def test_one_part_of_a_sheet_is_an_ordinary_edit(budget, asked) -> None:
    async def ask(system: str, prompt: str):
        return json.dumps({"edits": [], "summary": "ok"}), 0.0

    assert asyncio.run(ledger.run_ledger(asked, files=[str(budget)], ask=ask, asked=asked)).kind != "look"


def test_years_are_never_given_cents(tmp_path) -> None:
    from openpyxl import Workbook

    ws = Workbook().active
    for row in (("Year", "Cost"), (2024, 1.5), (2025, 2)):
        ws.append(row)
    file_looks._figures(ws, 1, 3, 1, 2)
    assert ws["A2"].number_format == "General" and ws["B3"].number_format == "#,##0.00"


# ------------------------------------------------------------------------- new decks with photos
def test_a_gallery_has_a_photo_for_each_thing_or_none(tmp_path) -> None:
    b = deck_build.Builder("t", "T", ask=_silent, folder=tmp_path)
    assert "gallery" in b.allowed() and "table" not in b.allowed()
    assert "gallery" not in deck_build.Builder("t", "T", ask=_silent, folder=tmp_path, google=True).allowed()
    items = [{"head": h, "text": "A line about it", "find": h, "icon": "leaf", "_image": _jpeg()} for h in ("Clownfish", "Reef shark", "Turtle")]
    s = deck_build.Slide(2, "gallery", "Who lives there", "p", spec={"items": items}, state="written")
    assert b.ready(s, "D", "", 0)["layout"] == "gallery"
    del items[1]["_image"]
    short = b.ready(s, "D", "", 0)
    assert short["layout"] == "bullets" and len(short["bullets"]) == 3 and short["image"]
    w = design.DeckWriter(design.THEMES["slate"], "D")
    for spec in (b.ready(s, "D", "", 0), {"layout": "gallery", "title": "x", "items": [{**i, "image": _jpeg()} for i in items]}):
        w.add(spec)
    assert w.n == 2 and not w.problems


def test_three_galleries_running_is_one_too_many(tmp_path) -> None:
    b = deck_build.Builder("t", "T", ask=_silent, folder=tmp_path)
    plan = [{"layout": "gallery", "title": f"T{i}", "point": f"P{i}"} for i in range(5)]
    assert [s.layout for s in b.put_right(plan, None)] == ["title", "gallery", "gallery", "bullets", "gallery", "gallery", "closing"]


def test_photos_are_photos_and_none_is_used_twice(monkeypatch) -> None:
    def pic(name: str, mime: str = "image/jpeg"):
        return pictures.Picture(f"https://upload.wikimedia.org/{name}", name, "Photo: Ana, CC0, Wikimedia Commons", 1600, 900, mime)

    async def find(what, n=8, wide=None):
        return [pic("chart.png", "image/png"), pic("reef.jpg"), pic("shark.jpg")]

    async def fetch(p):
        return p.url.encode()

    monkeypatch.setattr(pictures, "find", find)
    monkeypatch.setattr(pictures, "fetch", fetch)
    seen = []

    async def ask(system, prompt):
        seen.append(prompt)
        return {"places": {"A": [1], "B": [1, 2]}}

    a, b = {}, {}
    asyncio.run(deck_photos.fill([deck_photos.Spot("reef", "", a), deck_photos.Spot("shark", "", b)], ask))
    assert "chart.png" not in seen[0]
    assert {a["_url"][-8:], b["_url"][-8:]} == {"reef.jpg", "hark.jpg"}


def test_a_lone_number_among_pictures_gets_one_too() -> None:
    points = [design.Point("", "Warm water", "sun"), design.Point("", "Dirty rain", ""), design.Point("", "Too much fishing", "ship"), design.Point("", "Something else", "")]
    icons = [p.icon for p in design.iconed(points)]
    assert icons == ["sun", "rain", "ship", "check"]
    assert [p.icon for p in design.iconed([design.Point("", "a", "sun"), design.Point("", "b"), design.Point("", "c")])] == ["sun", "", ""]


def test_a_long_credit_is_shortened_not_cut() -> None:
    w = design.DeckWriter(design.THEMES["slate"], "D")
    slide = w._slide()
    w._credit(slide, {"credit": "Photo: Lawrence Alma Tadema, painter; James Davis Cooper, engraver, Public domain, Wikimedia Commons"}, 1, 1, 2.6)
    said = slide.shapes[-1].text_frame.text
    assert said.startswith("Photo: Lawrence Alma Tadema, Public domain") and not w.problems
