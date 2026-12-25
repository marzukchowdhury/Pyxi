"""A Word document that looks designed: its title on a band of colour, a lead line, headings,
tables and notes in colours that suit the subject, and its name and page at the foot.

The look is in the document's own styles (Title, Heading 1, List Bullet...), so changing a style
in Word changes it everywhere, and a Google Doc made from the file keeps it. A letter stays a
letter: no band, no colour, only good type. An essay with its sources isn't written here at all
(draft_copy._paper): schools ask for one plain look and take marks off for another."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from pyxi.agents.palettes import Palette, suits

HEAD, BODY = "Georgia", "Calibri"
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_BULLET = re.compile(r"^(\s*)[-*+•]\s+(.*)$")
_NUMBERED = re.compile(r"^\s*(\d+)[.)]\s+(.*)$")
_CHECK = re.compile(r"^\[([ xX])\]\s+(.*)$")
_TABLE_ROW = re.compile(r"^\s*\|.+\|\s*$")
_TABLE_RULE = re.compile(r"^\s*\|(?:\s*:?-{2,}:?\s*\|)+\s*$")
_NOTE = re.compile(r"(?i)^\**(note|tip|important|warning|remember|key (?:point|takeaway|idea)|takeaway|in short|bottom line)\**\s*:\s*\**\s*(.*)$")
_LETTER = re.compile(r"(?im)^\**\s*(?:dear\b|to whom it may concern|hi\b|hello\b)[^\n]{0,60}[,:]?\s*\**$")
# (A line to sign on, "Name: ______", is not bold.)
_INLINE = re.compile(r"\*\*(.+?)\*\*|__(?![_\s])(.+?)(?<![_\s])__(?!_)|(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])|`([^`]+)`|\[([^\]]+)\]\(([^)\s]+)\)")


# "$390.00", "12%", "6 h", "$65.00/hour".
_FIGURE = re.compile(r"[\s$€£+\-\d.,%]*\d[\s\d.,%]*(?:[A-Za-z°]{1,3}|/ ?[A-Za-z]{1,6})?")
# "Client: ______  Date: ____": somewhere to sign.
_SIGN = re.compile(r"^\W{0,2}([^_|]{2,40}?):?\W*_{3,}(?:\s*([^_|]{2,20}?):?\W*_{3,})?\W*$")


def is_letter(md: str) -> bool:
    """A letter, an email or a note to someone: a greeting near its top and no parts of its own."""
    return bool(_LETTER.search("\n".join(md.strip().splitlines()[:14]))) and len(re.findall(r"(?m)^#{1,6}\s", md)) <= 1


def can_dress(md: str) -> bool:
    """A draft of Pyxi's kind, a line to a paragraph. Not a file with code, pictures or HTML in
    it, nor one with its lines cut at a width: those are laid out as Markdown."""
    if "```" in md or "![" in md or re.search(r"(?m)^\s*<\w+", md):
        return False
    said = [ln.strip() for ln in md.splitlines()]
    prose = [len(ln) > 55 and not re.match(r"[#>|\-*+\d]", ln) for ln in said]
    return not any(a and said[i + 1] and not re.match(r"[#>|\-*+\d]", said[i + 1]) for i, a in enumerate(prose[:-1]))


def _shade(cell: Any, colour: str) -> None:
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    cell._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{colour}"/>'))


def _edges(cell: Any, **sides: tuple[int, str] | None) -> None:
    """The cell's own borders: top=(eighths of a point, colour), or None for none."""
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    inner = "".join(
        f'<w:{side} w:val="single" w:sz="{line[0]}" w:space="0" w:color="{line[1]}"/>' if line else f'<w:{side} w:val="nil"/>'
        for side in ("top", "left", "bottom", "right") if side in sides for line in (sides[side],)
    )  # fmt: skip
    later = ("w:shd", "w:noWrap", "w:tcMar", "w:textDirection", "w:tcFitText", "w:vAlign", "w:hideMark")  # Word wants them in this order
    cell._tc.get_or_add_tcPr().insert_element_before(parse_xml(f'<w:tcBorders {nsdecls("w")}>{inner}</w:tcBorders>'), *later)


def _padding(table: Any, top: int, side: int) -> None:
    """Room inside every cell, in twentieths of a point."""
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    inner = "".join(f'<w:{k} w:w="{v}" w:type="dxa"/>' for k, v in (("top", top), ("left", side), ("bottom", top), ("right", side)))
    table._tbl.tblPr.insert_element_before(parse_xml(f'<w:tblCellMar {nsdecls("w")}>{inner}</w:tblCellMar>'), "w:tblLook", "w:tblCaption", "w:tblDescription")


_AFTER_BORDER = ("shd", "tabs", "suppressAutoHyphens", "spacing", "ind", "contextualSpacing", "jc", "textAlignment", "outlineLvl", "rPr")


def _border(style_or_par: Any, fill: str = "", **sides: tuple[int, str, int]) -> None:
    """Lines round a paragraph, side=(eighths of a point, colour, points of room), and a colour
    behind it: how a band or a panel is made of ordinary words, that stay ordinary words to a
    screen reader, to Word's outline and to a program that reads the file."""
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls, qn

    pPr = style_or_par._element.get_or_add_pPr()
    for tag in ("w:pBdr", "w:shd"):
        for old in pPr.findall(qn(tag)):
            pPr.remove(old)
    inner = "".join(f'<w:{k} w:val="single" w:sz="{sides[k][0]}" w:space="{sides[k][2]}" w:color="{sides[k][1]}"/>' for k in ("top", "left", "bottom", "right") if k in sides)
    new = [parse_xml(f'<w:pBdr {nsdecls("w")}>{inner}</w:pBdr>')]
    if fill:
        new.append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{fill}"/>'))
    spot = next((el for el in pPr if el.tag in {qn(f"w:{k}") for k in _AFTER_BORDER}), None)
    for el in new:
        if spot is None:
            pPr.append(el)
        else:
            spot.addprevious(el)


class Doc:
    def __init__(self, look: Palette, *, letter: bool = False, doc: Any = None, tight: int = 0) -> None:
        """``doc``: a document someone already has, that gets the look (file_looks.py).
        ``tight``: 0 as it should look, up to 3 to get it on one page (write)."""
        from docx import Document
        from docx.shared import Inches

        self.look, self.letter, self.tight = look, letter, tight
        self.count = 0  # the numbered list now running
        self.panels: dict[str, tuple[str, dict[str, tuple[int, str, int]]]] = {}
        self.theirs = doc is not None
        self.doc = doc if self.theirs else Document()
        for s in self.doc.sections:
            s.left_margin = s.right_margin = Inches(1.05 if letter else 1.0)
            s.top_margin, s.bottom_margin = Inches((1.0 if letter else 0.75) - 0.1 * tight), Inches(0.9 - 0.1 * tight)
        self.wide = self.doc.sections[0].page_width - self.doc.sections[0].left_margin - self.doc.sections[0].right_margin
        self._styles()

    def _styles(self) -> None:
        from docx.oxml.ns import qn
        from docx.shared import Pt, RGBColor

        look = self.look
        hand = [
            ("Normal", BODY, 11.5, None if self.letter else "2B2F38", False, 0, 8, 1.2),
            ("Title", HEAD, 28, "FFFFFF" if not self.letter else "111111", True, 0, 0, 1.05),
            ("Subtitle", BODY, 13, look.muted, False, 2, 12, 1.25),
            ("Heading 1", HEAD, 17, look.accent, True, 20, 7, 1.1),
            ("Heading 2", HEAD, 13.5, look.ink, True, 14, 4, 1.1),
            ("Heading 3", BODY, 12, look.accent, True, 10, 3, 1.1),
            ("List Bullet", BODY, 11.5, None, False, 0, 5, 1.2),
            ("List Bullet 2", BODY, 11, None, False, 0, 4, 1.15),
            ("List Number", BODY, 11.5, None, False, 0, 5, 1.2),
        ]
        if self.theirs:
            hand += [("List Paragraph", BODY, 11.5, None, False, 0, 5, 1.2), ("Caption", BODY, 10, look.muted, False, 2, 12, 1.15)]
        less, near = 1 - 0.065 * self.tight, 1 - 0.18 * self.tight
        for name, font, size, colour, bold, before, after, spacing in hand:
            if self.tight:
                size, before, after, spacing = round(size * less * 2) / 2, before * near, after * near, max(1.0, spacing - 0.05 * self.tight)
            st = self._named(name)
            st.font.name, st.font.size, st.font.bold, st.font.italic = font, Pt(size), bold, False
            if colour:
                st.font.color.rgb = RGBColor.from_string(colour)
            fonts = st.element.get_or_add_rPr().get_or_add_rFonts()
            for key in list(fonts.attrib):  # the template's theme fonts win over a name otherwise
                if "Theme" in key:
                    del fonts.attrib[key]
            for key in ("ascii", "hAnsi", "cs", "eastAsia"):
                fonts.set(qn(f"w:{key}"), font)
            f = st.paragraph_format
            f.space_before, f.space_after, f.line_spacing = Pt(before), Pt(after), spacing
            for tag in ("w:spacing", "w:kern"):  # the template spaces a title's letters out
                for old in st.element.rPr.findall(qn(tag)):
                    st.element.rPr.remove(old)
            if name.startswith("Heading"):
                f.keep_with_next = True
        _border(self.doc.styles["Title"])  # the template rules a line under it
        if self.letter:
            return
        _border(self.doc.styles["Heading 1"], bottom=(8, look.rule, 4))
        self._marks()
        band = {"top": (8, look.ink, 24), "left": (8, look.ink, 24), "right": (8, look.ink, 24), "bottom": (48, look.accent, 22)}
        under = self._style("Title Line", BODY, 13, look.soft)
        for st in (self.doc.styles["Title"], under):  # the same lines round both: one band
            self._panel(st.name, look.ink, **band)
            st.paragraph_format.left_indent = st.paragraph_format.right_indent = Pt(25)
            st.paragraph_format.keep_with_next = True
        under.paragraph_format.line_spacing = 1.35  # no space before it: some programs leave that white
        note = self._style("Note", BODY, round(11.5 * less * 2) / 2, look.ink)
        self._panel("Note", look.soft, top=(4, look.soft, 9), bottom=(4, look.soft, 9), right=(4, look.soft, 10), left=(36, look.accent, 12))
        f = note.paragraph_format
        f.left_indent, f.right_indent, f.space_before, f.space_after, f.line_spacing = Pt(15), Pt(11), Pt(14 * near), Pt(18 * near), 1.2 - 0.05 * self.tight

    def _named(self, name: str) -> Any:
        """A style by its name; a document of someone's own may not have it yet."""
        from docx.enum.style import WD_STYLE_TYPE

        try:
            return self.doc.styles[name]
        except KeyError:
            return self.doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH, builtin=True)

    def panel(self, par: Any, style: str) -> Any:
        """A paragraph already there, in a style that has a panel."""
        par.style = self.doc.styles[style]
        fill, sides = self.panels[style]
        _border(par, fill, **sides)
        return par

    def _panel(self, style: str, fill: str, **sides: tuple[int, str, int]) -> None:
        _border(self.doc.styles[style], fill, **sides)
        self.panels[style] = (fill, sides)

    def _on_panel(self, style: str) -> Any:
        """A paragraph in a style that has a panel. The panel is said on the paragraph too:
        GenOffice draws one that is only in the style without its room at the sides."""
        par = self.doc.add_paragraph(style=style)
        if style in self.panels:
            fill, sides = self.panels[style]
            _border(par, fill, **sides)
        return par

    def _style(self, name: str, font: str, size: float, colour: str) -> Any:
        from docx.enum.style import WD_STYLE_TYPE
        from docx.shared import Pt, RGBColor

        try:
            st = self.doc.styles[name]
        except KeyError:
            st = self.doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        st.base_style = self.doc.styles["Normal"]
        st.font.name, st.font.size, st.font.color.rgb = font, Pt(size), RGBColor.from_string(colour)
        st.paragraph_format.space_after = Pt(0)
        return st

    def _marks(self) -> None:
        """The bullets and the numbers of the lists in the document's colour."""
        from docx.oxml import parse_xml
        from docx.oxml.ns import nsdecls, qn

        try:
            numbering = self.doc.part.numbering_part.element
        except (KeyError, NotImplementedError):  # a document with no lists in it
            return
        for level in numbering.iter(qn("w:lvl")):
            rPr = level.find(qn("w:rPr"))
            if rPr is None:
                rPr = parse_xml(f"<w:rPr {nsdecls('w')}/>")
                level.append(rPr)
            for old in rPr.findall(qn("w:color")):
                rPr.remove(old)
            rPr.append(parse_xml(f'<w:color {nsdecls("w")} w:val="{self.look.accent}"/>'))

    # -------------------------------------------------------------------- words
    def runs(self, par: Any, text: str, *, colour: str = "", bold: bool | None = None) -> None:
        """The words with their bold, italics and links as Word has them."""
        from docx.shared import RGBColor

        def put(words: str, **how: Any) -> None:
            if not words:
                return
            run = par.add_run(words)
            run.bold = how.get("bold", bold)
            run.italic = how.get("italic")
            if colour:
                run.font.color.rgb = RGBColor.from_string(colour)

        at = 0
        for m in _INLINE.finditer(text):
            put(text[at : m.start()])
            strong, under, slant, code, words, address = m.groups()
            if strong or under:
                put(strong or under, bold=True)
            elif slant or code:
                put(slant or code, italic=bool(slant) or None)
            else:
                self._link(par, words, address)
            at = m.end()
        put(text[at:])

    def _link(self, par: Any, words: str, address: str) -> None:
        from docx.opc.constants import RELATIONSHIP_TYPE
        from docx.oxml import parse_xml
        from docx.oxml.ns import nsdecls
        from docx.text.run import Run

        if not re.match(r"(?i)(?:https?://|mailto:)", address):
            par.add_run(f"{words} ({address})")
            return
        rid = par.part.relate_to(address, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
        link = parse_xml(
            f'<w:hyperlink {nsdecls("w", "r")} r:id="{rid}"><w:r><w:rPr><w:color w:val="{self.look.accent}"/><w:u w:val="single"/></w:rPr></w:r></w:hyperlink>'
        )
        par._p.append(link)
        Run(link[0], par).text = words

    # -------------------------------------------------------------------- parts
    def title(self, text: str, line: str = "") -> None:
        """The title in white on the subject's darkest colour, a stripe of its accent under it."""
        from docx.shared import Pt

        last = self._on_panel("Title")
        self.runs(last, text)
        if self.letter:
            return
        if line:
            last = self._on_panel("Title Line")
            self.runs(last, line)
        last.paragraph_format.space_after = Pt(22 - 3 * self.tight)

    def lead(self, text: str) -> None:
        self.runs(self.doc.add_paragraph(style="Subtitle"), text)

    def note(self, label: str, text: str) -> None:
        """A tip, a warning or a quote: on a soft panel with the accent down its side."""
        par = self._on_panel("Note")
        if label:
            self.runs(par, f"{label}  ", colour=self.look.accent, bold=True)
        self.runs(par, text)

    def numbered(self, text: str, first: bool) -> None:
        """A line of a numbered list; ``first`` starts the count at 1 again, which Word would
        otherwise carry on from the list before."""
        from docx.oxml import parse_xml
        from docx.oxml.ns import nsdecls, qn

        par = self.doc.add_paragraph(style="List Number")
        if first:
            numbering = self.doc.part.numbering_part.element
            style = self.doc.styles["List Number"].element.pPr.numPr.numId.val
            kind = next(n for n in numbering.findall(qn("w:num")) if n.get(qn("w:numId")) == str(style)).find(qn("w:abstractNumId")).get(qn("w:val"))
            self.count = 1 + max(int(n.get(qn("w:numId"))) for n in numbering.findall(qn("w:num")))
            numbering.append(parse_xml(f'<w:num {nsdecls("w")} w:numId="{self.count}"><w:abstractNumId w:val="{kind}"/><w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride></w:num>'))
        numPr = par._p.get_or_add_pPr().get_or_add_numPr()
        numPr.get_or_add_ilvl().val = 0
        numPr.get_or_add_numId().val = self.count
        self.runs(par, text)

    def sign(self, who: str, when: str) -> None:
        """A line to sign on, and one for the date beside it, each as long as the next one's."""
        from docx.enum.text import WD_TAB_ALIGNMENT, WD_TAB_LEADER
        from docx.shared import Pt

        par = self.doc.add_paragraph()
        par.paragraph_format.space_before = Pt(14 - 3 * self.tight)
        stops = par.paragraph_format.tab_stops
        stops.add_tab_stop(int(self.wide * 0.62), WD_TAB_ALIGNMENT.LEFT, WD_TAB_LEADER.LINES)
        if who:
            self.runs(par, who.strip() + ":  ")
        par.add_run("\t")
        if when:
            stops.add_tab_stop(self.wide, WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.LINES)
            self.runs(par, "   " + when.strip() + ":  ")
            par.add_run("\t")

    def _breath(self) -> None:
        from docx.shared import Pt

        gap = self.doc.add_paragraph()
        gap.paragraph_format.space_after = Pt(0)
        gap.paragraph_format.line_spacing = Pt(10 - 2 * self.tight)

    def table(self, rows: list[list[str]]) -> None:
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.oxml import parse_xml
        from docx.oxml.ns import nsdecls, qn
        from docx.shared import Emu, Pt

        above = self.doc.paragraphs[-1] if self.doc.paragraphs else None
        if above is not None and above._p.getnext() is not None and above._p.getnext().tag == qn("w:sectPr") and above.style.name in ("Normal", "List Bullet", "List Bullet 2", "List Number"):
            above.paragraph_format.space_after = Pt(11)
        wide = max(map(len, rows))
        rows = [[*row, *[""] * (wide - len(row))] for row in rows]
        table = self.doc.add_table(rows=0, cols=wide)
        table.autofit = False
        _padding(table, 90 - 22 * self.tight, 130)
        # Its edge on the margin, where Word would put the words of its first column.
        for old in table._tbl.tblPr.findall(qn("w:tblInd")):
            table._tbl.tblPr.remove(old)
        table._tbl.tblPr.find(qn("w:tblCellMar")).addprevious(parse_xml(f'<w:tblInd {nsdecls("w")} w:w="130" w:type="dxa"/>'))
        # A column gets room for what is in it, a short one never less than its longest word.
        need = [min(46, max(7, max(len(re.sub(r"[*_`]", "", r[c])) for r in rows))) ** 0.8 for c in range(wide)]
        widths = [Emu(int(self.wide * n / sum(need))) for n in need]
        for column, w in zip(table.columns, widths, strict=True):
            column.width = w
        # As read, without the marks round a total ("**$600.00**"). A first column of figures
        # ("Week 1, 2, 3") names the rows: it stays on the left.
        read = [[re.sub(r"[*_`]", "", c).strip() for c in r] for r in rows[1:]]
        numbers = [c > 0 and any(r[c] for r in read) and all(_FIGURE.fullmatch(r[c]) or not r[c] for r in read) for c in range(wide)]
        for i, row in enumerate(rows):
            line = table.add_row()
            line._tr.get_or_add_trPr().append(parse_xml(f'<w:cantSplit {nsdecls("w")}/>'))
            if i == 0:
                line._tr.trPr.append(parse_xml(f'<w:tblHeader {nsdecls("w")}/>'))
            total = i == len(rows) - 1 and i > 1 and re.match(r"(?i)\W*(?:grand )?totals?\b", row[0] or "")
            for c, text in enumerate(row):
                cell = line.cells[c]
                cell.width = widths[c]
                par = cell.paragraphs[0]
                par.paragraph_format.space_after, par.paragraph_format.line_spacing = Pt(0), 1.1
                if numbers[c]:
                    par.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                if i == 0:
                    _shade(cell, self.look.ink)
                    self.runs(par, text, colour="FFFFFF", bold=True)
                else:
                    if i % 2 == 0 and not total:
                        _shade(cell, self.look.soft)
                    _edges(cell, **({"top": (12, self.look.ink)} if total else {}), bottom=(4, self.look.rule))
                    self.runs(par, text, bold=True if total or (c == 0 and wide > 2) else None, colour=self.look.ink if total or c == 0 else "")
        self._breath()

    def dress_table(self, table: Any) -> bool:
        """A table already there in the look of a new one: its cells, merged ones too, stay as
        they are. A box drawn with a table is left alone."""
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.oxml import parse_xml
        from docx.oxml.ns import nsdecls, qn
        from docx.shared import Pt, RGBColor
        from docx.text.paragraph import Paragraph

        from pyxi.agents.papers import _bare, _drop, _text

        rows = [[tc for tc in tr.findall(qn("w:tc"))] for tr in table._tbl.findall(qn("w:tr"))]
        if len(rows) < 2 or max(map(len, rows)) < 2:
            return False
        words = [[" ".join(_text(p) for p in tc.iter(qn("w:p"))).strip() for tc in row] for row in rows]
        fills = {s.get(qn("w:fill")) for row in rows[1:] for tc in row for s in tc.iter(qn("w:shd"))} - {None, "auto", "FFFFFF"}
        meant = len(fills) > 2  # colours that say something: kept
        pr = table._tbl.tblPr
        _drop(pr, "w:tblStyle", "w:tblBorders", "w:shd", "w:tblCellMar", "w:tblInd", "w:tblCellSpacing")
        look = pr.find(qn("w:tblLook"))
        for xml in (
            f'<w:tblInd {nsdecls("w")} w:w="130" w:type="dxa"/>',
            f'<w:tblCellMar {nsdecls("w")}>' + "".join(f'<w:{k} w:w="{v}" w:type="dxa"/>' for k, v in (("top", 90), ("left", 130), ("bottom", 90), ("right", 130))) + "</w:tblCellMar>",
        ):
            el = parse_xml(xml)
            if look is not None:
                look.addprevious(el)
            else:
                pr.append(el)
        # Nearly as wide as the page is as wide as the page: its edge under the headings' lines.
        grid = [g for g in table._tbl.tblGrid.findall(qn("w:gridCol")) if (g.get(qn("w:w")) or "").isdigit()]
        now, room = sum(int(g.get(qn("w:w"))) for g in grid), int(self.wide / 635)
        if grid and 0.72 * room < now != room:
            for g in grid:
                g.set(qn("w:w"), str(round(int(g.get(qn("w:w"))) * room / now)))
            for tcW in table._tbl.iter(qn("w:tcW")):
                if tcW.get(qn("w:type")) == "dxa" and (tcW.get(qn("w:w")) or "").isdigit():
                    tcW.set(qn("w:w"), str(round(int(tcW.get(qn("w:w"))) * room / now)))
            if (tblW := pr.find(qn("w:tblW"))) is not None and tblW.get(qn("w:type")) == "dxa":
                tblW.set(qn("w:w"), str(room))
        even = all(len(r) == len(rows[0]) for r in rows)
        numbers = [
            even and c > 0 and all(_FIGURE.fullmatch(r[c]) or not r[c] for r in words[1:]) and any(r[c] for r in words[1:])
            for c in range(len(rows[0]))
        ]
        top = rows[0][0].getparent()
        if not top.findall(qn("w:trPr") + "/" + qn("w:tblHeader")):
            top.get_or_add_trPr().append(parse_xml(f'<w:tblHeader {nsdecls("w")}/>'))
        for i, row in enumerate(rows):
            total = i == len(rows) - 1 and i > 1 and re.match(r"(?i)\W*(?:grand )?totals?\b", words[i][0])
            for c, tc in enumerate(row):
                tcPr = tc.get_or_add_tcPr()
                _drop(tcPr, "w:tcBorders", "w:tcMar", *([] if meant and i else ["w:shd"]))
                fill = self.look.ink if i == 0 else self.look.soft if i % 2 == 0 and not total and not meant else ""
                lines = "" if i == 0 else (
                    (f'<w:top w:val="single" w:sz="12" w:space="0" w:color="{self.look.ink}"/>' if total else "")
                    + f'<w:bottom w:val="single" w:sz="4" w:space="0" w:color="{self.look.rule}"/>'
                )  # fmt: skip
                later = tuple(f"w:{k}" for k in ("noWrap", "tcMar", "textDirection", "tcFitText", "vAlign", "hideMark"))
                if lines:
                    tcPr.insert_element_before(parse_xml(f'<w:tcBorders {nsdecls("w")}>{lines}</w:tcBorders>'), "w:shd", *later)
                if fill:
                    tcPr.insert_element_before(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{fill}"/>'), *later)
                for p in tc.findall(qn("w:p")):
                    par = Paragraph(p, table)
                    side, listed = par.alignment, p.find(qn("w:pPr") + "/" + qn("w:numPr")) is not None
                    _bare(p)
                    if not listed:
                        par.style = self.doc.styles["Normal"]
                    par.paragraph_format.space_after, par.paragraph_format.line_spacing = Pt(0), 1.1
                    par.alignment = WD_ALIGN_PARAGRAPH.RIGHT if c < len(numbers) and numbers[c] else (side if i else None)
                    for run in par.runs:
                        if i == 0 or total or (c == 0 and len(row) > 2):
                            run.bold = True
                        if i == 0:
                            run.font.color.rgb = RGBColor(255, 255, 255)
                        elif total or c == 0:
                            run.font.color.rgb = RGBColor.from_string(self.look.ink)
        above = table._tbl.getprevious()
        if above is not None and above.tag == qn("w:p") and _text(above).strip():
            par = Paragraph(above, table._parent)
            if not (par.style is not None and par.style.name.startswith(("Heading", "Caption"))):
                par.paragraph_format.space_after = Pt(11)
        # What comes after it isn't pressed against its last line.
        after = table._tbl.getnext()
        if after is not None and after.tag == qn("w:p") and _text(after).strip():
            par = Paragraph(after, table._parent)
            if not (par.style is not None and par.style.name.startswith("Heading")) and par.paragraph_format.space_before is None:
                par.paragraph_format.space_before = Pt(14)
        return True

    def foot(self, title: str) -> None:
        """The document's name on the left and "page 2 of 5" on the right, small."""
        from docx.enum.text import WD_TAB_ALIGNMENT
        from docx.oxml import parse_xml
        from docx.oxml.ns import nsdecls
        from docx.shared import Pt, RGBColor

        par = self.doc.sections[0].footer.paragraphs[0]
        for stop in list(par.style.paragraph_format.tab_stops):
            par.paragraph_format.tab_stops.add_tab_stop(stop.position, WD_TAB_ALIGNMENT.CLEAR)
        par.paragraph_format.tab_stops.add_tab_stop(self.wide, WD_TAB_ALIGNMENT.RIGHT)
        _border(par, top=(6, self.look.rule, 8))

        def small(run: Any) -> None:
            run.font.size, run.font.color.rgb = Pt(9), RGBColor.from_string(self.look.muted)

        small(par.add_run(f"{title[:80]}\tPage "))
        for n, field in enumerate(("PAGE", "NUMPAGES")):
            if n:
                small(par.add_run(" of "))
            for part in ('<w:fldChar {} w:fldCharType="begin"/>', '<w:instrText {} xml:space="preserve"> ' + field + " </w:instrText>", '<w:fldChar {} w:fldCharType="separate"/>', "<w:t {}>1</w:t>", '<w:fldChar {} w:fldCharType="end"/>'):
                run = par.add_run()
                small(run)
                run._r.append(parse_xml(part.format(nsdecls("w"))))


ONE_PAGE = re.compile(r"(?i)\b(?:one|1|single)[- ]page(?:r|d)?\b|\b(?:on|to|onto|within|under|than) (?:one|1|a single|a) page\b")


def write(md: str, path: Path, *, one_page: bool = False) -> None:
    """The draft as a designed Word document. ``one_page``: they asked for one page, so it is
    set closer until it is one. Live, 24 December: a "one page proposal" came as two."""
    _write(md, path)
    if not one_page:
        return
    import tempfile

    from pyxi.agents.pixel_render import to_pdf

    with tempfile.TemporaryDirectory() as folder:
        for tight in (1, 2, 3):
            try:
                if to_pdf(path, Path(folder) / f"{tight}.pdf") <= 1:
                    return
            except Exception:  # pages that can't be counted: left as it should look
                return
            _write(md, path, tight)


def _write(md: str, path: Path, tight: int = 0) -> None:
    letter = is_letter(md)
    lines = md.splitlines()
    first = next((ln.strip() for ln in lines if ln.strip()), "")
    head = _HEADING.match(first)
    bare = re.sub(r"[*_`]", "", head.group(2) if head else first).strip()
    d = Doc(suits(bare, md), letter=letter, tight=tight)
    d.doc.core_properties.title, d.doc.core_properties.author = bare[:200] if head else "", ""

    rows: list[list[str]] = []
    titled, opening = False, True  # a title at the top; nothing said under it yet

    def finish() -> None:
        if rows:
            d.table(rows)
            rows.clear()

    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if _TABLE_ROW.match(line):
            if not _TABLE_RULE.match(line):
                rows.append([c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))])
            continue
        finish()
        text = line.strip()
        if re.fullmatch(r"_{12,}", text):  # a line to sign on, the name under it
            d.sign("", "")
            continue
        if not text or re.fullmatch(r"([-*_])\1{2,}", text):
            continue
        if h := _HEADING.match(text):
            level, words = len(h.group(1)), h.group(2).strip().rstrip("#").strip()
            if level == 1 and not titled:
                titled = True
                # A short line in italics or on its own under the title is its subtitle.
                nxt = next((k for k in range(i, len(lines)) if lines[k].strip()), None)
                under = lines[nxt].strip() if nxt is not None else ""
                small = re.fullmatch(r"[*_](?![*_])(.{3,140}?)[*_]", under)
                if small and not letter:
                    i = nxt + 1
                d.title(words, small.group(1) if small and not letter else "")
            else:
                d.runs(d.doc.add_paragraph(style=f"Heading {min(3, max(1, level - 1))}"), re.sub(r"\*\*", "", words))
                opening = False
            continue
        if quote := re.match(r"^>\s?(.*)$", text):
            said = [quote.group(1).strip()]
            while i < len(lines) and (more := re.match(r"^\s*>\s?(.*)$", lines[i])):
                said.append(more.group(1).strip())
                i += 1
            whole = " ".join(s for s in said if s)
            kind = _NOTE.match(whole)
            d.note(kind.group(1).capitalize() if kind else "", kind.group(2) if kind else whole)
        elif (n := _NOTE.match(text)) and not letter and n.group(2):
            d.note(n.group(1).capitalize(), n.group(2))
        elif s := _SIGN.match(text):
            d.sign(re.sub(r"[*`]", "", s.group(1)), re.sub(r"[*`]", "", s.group(2) or ""))
        elif b := _BULLET.match(line):
            words = b.group(2)
            if check := _CHECK.match(words):
                from docx.shared import Pt

                par = d.doc.add_paragraph()
                par.paragraph_format.left_indent, par.paragraph_format.first_line_indent = Pt(22), Pt(-22)
                par.paragraph_format.space_after = Pt(5)
                par.paragraph_format.tab_stops.add_tab_stop(Pt(22))
                d.runs(par, ("☑" if check.group(1).strip() else "☐") + "\t", colour=d.look.accent)
                d.runs(par, check.group(2))
            else:
                d.runs(d.doc.add_paragraph(style="List Bullet 2" if len(b.group(1)) >= 2 else "List Bullet"), words)
        elif n := _NUMBERED.match(line):
            d.numbered(n.group(2), int(n.group(1)) == 1 or not d.count)
        elif titled and not letter and opening and len(text) <= 420:
            d.lead(text)
        else:
            d.runs(d.doc.add_paragraph(), text)
        opening = False
    finish()
    if titled and not letter:
        d.foot(bare)
    d.doc.save(str(path))

