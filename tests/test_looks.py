"""What Pyxi makes looks designed: slides, documents, sheets and their PDFs."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from pyxi.agents import deck_design as design
from pyxi.agents import doc_looks, vector
from pyxi.agents.palettes import PALETTES, contrast, suits
from pyxi.scenes.diagram import ICONS

ROOT = Path(__file__).resolve().parents[1]
PLAN = """# Weekend in Kyoto
*A two day plan*

Go early. See the famous places before nine.

## Day one

- Kiyomizu-dera at **6:00**
  - Coffee after
> **Tip:** Buy the day pass at the station.

| Item | Each | For two |
|---|---:|---:|
| Hotel | $140 | $140 |
| Passes | $8 | $16 |
| Total | | $156 |

1. Book the hotel
2. Reserve dinner

- [ ] Passport
- [x] Adapter

## Getting there

1. Train from Osaka
2. Subway east
"""


@pytest.mark.parametrize("look", PALETTES.values(), ids=lambda p: p.key)
def test_words_can_be_read_in_every_colour(look) -> None:
    assert contrast(look.accent, "FFFFFF") >= 4.5 and contrast(look.ink, "FFFFFF") >= 7
    assert contrast(look.ink, look.soft) >= 7 and contrast(look.muted, "FFFFFF") >= 4.5
    assert contrast(look.accent, look.soft) >= 3.9  # the bold word that opens a note


def test_the_colours_go_with_the_subject() -> None:
    assert suits("The water cycle", "").key == "ocean"
    assert suits("Our solar system").key == "space"
    assert suits("Qzx").key == "indigo"  # about nothing it knows


def test_the_slides_have_the_same_pictures_as_the_boards() -> None:
    source = (ROOT / "desktop/src/renderer/src/overlay/diagramIcons.ts").read_text(encoding="utf-8")

    def circle(m: re.Match[str]) -> str:
        x, y, r = (float(v) for v in m.groups())
        return f"M{x - r:g} {y:g}a{r:g} {r:g} 0 1 0 {2 * r:g} 0a{r:g} {r:g} 0 1 0 {-2 * r:g} 0"

    drawn = {
        name: re.sub(r"\$\{c\(([\d.]+), ([\d.]+), ([\d.]+)\)\}", circle, path)
        for name, path in re.findall(r"""^  "?(\w+)"?: \["\w+", ["`]([^"`]+)["`]\]""", source, re.M)
    }
    assert set(drawn) == set(vector.icons()) == set(ICONS)
    for name, path in drawn.items():
        ours, theirs = (vector.segments(p) for p in (vector.icons()[name], path))
        assert [s for s, _ in ours] == [s for s, _ in theirs], name
        assert all(a == pytest.approx(b, abs=0.01) for (_, a), (_, b) in zip(ours, theirs, strict=True)), name


def test_every_picture_stays_on_its_square() -> None:
    for name in vector.icons():
        for _, points in vector.segments(vector.icons()[name]):
            assert all(-1.5 <= v <= 25.5 for v in points), name


def test_a_deck_in_the_colours_of_its_subject(tmp_path) -> None:
    from PIL import Image

    Image.new("RGB", (900, 600), "#336699").save(tmp_path / "p.png")
    photo = {"image": (tmp_path / "p.png").read_bytes(), "credit": "Photo: Example Person, CC0"}
    points = [{"head": h, "text": "What it does, in a line.", "icon": i} for h, i in (("Sun warms it", "sun"), ("Clouds form", "cloud"), ("Rain falls", "rain"), ("It collects", "wave"))]
    slides = [
        {"layout": "title", "title": "The Water Cycle", "subtitle": "How water travels", **photo},
        {"layout": "title", "title": "The Water Cycle"},
        {"layout": "cycle", "title": "It never stops", "steps": [{"label": p["head"], "text": p["text"], "icon": p["icon"]} for p in points]},
        *({"layout": "bullets", "title": f"{n} things", "bullets": points[:n]} for n in (2, 3, 4)),
        {"layout": "bullets", "title": "Where it goes", "bullets": points[:3], **photo},
        {"layout": "closing", "takeaways": ["Water moves in a loop"], "next": "Look at a puddle."},
    ]
    for base, colours, google in (("forest", "ocean", False), ("dusk", "space", False), ("paper", "brick", True)):
        theme = design.tinted(design.THEMES[base], PALETTES[colours], "drop")
        if google:
            theme = design.for_google(theme)
        w = design.DeckWriter(theme, "The Water Cycle", google=google)
        for s in slides:
            w.add({**s, "notes": "Say this."})
        found = design.audit(w.save(tmp_path / f"{base}.pptx"), theme, w.placed, w.charts)
        assert (found.slides, found.problems, w.problems) == (len(slides), [], []), base


def _document(tmp_path: Path, md: str = PLAN):
    from docx import Document

    doc_looks.write(md, tmp_path / "d.docx")
    return Document(str(tmp_path / "d.docx"))


def test_a_plan_is_a_designed_document_made_of_ordinary_words(tmp_path) -> None:
    doc = _document(tmp_path)
    by = [(p.style.name, p.text) for p in doc.paragraphs]
    assert by[:3] == [("Title", "Weekend in Kyoto"), ("Title Line", "A two day plan"), ("Subtitle", "Go early. See the famous places before nine.")]
    assert ("Heading 1", "Day one") in by and ("List Bullet 2", "Coffee after") in by
    assert ("Note", "Tip  Buy the day pass at the station.") in by
    assert ("Normal", "☐\tPassport") in by and ("Normal", "☑\tAdapter") in by
    assert not any(mark in text for _, text in by for mark in ("**", "- [", "> "))
    table = doc.tables[0]
    assert table.cell(1, 1).paragraphs[0].alignment == 2  # figures line up on the right
    assert all(r.bold for r in table.cell(3, 2).paragraphs[0].runs)  # the total stands out
    lists = [p._p.pPr.numPr.numId.val for p in doc.paragraphs if p.style.name == "List Number"]
    assert lists[0] == lists[1] != lists[2] == lists[3]  # the second list starts at 1 again
    # White words have their dark band with them, not only in the style: GenOffice needs it.
    assert doc.paragraphs[0]._p.xpath("string(./w:pPr/w:shd/@w:fill)") == suits("Weekend in Kyoto", PLAN).ink


def test_a_letter_stays_a_letter(tmp_path) -> None:
    doc = _document(tmp_path, "Dear Ms. Rivera,\n\nI am writing about the internship.\n\nKind regards,\n\nSam\n")
    assert [p.text for p in doc.paragraphs] == ["Dear Ms. Rivera,", "I am writing about the internship.", "Kind regards,", "Sam"]
    assert not doc.element.xpath(".//w:shd") and not doc.sections[0].footer.paragraphs[0].text


def test_the_pdf_of_it_has_the_same_look(tmp_path) -> None:
    import pypdfium2

    from pyxi.agents.pixel_render import to_pdf

    md = tmp_path / "plan.md"
    md.write_text(PLAN, encoding="utf-8")
    to_pdf(md, tmp_path / "plan.pdf")
    page = pypdfium2.PdfDocument(tmp_path / "plan.pdf")[0]
    words = page.get_textpage()
    said = words.get_text_range()
    assert "Weekend in Kyoto" in said and "Page 1 of 1" in said and "Passport" in said and "☐" in said
    look, seen = suits("Weekend in Kyoto", PLAN), page.render(scale=1).to_pil().convert("RGB")

    def near(at: tuple[int, int], colour: str) -> bool:
        return all(abs(a - int(colour[i : i + 2], 16)) < 14 for a, i in zip(seen.getpixel(at), (0, 2, 4), strict=True))

    find, spots = words.search("Weekend"), []
    while at := find.get_next():
        spots.append(words.get_charbox(at[0]))
    left, low, _, high = max(spots, key=lambda box: box[1])  # the title, not the page's foot
    top = page.get_height() - high
    assert near((int(left) - 12, int(top)), look.ink)  # white letters are on their band
    # Nothing after the title lies over the band: the lead line starts below its stripe.
    lead, _ = words.search("Go early").get_next()
    under = page.get_height() - words.get_charbox(lead)[3]
    assert near((int(seen.width / 2), int(under) - 4), "FFFFFF") and under > page.get_height() - low + 20


@pytest.mark.parametrize("md", ["# T\n\n```\ncode\n```\n", "# T\n\n![a](b.png)\n", "A line that was cut at a width somewhere near its sixtieth letter\nand goes on here.\n"])
def test_a_file_that_is_not_a_draft_is_laid_out_as_it_was(md) -> None:
    assert not doc_looks.can_dress(md) and doc_looks.can_dress(PLAN)


def test_a_new_sheet_is_dressed_and_their_own_is_not_touched(tmp_path) -> None:
    from openpyxl import Workbook, load_workbook

    from pyxi.agents.ledger import Workbook as Ledger
    from pyxi.agents.sheet_looks import dress_sheet

    book = Workbook()
    ws = book.active
    for row in (["Group project"], [], ["Task", "Who", "Status"], ["Survey", "Sam", "Done"], ["Slides", "Ana", "Not started"]):
        ws.append(row)
    dress_sheet(ws, 3, 5, PALETTES["ocean"])
    assert ws["A3"].fill.fgColor.rgb[-6:] == PALETTES["ocean"].ink and ws["A1"].font.size == 20
    assert ws.freeze_panes == "A4" and not ws.sheet_view.showGridLines
    assert any(r.formula == ['"Done"'] for rules in ws.conditional_formatting for r in rules.rules)
    assert ws.data_validations.dataValidation  # a status is picked from a list

    own = Workbook()
    for row in (["Month", "Sales"], ["Jan", 12], ["Feb", 30]):
        own.active.append(row)
    own.save(tmp_path / "sales.xlsx")
    work = Ledger(tmp_path / "sales.xlsx")
    work.op_chart({"type": "bar", "labels": "Month", "values": "Sales"})
    after = load_workbook(work.save()).active
    assert after.max_column == 2 and not after["A1"].fill.fill_type and not after["A1"].font.bold


def test_a_graphs_axes_are_named_from_what_they_said() -> None:
    from pyxi.companion.graphfile import name_axes
    from pyxi.scenes.diagram import parse_diagram

    d = parse_diagram({
        "type": "line", "title": "Plant growth over three weeks", "steps": [{"narration": "It climbs."}],
        "items": [{"id": f"w{n}", "label": f"week {n}", "x": n, "value": v, "step": 0} for n, v in ((1, 3), (2, 5), (3, 9))],
    })  # fmt: skip
    name_axes(d, "graph my plant: week 1 3 cm, week 2 5 cm, week 3 9 cm")
    assert (d.x_name, d.y_name) == ("Week", "Plant growth (cm)")
