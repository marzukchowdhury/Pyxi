"""A quiz or a set of flashcards as something worth opening.

* **Slides** (.pptx): a quiz is a game. Every question is a slide with its choices as four big
  coloured tiles, and a press on one goes to the slide that says right or not quite, and why. Run
  straight through instead, in front of a class, it is question, answer, question, answer: the
  "not quite" slides are hidden and sit at the end. Flashcards are a pack: a card's front, then
  its back.
* **Word** (.docx): a sheet to print. A quiz has its questions on cards with rings to fill in, and
  the answers on a page of their own; flashcards are printed question beside answer, to cut along
  the dashes and fold down the middle.

Until 24 December a quiz was plain numbered lines in Word ("not just basic like this").
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pyxi.agents import deck_design as design

if TYPE_CHECKING:
    from pyxi.agents.sage import Deck, Question

LETTERS = "ABCDEFGH"
INK, PAPER, SHEET, SOFT, BUTTER = "15131A", "FBF6EA", "FFFFFF", "6B655A", "FFD84D"
GOOD, BAD = "17915A", "D8432B"
TILES = ("2C62D6", "D9502E", "17855A", "7A4BD0", "B4377C", "0F7F8C", "8A5A12", "444B5A")
HEAD, BODY = "Segoe UI Black", "Segoe UI"
W, H = 13.333, 7.5


# ---------------------------------------------------------------------------- slides
class _Slides:
    def __init__(self) -> None:
        from pptx import Presentation
        from pptx.util import Inches

        self.prs = Presentation()
        self.prs.slide_width, self.prs.slide_height = Inches(W), Inches(H)

    def slide(self, title: str, back: str, notes: str = "") -> Any:
        """A blank slide whose title is a real one, kept off the page: the outline, a screen
        reader and the slide list still have it."""
        from pptx.util import Inches, Pt

        s = self.prs.slides.add_slide(self.prs.slide_layouts[5])
        s.background.fill.solid()
        s.background.fill.fore_color.rgb = design._rgb(back)
        s.shapes.title.text = title
        t = s.shapes.title
        t.left, t.top, t.width, t.height = Inches(0), Inches(-1.2), Inches(W), Inches(0.8)
        t.text_frame.word_wrap = False
        for r in t.text_frame.paragraphs[0].runs:
            r.font.size = Pt(12)
        if notes:
            s.notes_slide.notes_text_frame.text = notes
        return s

    def box(self, s: Any, x: float, y: float, w: float, h: float, fill: str, *, line: str = "", round_: float = 0.12, kind: str = "round", name: str = "") -> Any:
        from pptx.enum.shapes import MSO_SHAPE
        from pptx.util import Inches, Pt

        shape = {"round": MSO_SHAPE.ROUNDED_RECTANGLE, "disc": MSO_SHAPE.OVAL, "flat": MSO_SHAPE.RECTANGLE}[kind]
        b = s.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
        if kind == "round":
            b.adjustments[0] = min(0.5, round_ / min(w, h))
        b.shadow.inherit = False
        b.fill.solid()
        b.fill.fore_color.rgb = design._rgb(fill)
        if line:
            b.line.color.rgb = design._rgb(line)
            b.line.width = Pt(2.25)
        else:
            b.line.fill.background()
        if name:
            b.name = name
        return b

    def words(self, shape: Any, text: str, big: float, small: float, colour: str, *, font: str = BODY, align: str = "left", inset: tuple[float, float] = (0.3, 0.15), left: float | None = None) -> None:
        """Words in a shape, as large as they fit."""
        from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
        from pptx.util import Emu, Inches, Pt

        tf = shape.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        l_in = inset[0] if left is None else left
        tf.margin_left, tf.margin_right = Inches(l_in), Inches(inset[0])
        tf.margin_top = tf.margin_bottom = Inches(inset[1])
        w = Emu(shape.width).inches - l_in - inset[0]
        h = Emu(shape.height).inches - 2 * inset[1]
        paras = [design._clean(p) for p in text.split("\n") if p.strip()] or [""]
        size = design.fit(paras, font, w, h, big, small, bold=True)
        if size is None:
            size, paras = small, design.cut_to_fit(paras, font, small, w, h, bold=True)
        for i, words in enumerate(paras):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.alignment = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER}[align]
            r = p.add_run()
            r.text, r.font.size, r.font.name, r.font.bold = words, Pt(size), font, True
            r.font.color.rgb = design._rgb(colour)

    def label(self, s: Any, x: float, y: float, w: float, h: float, text: str, size: float, colour: str, *, font: str = BODY, align: str = "left", small: float | None = None) -> Any:
        from pptx.util import Inches

        t = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        self.words(t, text, size, small or size, colour, font=font, align=align, inset=(0, 0))
        return t

    def card(self, s: Any, x: float, y: float, w: float, h: float, fill: str = SHEET) -> Any:
        """A sheet on a hard shadow, as Pyxi's own cards are."""
        self.box(s, x + 0.1, y + 0.1, w, h, INK, round_=0.28)
        return self.box(s, x, y, w, h, fill, line=INK, round_=0.28)

    def button(self, s: Any, text: str, colour: str = BUTTER, ink: str = INK, w: float = 2.7) -> Any:
        b = self.box(s, W - 0.7 - w, 6.45, w, 0.62, colour, line=INK, round_=0.31, name=text)
        self.words(b, text, 17, 12, ink, align="center", inset=(0.1, 0.03))
        return b

    def path(self, s: Any, at: int, total: int, ink: str = INK, off: str = "DDD4BF") -> None:
        """How far along: a dot a question, the one being asked drawn long."""
        wide, small, gap = 0.55, 0.16, 0.11
        if total * (small + gap) > 6:
            small, gap = max(0.05, 4.4 / total), max(0.02, 1.4 / total)
        x = 0.7
        for i in range(total):
            w = wide if i == at else small
            self.box(s, x, 0.55, w, 0.16, ink if i <= at else off, round_=0.08)
            x += w + gap


def _tiles(n: int) -> list[tuple[float, float, float, float]]:
    """Where the choices stand: two by two, or one under another for two or three."""
    top, room = 3.55, 2.7
    if n <= 3:
        h = (room - 0.18 * (n - 1)) / n
        return [(0.7, top + i * (h + 0.18), W - 1.4, h) for i in range(n)]
    rows = -(-n // 2)
    w, h = (W - 1.4 - 0.25) / 2, (room - 0.22 * (rows - 1)) / rows
    return [(0.7 + (i % 2) * (w + 0.25), top + (i // 2) * (h + 0.22), w, h) for i in range(n)]


def _count(n: int, one: str) -> str:
    return f"{n} {one}{'' if n == 1 else 's'}"


def quiz_slides(deck: Deck, path: Path, origin: str = "") -> Path:
    d = _Slides()
    n = len(deck.quiz)
    first = d.slide(f"Quiz: {deck.title}", BUTTER, "Press a choice to see if it is right. Press Next, or the arrow key, to go on.")
    for i, (x, y, size) in enumerate(((9.35, 0.95, 1.75), (11.2, 1.75, 1.35), (9.0, 3.0, 1.35), (10.6, 3.35, 1.95))):
        t = d.box(first, x, y, size, size, TILES[i], line=INK, round_=0.28)
        t.rotation = (-7, 6, 5, -4)[i]
        d.words(t, LETTERS[i], size * 34, 30, "FFFFFF", font=HEAD, align="center", inset=(0, 0))
    d.label(first, 0.8, 0.95, 4, 0.5, "QUIZ", 20, INK, font=HEAD)
    d.label(first, 0.8, 1.6, 7.7, 3.2, deck.title, 60, INK, font=HEAD, small=28)
    d.label(first, 0.8, 5.05, 7.7, 0.9, _count(n, "question") + (f"\n{origin}" if origin else ""), 20, INK, small=13)
    start = d.button(first, "Start", INK, "FFFFFF")

    asks: list[Any] = []
    rights: list[Any] = []
    for i, q in enumerate(deck.quiz):
        s = d.slide(f"{i + 1}. {q.q}", PAPER, f"The answer is {LETTERS[q.answer]}: {q.choices[q.answer]}. {q.why}".strip())
        d.path(s, i, n)
        d.label(s, W - 3.7, 0.4, 3, 0.45, f"{i + 1} of {n}", 16, SOFT).text_frame.paragraphs[0].alignment = 3
        d.words(d.card(s, 0.7, 1.05, W - 1.4, 2.15), q.q, 38, 18, INK, font=HEAD, inset=(0.45, 0.2))
        asks.append(s)
        rights.append(_answer(d, q, i, n, None))
    last = d.slide("How did you do?", BUTTER)
    d.label(last, 0.8, 0.85, 11.5, 1.2, "How did you do?", 54, INK, font=HEAD)
    good, fair = max(1, round(n * 0.9)), max(1, round(n * 0.6))
    rows = [(f"{good} to {n}" if good < n else f"All {n}", "You could teach this.", GOOD), (f"{fair} to {good - 1}" if fair < good - 1 else f"{fair}", "Nearly there. Go over the ones you missed.", TILES[0]), (f"Under {fair}", "Read the notes once more, then play again.", TILES[1])]
    for i, (score, line, colour) in enumerate(rows if n >= 5 else []):
        y = 2.35 + i * 1.28
        d.words(d.box(last, 0.8, y, 2.7, 1.05, colour, line=INK, round_=0.2), score, 28, 14, "FFFFFF", font=HEAD, align="center", inset=(0.1, 0.05))
        d.label(last, 3.8, y, 8.6, 1.05, line, 25, INK, small=16)
    again = d.button(last, "Play again", INK, "FFFFFF")

    for i, q in enumerate(deck.quiz):  # after the last slide and hidden: only a press gets here
        wrong = None
        for j, (x, y, w, h) in enumerate(_tiles(len(q.choices))):
            tile = d.box(asks[i], x, y, w, h, TILES[j % len(TILES)], line=INK, round_=0.2, name=f"Choice {LETTERS[j]}")
            d.words(tile, q.choices[j], 25, 12, "FFFFFF", left=min(1.15, h + 0.1))
            k = min(0.62, h * 0.7)
            disc = d.box(asks[i], x + 0.25, y + (h - k) / 2, k, k, "FFFFFF", kind="disc", name=f"Letter {LETTERS[j]}")
            d.words(disc, LETTERS[j], k * 34, 9, TILES[j % len(TILES)], font=HEAD, align="center", inset=(0, 0))
            if j != q.answer and wrong is None:
                wrong = _answer(d, q, i, n, asks[i])
                wrong._element.set("show", "0")
            for part in (tile, disc):
                part.click_action.target_slide = rights[i] if j == q.answer else wrong
        onward = asks[i + 1] if i + 1 < n else last
        for s in (rights[i], wrong):
            if s is not None:
                b = d.button(s, "Next question" if i + 1 < n else "Finish", "FFFFFF")
                b.click_action.target_slide = onward
    start.click_action.target_slide = asks[0]
    again.click_action.target_slide = asks[0]
    d.prs.save(str(path))
    return path


def _answer(d: _Slides, q: Question, i: int, n: int, back_to: Any) -> Any:
    """The slide a press leads to. ``back_to``: they were wrong, and can go back for another try."""
    right = back_to is None
    s = d.slide(f"{i + 1}. {'The answer' if right else 'Not quite'}", GOOD if right else BAD, q.why)
    d.path(s, i, n, "FFFFFF", "7FC6A4" if right else "EE9C8D")
    d.label(s, 0.7, 1.0, 9, 1.0, f"It's {LETTERS[q.answer]}" if right else "Not quite", 50, "FFFFFF", font=HEAD)
    body = d.card(s, 0.7, 2.3, W - 1.4, 3.75)
    del body
    k = 1.5
    d.words(d.box(s, 1.15, 2.75, k, k, TILES[q.answer % len(TILES)], line=INK, round_=0.25), LETTERS[q.answer], 54, 30, "FFFFFF", font=HEAD, align="center", inset=(0, 0))
    d.label(s, 3.0, 2.65, 8.9, 1.7, q.choices[q.answer], 36, INK, font=HEAD, small=16)
    d.label(s, 1.15, 4.5, 10.8, 1.3, q.why or q.q, 22, SOFT, small=13)
    if not right:
        b = d.box(s, 0.7, 6.45, 2.4, 0.62, BAD, line="FFFFFF", round_=0.31, name="Try again")
        d.words(b, "Try again", 17, 12, "FFFFFF", align="center", inset=(0.1, 0.03))
        b.click_action.target_slide = back_to
    return s


def card_slides(deck: Deck, path: Path, origin: str = "") -> Path:
    """Flashcards as a pack: press a card to turn it over."""
    d = _Slides()
    n = len(deck.cards)
    first = d.slide(f"Flashcards: {deck.title}", BUTTER, "Press a card, or the arrow key, to turn it over.")
    for i in range(3):
        c = d.box(first, 9.0 + i * 0.35, 1.5 + i * 0.35, 3.0, 4.0, (TILES[0], TILES[1], SHEET)[i], line=INK, round_=0.28)
        c.rotation = (-9, -3, 4)[i]
        if i == 2:
            d.words(c, "?", 120, 60, INK, font=HEAD, align="center", inset=(0, 0))
    d.label(first, 0.8, 0.95, 5, 0.5, "FLASHCARDS", 20, INK, font=HEAD)
    d.label(first, 0.8, 1.6, 7.5, 3.2, deck.title, 60, INK, font=HEAD, small=28)
    d.label(first, 0.8, 5.05, 7.5, 0.9, _count(n, "card") + (f"\n{origin}" if origin else ""), 20, INK, small=13)
    before = first
    go = d.button(first, "Start", INK, "FFFFFF")
    for i, c in enumerate(deck.cards):
        colour = TILES[i % 4]
        front = d.slide(f"{i + 1}. {c.q}", colour, c.a)
        go.click_action.target_slide = front
        d.path(front, i, n, "FFFFFF", design_mix(colour))
        face = d.card(front, 1.6, 1.2, W - 3.2, 4.9)
        d.words(face, c.q, 44, 18, INK, font=HEAD, align="center", inset=(0.7, 0.4))
        turn = d.button(front, "Turn it over", "FFFFFF")
        back = d.slide(f"{i + 1}. The answer", PAPER, c.q)
        d.path(back, i, n)
        d.words(d.card(back, 1.6, 1.2, W - 3.2, 4.9, colour), c.a, 38, 16, "FFFFFF", align="center", inset=(0.7, 0.4))
        if c.where:
            d.label(back, 1.6, 6.45, 6, 0.5, f"From {c.where}", 15, SOFT, small=11)
        face.click_action.target_slide = turn.click_action.target_slide = back
        go, before = d.button(back, "Next card" if i + 1 < n else "Start again"), back
    go.click_action.target_slide = first
    del before
    d.prs.save(str(path))
    return path


def design_mix(colour: str, with_: str = "FFFFFF", share: float = 0.38) -> str:
    a, b = (tuple(int(c[k : k + 2], 16) for k in (0, 2, 4)) for c in (colour, with_))
    return "".join(f"{round(x + (y - x) * share):02X}" for x, y in zip(a, b, strict=True))


# ---------------------------------------------------------------------------- Word
def _shade(cell: Any, fill: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    shd = OxmlElement("w:shd")
    for k, v in (("val", "clear"), ("color", "auto"), ("fill", fill)):
        shd.set(qn(f"w:{k}"), v)
    cell._tc.get_or_add_tcPr().append(shd)


def _edges(cell: Any, **sides: tuple[str, int, str]) -> None:
    """The lines round a cell: left=("single", 12, "15131A")."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    box = OxmlElement("w:tcBorders")
    for side in ("top", "left", "bottom", "right"):
        style, size, colour = sides.get(side) or sides.get("all") or ("nil", 0, "auto")
        e = OxmlElement(f"w:{side}")
        for k, v in (("val", style), ("sz", str(size)), ("space", "0"), ("color", colour)):
            e.set(qn(f"w:{k}"), v)
        box.append(e)
    tc = cell._tc.get_or_add_tcPr()
    shade = tc.find(qn("w:shd"))
    if shade is not None:
        shade.addprevious(box)  # Word wants the lines before the fill
    else:
        tc.append(box)


def _pad(cell: Any, top: int = 90, side: int = 150, bottom: int = 90) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    mar = OxmlElement("w:tcMar")
    for k, v in (("top", top), ("left", side), ("bottom", bottom), ("right", side)):
        e = OxmlElement(f"w:{k}")
        e.set(qn("w:w"), str(v))
        e.set(qn("w:type"), "dxa")
        mar.append(e)
    cell._tc.get_or_add_tcPr().append(mar)


def _say(cell_or_p: Any, text: str, size: float, colour: str = INK, *, bold: bool = False, font: str = "Segoe UI", first: bool = True, align: int | None = None, after: float = 0) -> Any:
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    p = cell_or_p
    if hasattr(p, "paragraphs"):
        p = p.paragraphs[0] if first else p.add_paragraph()
    r = p.add_run(design._clean(text) if text.strip() else text)
    r.bold, r.font.size, r.font.name = bold, Pt(size), font
    r._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), font)
    r.font.color.rgb = RGBColor.from_string(colour)
    p.paragraph_format.space_before, p.paragraph_format.space_after = Pt(0), Pt(after)
    if align is not None:
        p.alignment = align
    return p


class _Sheet:
    def __init__(self, title: str) -> None:
        from docx import Document
        from docx.shared import Inches, Pt

        self.doc = Document()
        s = self.doc.sections[0]
        s.left_margin = s.right_margin = Inches(0.75)
        s.top_margin = s.bottom_margin = Inches(0.65)
        self.width = 7.0
        st = self.doc.styles["Normal"]
        st.font.name, st.font.size = "Segoe UI", Pt(11)
        st.paragraph_format.space_after = Pt(0)
        self.doc.core_properties.title = title

    def table(self, widths: Sequence[float]) -> Any:
        from docx.enum.table import WD_TABLE_ALIGNMENT
        from docx.shared import Inches

        t = self.doc.add_table(rows=1, cols=len(widths))
        t.autofit = False
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        for c, w in zip(t.columns, widths, strict=True):
            c.width = Inches(w)
            for cell in c.cells:
                cell.width = Inches(w)
        return t

    def whole(self, row: Any) -> None:
        from docx.oxml import OxmlElement

        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))

    def gap(self, points: float, keep: bool = False) -> None:
        from docx.shared import Pt

        p = self.doc.add_paragraph()
        p.paragraph_format.line_spacing = Pt(points)
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.keep_with_next = keep

    def band(self, kind: str, title: str, line: str) -> None:
        """The head of the sheet: a butter band with the title as a real heading."""
        t = self.table([self.width])
        c = t.cell(0, 0)
        _shade(c, BUTTER)
        _edges(c, all=("single", 18, INK))
        _pad(c, 170, 260, 170)
        _say(c, kind, 10, INK, bold=True, after=2)
        head = c.add_paragraph(style="Heading 1")
        _say(head, title, 25 if len(title) < 30 else 19, INK, bold=True, font="Segoe UI Black", after=3)
        _say(c, line, 10.5, "3B3520", first=False)


def quiz_sheet(deck: Deck, path: Path, origin: str = "") -> Path:
    from docx.enum.text import WD_BREAK
    from docx.shared import Inches

    d = _Sheet(f"Quiz: {deck.title}")
    n = len(deck.quiz)
    d.band("QUIZ", deck.title, _count(n, "question") + "." + (f" {origin}" if origin else "") + " Fill in one ring for each.")
    d.gap(8)
    t = d.table([3.5, 2.0, 1.5])
    for cell, name in zip(t.rows[0].cells, ("Name", "Date", f"Score        / {n}"), strict=True):
        _edges(cell, bottom=("single", 8, INK))
        _pad(cell, 60, 60, 60)
        _say(cell, name, 10, SOFT)
    d.gap(12)
    for i, q in enumerate(deck.quiz):
        colour = TILES[i % 4]
        two = all(len(c) <= 34 for c in q.choices)
        t = d.table([0.62, 3.19, 3.19])
        num, ask = t.cell(0, 0), t.cell(0, 1).merge(t.cell(0, 2))
        _say(num, str(i + 1), 18, "FFFFFF", bold=True, font="Segoe UI Black", align=1)
        _say(ask, q.q, 12.5, INK, bold=True, after=1)
        rows = [q.choices[k : k + 2] for k in range(0, len(q.choices), 2)] if two else [[c] for c in q.choices]
        at = 0
        cells = [(num, ask)]
        for row in rows:
            r = t.add_row()
            left = r.cells[0]
            spots = [r.cells[1], r.cells[2]] if two else [r.cells[1].merge(r.cells[2])]
            for spot, words in zip(spots, row, strict=False):
                p = _say(spot, "\u25ef", 13, colour, bold=True, font="Segoe UI Symbol")
                _say(p, f"  {LETTERS[at]}", 10.5, colour, bold=True)
                p.add_run("  ")
                _say(p, words, 11)
                p.paragraph_format.left_indent, p.paragraph_format.first_line_indent = Inches(0.52), Inches(-0.52)
                at += 1
            cells.append((left, *spots))
        num.merge(t.rows[-1].cells[0])
        for j, r in enumerate(t.rows):
            d.whole(r)
            top, low = j == 0, j == len(t.rows) - 1
            line = ("single", 12, INK)
            for c in cells[j]:
                first, end = c is cells[j][0], c is cells[j][-1]
                if first and j:
                    continue
                if first:
                    _shade(c, colour)
                _edges(c, **{k: line for k, on in (("top", top), ("bottom", low or first), ("left", first), ("right", end)) if on})
                _pad(c, 110 if top else 35, 40 if first else 150, 110 if low else 35)
                for p in c.paragraphs:
                    p.paragraph_format.keep_with_next = not low
        if (rest := t.rows[-1].cells) and len(t.rows) > 1:
            _edges_of_merge(t, INK, colour)
            del rest
        d.gap(9)
    d.doc.paragraphs[-1].add_run().add_break(WD_BREAK.PAGE)
    d.band("ANSWERS", deck.title, "Fold this page away until you have finished.")
    d.gap(12)
    t = d.table([0.62, 0.62, 5.76])
    for i, q in enumerate(deck.quiz):
        r = t.rows[0] if i == 0 else t.add_row()
        d.whole(r)
        a, b, c = r.cells
        _say(a, str(i + 1), 12, SOFT, bold=True, align=1)
        _shade(b, TILES[i % 4])
        _say(b, LETTERS[q.answer], 14, "FFFFFF", bold=True, font="Segoe UI Black", align=1)
        _say(c, q.choices[q.answer], 11.5, INK, bold=True)
        if q.why:
            _say(c, q.why, 10, SOFT, first=False)
        for cell in (a, b, c):
            _edges(cell, bottom=("single", 6, "DDD4BF" if cell is not b else "FFFFFF"))
            _pad(cell, 70, 60 if cell is not c else 170, 70)
    d.doc.save(str(path))
    return path


def _edges_of_merge(t: Any, ink: str, colour: str) -> None:
    """The number's cell runs down the whole card: each of its pieces carries the same fill and
    edge, because Word draws a merged cell from all of them."""
    from docx.oxml.ns import qn
    from docx.table import _Cell

    rows = t._tbl.tr_lst
    for j, tr in enumerate(rows[1:], 1):
        tc = tr.tc_lst[0]
        pr = tc.get_or_add_tcPr()
        for old in (pr.find(qn("w:shd")), pr.find(qn("w:tcBorders"))):
            if old is not None:
                pr.remove(old)
        cell = _Cell(tc, t)
        _shade(cell, colour)
        line = ("single", 12, ink)
        _edges(cell, left=line, **({"bottom": line} if j == len(rows) - 1 else {}))


def card_sheet(deck: Deck, path: Path, origin: str = "") -> Path:
    from docx.enum.table import WD_ALIGN_VERTICAL, WD_ROW_HEIGHT_RULE
    from docx.shared import Inches

    d = _Sheet(f"Flashcards: {deck.title}")
    d.band("FLASHCARDS", deck.title, _count(len(deck.cards), "card") + "." + (f" {origin}" if origin else "") + " Cut along the dashes, fold down the middle.")
    d.gap(12)
    t = d.table([3.5, 3.5])
    cut = ("dashed", 8, "9A927F")
    for i, c in enumerate(deck.cards):
        r = t.rows[0] if i == 0 else t.add_row()
        d.whole(r)
        r.height, r.height_rule = Inches(1.55), WD_ROW_HEIGHT_RULE.AT_LEAST
        q, a = r.cells
        colour = TILES[i % 4]
        _shade(q, colour)
        _say(q, str(i + 1), 9, design_mix(colour, share=0.75), bold=True, align=1, after=3)
        _say(q, c.q, 13 if len(c.q) < 90 else 11, "FFFFFF", bold=True, first=False, align=1)
        _say(a, c.a, 12.5 if len(c.a) < 110 else 10.5, INK, align=1, after=3)
        if c.where:
            _say(a, c.where, 9, SOFT, first=False, align=1)
        _edges(q, top=cut, left=cut, bottom=cut, right=("dotted", 4, "DDD4BF"))
        _edges(a, top=cut, right=cut, bottom=cut, left=("dotted", 4, "DDD4BF"))
        for cell in (q, a):
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            _pad(cell, 120, 200, 120)
    d.doc.save(str(path))
    return path
