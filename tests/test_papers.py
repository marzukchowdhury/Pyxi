"""A student's paper laid out the way its course wants it (agents/papers.py), and the PDF of it
looking the same (agents/word_looks.py)."""

from __future__ import annotations

import json

import pytest
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX
from docx.shared import Pt
from pypdf import PdfReader

from pyxi.agents import papers, pixel_render
from pyxi.companion import coursework


def _messy(path):
    d = Document()
    d.add_paragraph("Sam Rivera")
    d.add_paragraph("ENG 102   Prof. Dana Okafor")
    d.add_paragraph("")
    d.add_paragraph("")
    t = d.add_paragraph()
    t.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = t.add_run("Sleep and Phones")
    r.bold, r.font.size = True, Pt(20)
    d.add_paragraph().add_run("INTRODUCTION").bold = True
    p = d.add_paragraph("     Carter found that  ")
    p.add_run("late screens").italic = True
    p.add_run(" cost sleep.")
    d.add_paragraph("- blue light")
    table = d.add_table(rows=2, cols=2)
    table.cell(0, 0).text, table.cell(1, 1).text = "Habit", "6.7"
    d.add_paragraph("Q1. Why is a class survey weak?")
    d.add_paragraph("It is one class.")
    d.add_paragraph("Sources")
    d.add_paragraph("Twenge, J. (2018). Sleep.")
    d.add_paragraph("Carter, B. (2016). Screens.")
    d.add_paragraph("https://www.example.com/sleep")
    d.save(str(path))
    return path


async def _ask(system, prompt):
    return json.dumps({
        "roles": {"0": "detail", "1": "detail", "4": "title", "5": "h1", "7": "list", "8": "question", "10": "sources",
                  "11": "source", "12": "source", "13": "source"},
        "details": {"student": "Sam Rivera", "course": "ENG 102", "instructor": "Prof. Dana Okafor", "due": "1 May 2030"},
        "capitals": {"5": "Introduction", "4": "A better title"},
    }), 0.001  # fmt: skip


def _lines(path):
    return [p for p in Document(str(path)).paragraphs if p.text.strip()]


async def test_apa_has_a_title_page_page_numbers_and_sources_in_order(tmp_path):
    src = _messy(tmp_path / "essay.docx")
    before = src.read_bytes()
    laid = await papers.lay_out(src, "apa", {}, _ask)
    assert laid.path.name == "essay (APA style).docx" and src.read_bytes() == before
    lines = _lines(laid.path)
    words = [p.text for p in lines]
    assert words[:6] == ["Sleep and Phones", "Sam Rivera", "[School]", "ENG 102", "Prof. Dana Okafor", "[Due date]"]
    # A date the paper never says is not taken from the model: it is marked for them to fill in.
    assert lines[5].runs[0].font.highlight_color == WD_COLOR_INDEX.YELLOW and "[Due date]" in laid.notes[0]
    assert words[6] == "Sleep and Phones" and lines[6].paragraph_format.page_break_before
    assert "Introduction" in words and lines[words.index("Introduction")].style.name == "Heading 1"
    refs = words.index("References")
    assert words[refs + 1 :][:2] == ["Carter, B. (2016). Screens.", "https://www.example.com/sleep"]
    assert lines[refs + 1].paragraph_format.first_line_indent < 0
    doc = Document(str(laid.path))
    assert "PAGE" in doc.sections[0].header._element.xml and doc.styles["Normal"].paragraph_format.line_spacing == 2
    body = next(p for p in lines if p.text.startswith("Carter found"))
    assert body.text == "Carter found that late screens cost sleep." and any(r.italic for r in body.runs)
    assert any("only a link" in n for n in laid.notes)


async def test_mla_and_the_clean_one(tmp_path):
    src = _messy(tmp_path / "essay.docx")
    mla = await papers.lay_out(src, "mla", {"due": "14 January 2027"}, _ask)
    words = [p.text for p in _lines(mla.path)]
    assert words[:5] == ["Sam Rivera", "Prof. Dana Okafor", "ENG 102", "14 January 2027", "Sleep and Phones"]
    assert "Works Cited" in words
    assert Document(str(mla.path)).sections[0].header.paragraphs[-1].text.startswith("Rivera ")
    clean = await papers.lay_out(src, "clean", {}, _ask)
    words = [p.text for p in _lines(clean.path)]
    assert words[0] == "Sleep and Phones" and words[1].startswith("Sam Rivera") and "Sources" in words
    assert not any("[" in w for w in words)  # nothing to fill in on a handout
    assert len(Document(str(clean.path)).tables) == 1


async def test_a_model_that_answers_nonsense_leaves_it_to_the_looks(tmp_path):
    async def broken(system, prompt):
        return "sorry", 0.0

    laid = await papers.lay_out(_messy(tmp_path / "essay.docx"), "clean", {}, broken)
    lines = _lines(laid.path)
    assert lines[0].text == "Sam Rivera" or lines[0].text == "Sleep and Phones"
    assert next(p for p in lines if p.text == "INTRODUCTION").style.name == "Heading 1"
    everything = " ".join(p.text for p in lines)
    assert "ENG 102" in everything and "Prof. Dana Okafor" in everything


async def test_sections_only_when_asked(tmp_path):
    async def ask(system, prompt):
        return json.dumps({"roles": {}, "headings": [{"before": 1, "text": "Causes"}]}), 0.0

    d = Document()
    for t in ("First thought on it.", "One cause was money.", "It ended."):
        d.add_paragraph(t)
    d.save(str(tmp_path / "wall.docx"))
    plain = await papers.lay_out(tmp_path / "wall.docx", "clean", {}, ask)
    assert "Causes" not in [p.text for p in _lines(plain.path)]
    put = await papers.lay_out(tmp_path / "wall.docx", "clean", {}, ask, task="organise my assignment")
    assert [p.text for p in _lines(put.path)] == ["First thought on it.", "Causes", "One cause was money.", "It ended."]


async def test_the_pdf_keeps_the_title_page_and_the_numbers(tmp_path):
    laid = await papers.lay_out(_messy(tmp_path / "essay.docx"), "mla", {"due": "14 January 2027"}, _ask)
    n = pixel_render.to_pdf(laid.path, tmp_path / "essay.pdf")
    pages = [p.extract_text() for p in PdfReader(str(tmp_path / "essay.pdf")).pages]
    assert n == len(pages) == 2  # the works cited start a page of their own
    assert "Rivera 1" in pages[0] and "Rivera 2" in pages[1] and "Works Cited" in pages[1]


def test_the_style_they_used_last_time_is_kept(tmp_path):
    coursework.keep(tmp_path, style="mla", student="Sam Rivera", course="ENG 102")
    coursework.keep(tmp_path, style="", school="Example College")
    assert coursework.last_time(tmp_path) == {"style": "mla", "student": "Sam Rivera", "school": "Example College"}
    assert papers.style_in("put this in APA please") == "apa" and papers.style_in("make it nice") == ""


@pytest.mark.parametrize("ext", [".xlsx", ".rtf"])
async def test_other_files_are_said_not_tried(tmp_path, ext):
    f = tmp_path / f"a{ext}"
    f.write_text("x")
    with pytest.raises(ValueError, match="Word, text and typed PDF"):
        await papers.lay_out(f, "apa", {}, None)
