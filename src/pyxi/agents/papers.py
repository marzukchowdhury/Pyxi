"""How a student's paper should look: APA 7, MLA 9, Chicago, or a clean handout of its own.

``lay_out`` works on a copy and moves nothing but the looks: every word, picture, table, link,
equation and bit of italics stays (counted before it is saved). A model reads the paper once and
says what each paragraph is (the title, a name line, a heading, a question, a source), because a
messy assignment is messy exactly there: headings typed in bold, spaces used as indents, the
name in three places. When it can't be asked, the paper's own looks decide.

What the style needs and nobody has said (an instructor, a due date) is left as a marked
[Instructor], never made up.
"""

from __future__ import annotations

import copy
import itertools
import json
import logging
import re
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from docx.text.paragraph import Paragraph

log = logging.getLogger(__name__)

STYLES = {"apa": "APA 7", "mla": "MLA 9", "chicago": "Chicago", "clean": "a clean handout"}
LABEL = {"apa": "APA style", "mla": "MLA style", "chicago": "Chicago style", "clean": "tidied by Pyxi"}
ROLES = frozenset(
    ("title", "detail", "h1", "h2", "h3", "body", "quote", "list", "question", "caption", "sources", "source", "code")
)
DETAILS = ("student", "school", "course", "instructor", "due")
SOURCES_HEAD = {"apa": "References", "mla": "Works Cited", "chicago": "Bibliography"}

INK, ACCENT, SOFT, WASH = "1B1F24", "1F4E79", "667085", "EEF3F8"

_SOURCES = re.compile(r"(?i)^\W*(references?|reference list|works cited|bibliography|sources)\W*$")
_BULLET = re.compile(r"^\s*[•●▪◦‣\-–*]\s+")
_NUMBER = re.compile(r"^\s*(?:\(?\d{1,3}[.)]|\(?[a-zA-Z][.)])\s+")
_LABELS = frozenset(
    ["name", "student", "by", "date", "due", "submitted", "submission", "to", "for", "class", "course", "module", "subject", "professor", "prof", "dr", "mr", "mrs", "ms", "instructor", "teacher", "tutor", "lecturer", "school", "university", "college", "department", "id", "number", "no", "of", "the", "assignment"]
)
_ASKS_ORDER = re.compile(r"(?i)\b(organi[sz]\w*|structur\w*|add (?:the |some )?(?:sections?|headings?)|into sections)\b")


@dataclass
class Plan:
    roles: list[str]
    details: dict[str, str] = field(default_factory=dict)
    headings: list[tuple[int, str]] = field(default_factory=list)  # (before which paragraph, its words)
    capitals: dict[int, str] = field(default_factory=dict)  # a heading's own words, with even capitals
    cost_usd: float = 0.0


@dataclass
class Laid:
    path: Path
    changes: list[str]
    notes: list[str]
    cost_usd: float = 0.0


def style_in(words: str) -> str:
    """The style the words name ("" when they name none)."""
    low = words.lower()
    for key, pattern in (
        ("apa", r"\bapa\b"), ("mla", r"\bmla\b"), ("chicago", r"\b(chicago|turabian)\b"),
    ):
        if re.search(pattern, low):
            return key
    return ""


# ------------------------------------------------------------------------------ reading it
def _text(p: Any) -> str:
    return "".join(t.text or "" for t in p.iter(qn("w:t")))


def _has(p: Any, *tags: str) -> bool:
    return any(next(p.iter(qn(t)), None) is not None for t in tags)


def _pictured(p: Any) -> bool:
    return _has(p, "w:drawing", "w:pict", "w:object")


def _body(doc: Any) -> list[Any]:
    """The paragraphs of the body itself, in order (not those inside a table)."""
    return [el for el in doc.element.body if el.tag == qn("w:p")]


def _words(doc: Any) -> Counter[str]:
    return Counter(re.findall(r"\w+", " ".join(_text(p) for p in doc.element.body.iter(qn("w:p"))).casefold()))


def _look(doc: Any, p: Any) -> str:
    """The looks a paragraph has now, in a few words, for whoever says what it is."""
    par = Paragraph(p, doc)
    out = []
    name = (par.style.name if par.style is not None else "") or ""
    if name and name != "Normal":
        out.append(name)
    runs = [r for r in par.runs if r.text.strip()]
    if runs and all(r.bold for r in runs):
        out.append("bold")
    sizes = [r.font.size.pt for r in runs if r.font.size]
    if sizes and max(sizes) >= 13:
        out.append(f"{max(sizes):g}pt")
    if par.alignment == WD_ALIGN_PARAGRAPH.CENTER:
        out.append("centred")
    if _has(p, "w:numPr"):
        out.append("numbered or bulleted")
    if _pictured(p):
        out.append("picture")
    return ", ".join(out)


def _weight(doc: Any, p: Any) -> int:
    """How much a line near the top looks like the paper's title."""
    text, look = _text(p).strip(), _look(doc, p)
    if len(text) > 160 or text.endswith(".") or _SOURCES.match(text) or "eading" in look:
        return 0
    big = re.search(r"([\d.]+)pt", look)
    return (
        10 * look.startswith("Title") + 2 * ("centred" in look) + ("bold" in look)
        + (int(float(big.group(1))) - 11 if big else 0)
    ) * (len(text.split()) > 1)


def by_looks(doc: Any, paras: list[Any]) -> list[str]:
    """What each paragraph is, from the paper's own looks alone."""
    roles: list[str] = []
    top = [p for p in paras if _text(p).strip()][:10]
    head = max(top, key=lambda p: _weight(doc, p), default=None)
    if head is None or _weight(doc, head) < 2:
        head = None
    above = top.index(head) if head is not None else 0
    in_sources = False
    for p in paras:
        text, look = _text(p).strip(), _look(doc, p)
        short = len(text) < 110 and not re.search(r"[.,;:]$", text)
        role = "body"
        if not text:
            role = "body"
        elif p is head:
            role = "title"
        elif p in top[:above] and len(text) < 90:
            role = "detail"
        elif _SOURCES.match(text):
            role, in_sources = "sources", True
        elif m := re.search(r"[Hh]eading (\d)", look):
            role, in_sources = f"h{min(int(m.group(1)), 3)}", False
        elif in_sources:
            role = "source"
        elif "numbered" in look or _BULLET.match(text):
            role = "list"
        elif "Caption" in look or (re.match(r"(?i)(figure|fig\.|table)\s*\d+\b", text) and len(text) < 200):
            role = "caption"
        elif "Quote" in look:
            role = "quote"
        elif re.match(r"(?i)(q(uestion)?\s*\d+|\d+[.)]).{0,300}\?$", text):
            role = "question"
        elif short and ("bold" in look or "pt" in look or (text.isupper() and len(text) > 3)):
            role = "h1"
        roles.append(role)
    return roles


_ASK = (
    "You prepare a student's paper for formatting. Below is each paragraph with its number and, in {braces}, how it looks "
    "now. Say what each one IS, whatever it looks like. Answer with JSON only:\n"
    '{"roles": {"<number>": "<role>"}, "details": {"student": "", "school": "", "course": "", "instructor": "", "due": ""}'
    ', "headings": [], "capitals": {}}\n'
    "Roles: title (the paper's title, one at most); detail (a line that only gives a name, course, teacher, school or "
    "date, near the top); h1, h2, h3 (a heading: h1 for every main section, h2 only for one that sits inside the section above it; Introduction, the sections after it and Conclusion are all h1); question (a question or task set for the "
    "student); quote (a long quotation standing alone); list (one item of a list); caption (of a figure or table); "
    "sources (the heading over the list of sources); source (one entry of that list); code. Leave out ordinary "
    "paragraphs: a number you don't name is body text.\n"
    "capitals: only for a title or heading typed ALL IN CAPITALS or all in small letters while the others aren't: its "
    "number and the same words, letter for letter, with capitals like the rest (keep DNA, USA).\n"
    "details: only what the paper itself says, copied exactly; \"\" for the rest.\n"
)
_ORDER = (
    'headings: they want it organised into sections. Give {"before": <number>, "text": "<heading, 1 to 6 words>"} for '
    "each main section that has no heading yet, in the paper's own order; none over the first paragraph of an essay's "
    "introduction, and [] when it already has them.\n"
)


async def read(doc: Any, ask: Callable[[str, str], Awaitable[tuple[str, float]]] | None, organise: bool) -> Plan:
    """What each paragraph is, and what the paper says about who wrote it."""
    paras = _body(doc)
    looks = by_looks(doc, paras)
    listing = "\n".join(
        f"[{i}] {{{_look(doc, p)}}} {_text(p).strip()[:260]}" for i, p in enumerate(paras) if _text(p).strip()
    )[:60000]
    if ask is None or not listing:
        return Plan(looks)
    try:
        reply, cost = await ask(_ASK + (_ORDER if organise else "headings: always [].\n"), f"The paper:\n{listing}")
        got = json.loads(reply[reply.index("{") : reply.rindex("}") + 1])
        named = {int(k): str(v) for k, v in (got.get("roles") or {}).items() if str(v) in ROLES}
    except Exception as exc:
        log.info("papers: read by its looks (%s)", type(exc).__name__)
        return Plan(looks)
    roles = [named.get(i, "body") for i in range(len(paras))]
    seen_title = False
    for i, p in enumerate(paras):
        text = _text(p).strip()
        if roles[i] == "title":
            if seen_title or len(text) > 250:
                roles[i] = "h1" if len(text) < 120 else "body"
            seen_title = True
        if roles[i] in ("h1", "h2", "h3") and len(text) > 160:
            roles[i] = "body"
        if roles[i] == "detail" and len(text) > 160:
            roles[i] = "body"
        if _SOURCES.match(text) and roles[i] in ("h1", "h2", "h3", "body"):
            roles[i] = "sources"
    if roles.count("h2") == 1:  # a section with one part inside it is two sections, read wrongly
        roles[roles.index("h2")] = "h1"
    whole = " ".join(_text(p) for p in paras).casefold()
    details = {
        k: v for k in DETAILS
        if (v := " ".join(str((got.get("details") or {}).get(k) or "").split())[:120]) and v.casefold() in " ".join(whole.split())
    }
    heads: list[tuple[int, str]] = []
    if organise:
        for h in got.get("headings") or []:
            try:
                at, words = int(h["before"]), " ".join(str(h["text"]).split())[:80]
            except (KeyError, TypeError, ValueError):
                continue
            if words and 0 <= at < len(paras) and roles[at] in ("body", "list", "quote", "question"):
                heads.append((at, words))
    capitals: dict[int, str] = {}
    for k, v in (got.get("capitals") or {}).items() if isinstance(got.get("capitals"), dict) else ():
        if (
            str(k).isdigit() and int(k) < len(paras) and roles[int(k)] in ("title", "h1", "h2", "h3")
            and str(v).strip().casefold() == _text(paras[int(k)]).strip().casefold()
        ):
            capitals[int(k)] = str(v).strip()
    return Plan(roles, details, heads, capitals, cost)


# ------------------------------------------------------------------------------ the looks
def _drop(parent: Any, *tags: str) -> None:
    if parent is not None:
        for tag in tags:
            for el in parent.findall(qn(tag)):
                parent.remove(el)


def _bare(p: Any, *, plain: bool = False) -> None:
    """Take a paragraph's own looks off it (its style decides from here), but never what carries
    meaning: italics, bold, underlining, raised figures, links, numbering."""
    ppr = p.find(qn("w:pPr"))
    _drop(ppr, "w:spacing", "w:ind", "w:jc", "w:shd", "w:pBdr", "w:rPr", "w:pStyle", "w:tabs", "w:contextualSpacing",
          "w:keepNext", "w:keepLines", "w:pageBreakBefore", "w:widowControl", "w:outlineLvl", "w:textAlignment")
    for r in p.iter(qn("w:r")):
        rpr = r.find(qn("w:rPr"))
        _drop(rpr, "w:rFonts", "w:sz", "w:szCs", "w:color", "w:highlight", "w:shd", "w:spacing", "w:kern", "w:w", "w:position")
        if plain:
            _drop(rpr, "w:b", "w:bCs", "w:i", "w:iCs", "w:u", "w:caps", "w:smallCaps")
    # Spaces and tabs typed to push the first line in: the style does that now.
    for el in list(p.iter(qn("w:t"), qn("w:tab"), qn("w:br"))):
        if el.tag == qn("w:tab"):
            if el.getparent().tag == qn("w:r"):
                el.getparent().remove(el)
            continue
        if el.tag == qn("w:br"):
            if el.get(qn("w:type")) == "page":  # typed page breaks: the style says where pages start
                el.getparent().remove(el)
                continue
            break
        el.text = (el.text or "").lstrip()
        if el.text:
            break
    for t in p.iter(qn("w:t")):
        if t.text and "  " in t.text:
            t.text = re.sub(r" {2,}", " ", t.text)


def _cut_start(p: Any, pattern: re.Pattern[str]) -> str:
    """Take a typed bullet or number off the front; what was taken."""
    first = next((t for t in p.iter(qn("w:t")) if t.text), None)
    if first is None or not (m := pattern.match(first.text)):
        return ""
    first.text = first.text[m.end() :]
    return m.group(0).strip()


def _style(doc: Any, name: str) -> Any:
    try:
        return doc.styles[name]
    except KeyError:
        return doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH, builtin=True)


def _font(st: Any, face: str, size: float, *, bold: bool = False, italic: bool = False, colour: str = "000000") -> None:
    st.font.name, st.font.size, st.font.bold, st.font.italic = face, Pt(size), bold, italic
    st.font.color.rgb = RGBColor.from_string(colour)
    fonts = st.element.get_or_add_rPr().get_or_add_rFonts()
    for key in list(fonts.attrib):
        if "Theme" in key:
            del fonts.attrib[key]
    for side in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        fonts.set(qn(side), face)
    _drop(st.element.find(qn("w:rPr")), "w:caps", "w:smallCaps", "w:spacing", "w:u")


def _para(st: Any, *, line: float, before: float = 0, after: float = 0, keep: bool = False) -> None:
    f = st.paragraph_format
    f.line_spacing, f.space_before, f.space_after = line, Pt(before), Pt(after)
    f.left_indent = f.first_line_indent = f.right_indent = Pt(0)
    f.alignment, f.keep_with_next, f.widow_control = None, keep, True
    _drop(st.element.find(qn("w:pPr")), "w:pBdr", "w:shd", "w:contextualSpacing")


def _edge(p: Any, side: str, colour: str, size: int, space: int) -> None:
    ppr = p.get_or_add_pPr()
    box = ppr.find(qn("w:pBdr"))
    if box is None:
        box = OxmlElement("w:pBdr")
        ppr.insert_element_before(box, "w:shd", "w:tabs", "w:suppressAutoHyphens", "w:spacing", "w:ind", "w:jc", "w:rPr", "w:sectPr")
    line = OxmlElement(f"w:{side}")
    for k, v in (("val", "single"), ("sz", str(size)), ("space", str(space)), ("color", colour)):
        line.set(qn(f"w:{k}"), v)
    box.append(line)


def _wash(p: Any, colour: str) -> None:
    ppr = p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    for k, v in (("val", "clear"), ("color", "auto"), ("fill", colour)):
        shd.set(qn(f"w:{k}"), v)
    ppr.insert_element_before(shd, "w:tabs", "w:suppressAutoHyphens", "w:spacing", "w:ind", "w:jc", "w:rPr", "w:sectPr")


def _page_field(par: Any, what: str = "PAGE") -> None:
    f = OxmlElement("w:fldSimple")
    f.set(qn("w:instr"), what)
    r, t = OxmlElement("w:r"), OxmlElement("w:t")
    t.text = "1"
    r.append(t)
    f.append(r)
    par._p.append(f)


def _new(doc: Any, before: Any, text: str = "", style: str = "Normal", *, mark: bool = False) -> Any:
    """A new paragraph in front of an element; ``mark``: something they still have to fill in."""
    p = OxmlElement("w:p")
    before.addprevious(p)
    par = Paragraph(p, doc._body)
    par.style = _style(doc, style)
    if text:
        run = par.add_run(text)
        if mark:
            run.font.highlight_color = WD_COLOR_INDEX.YELLOW
    return par


def _edges(section: Any) -> tuple[str, str]:
    return tuple(  # type: ignore[return-value]
        "" if part.is_linked_to_previous else " ".join(p.text for p in part.paragraphs if p.text.strip()).strip()
        for part in (section.header, section.footer)
    )


def _running(doc: Any, style: str, title: str, student: str, cover: bool) -> None:
    """The page numbers (and the surname MLA wants with them). Words of their own in a header
    or footer stay where they are."""
    for i, section in enumerate(doc.sections):
        section.left_margin = section.right_margin = section.top_margin = section.bottom_margin = Inches(1)
        if i:
            section.header.is_linked_to_previous = section.footer.is_linked_to_previous = True
            continue
        section.different_first_page_header_footer = cover and style == "chicago"
        head, foot = _edges(section)
        top = style in ("apa", "mla")
        part = section.header if top else section.footer
        part.is_linked_to_previous = False
        theirs = head if top else foot
        only_number = not re.search(r"[^\W\d]", re.sub(r"(?i)\bpage\b|\bof\b", "", theirs)) or (
            bool(student) and theirs.split()[:1] == student.split()[-1:]
        )
        if only_number:
            for el in list(part._element):
                part._element.remove(el)
            par = part.add_paragraph()
        else:
            par = part.add_paragraph()
        par.style = _style(doc, "Normal")
        par.paragraph_format.first_line_indent = Pt(0)
        par.paragraph_format.line_spacing = 1
        par.alignment = WD_ALIGN_PARAGRAPH.RIGHT if top else WD_ALIGN_PARAGRAPH.CENTER
        if style == "mla" and student:
            par.add_run(student.split()[-1] + " ")
        if style == "clean":
            par.add_run("Page ")
            _page_field(par)
            par.add_run(" of ")
            _page_field(par, "NUMPAGES")
            for r in par._p.iter(qn("w:r")):
                rpr = r.get_or_add_rPr()
                for tag, val in (("w:color", SOFT), ("w:sz", "18")):
                    el = OxmlElement(tag)
                    el.set(qn("w:val"), val)
                    rpr.append(el)
        else:
            _page_field(par)


def _tables(doc: Any, style: str) -> int:
    n = 0
    for table in doc.tables:
        rows = table.rows
        if not len(rows) or len(table.columns) < 2:
            continue  # a box drawn with a table: leave it
        n += 1
        pr = table._tbl.tblPr
        _drop(pr, "w:tblBorders", "w:shd")
        edges = OxmlElement("w:tblBorders")
        # A paper's table has three lines across and none down; a handout's has light rows.
        inside = "D5DDE7" if style == "clean" else ""
        for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
            el = OxmlElement(f"w:{side}")
            drawn = side in ("top", "bottom") or (side == "insideH" and inside)
            el.set(qn("w:val"), "single" if drawn else "nil")
            if drawn:
                el.set(qn("w:sz"), "8" if side != "insideH" else "4")
                el.set(qn("w:color"), (ACCENT if side != "insideH" else inside) if style == "clean" else "000000")
            edges.append(el)
        pr.insert_element_before(edges, "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook", "w:tblCaption")
        for i, row in enumerate(rows):
            for tc in row._tr.findall(qn("w:tc")):
                tcpr = tc.get_or_add_tcPr()
                _drop(tcpr, "w:shd", "w:tcBorders")
                if i == 0:
                    line = OxmlElement("w:tcBorders")
                    low = OxmlElement("w:bottom")
                    for k, v in (("val", "single"), ("sz", "8"), ("color", ACCENT if style == "clean" else "000000")):
                        low.set(qn(f"w:{k}"), v)
                    line.append(low)
                    tcpr.insert_element_before(line, "w:shd", "w:noWrap", "w:tcMar", "w:textDirection", "w:tcFitText", "w:vAlign")
                    if style == "clean":
                        fill = OxmlElement("w:shd")
                        for k, v in (("val", "clear"), ("color", "auto"), ("fill", ACCENT)):
                            fill.set(qn(f"w:{k}"), v)
                        tcpr.insert_element_before(fill, "w:noWrap", "w:tcMar", "w:textDirection", "w:tcFitText", "w:vAlign")
                for p in tc.iter(qn("w:p")):
                    _bare(p)
                    par = Paragraph(p, doc._body)
                    par.style = _style(doc, "Normal")
                    f = par.paragraph_format
                    f.first_line_indent, f.line_spacing = Pt(0), 1.15
                    f.space_before = f.space_after = Pt(3)
                    if i == 0:
                        for run in par.runs:
                            run.bold = True
                            if style == "clean":
                                run.font.color.rgb = RGBColor(255, 255, 255)
    return n


def _only_details(text: str, details: dict[str, str]) -> bool:
    known = set(re.findall(r"\w+", " ".join(details.values()).casefold())) | _LABELS
    return set(re.findall(r"\w+", text.casefold())) <= known


def dress(doc: Any, plan: Plan, style: str, *, front: bool = True) -> tuple[list[str], list[str]]:
    """Lay the open document out in ``style``: (what changed, what they still have to do).
    ``front``: with the name block or title page the style asks for."""
    paper = style != "clean"
    paras, roles = _body(doc), list(plan.roles)
    details = {k: v.strip() for k, v in plan.details.items() if k in DETAILS and v and v.strip()}
    before = _words(doc)
    gone: Counter[str] = Counter()
    changes: list[str] = []
    notes: list[str] = []

    # The styles themselves, so that what they add tomorrow looks the same.
    face, size = ("Times New Roman", 12) if paper else ("Calibri", 11)
    ink = "000000" if paper else INK
    normal = _style(doc, "Normal")
    _font(normal, face, size, colour=ink)
    _para(normal, line=2 if paper else 1.35, after=0 if paper else 8)
    # The document's own defaults too: some apps show those as the size of what is typed next.
    for el in doc.styles.element.iterfind(f"{qn('w:docDefaults')}//{qn('w:sz')}"):
        el.set(qn("w:val"), str(size * 2))
    for level in (1, 2, 3):
        st = _style(doc, f"Heading {level}")
        if paper:
            _font(st, face, size, bold=True, italic=level == 3)
            _para(st, line=2, keep=True)
            if level == 1 and style != "mla":
                st.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
        else:
            _font(st, face, (16, 13, 11.5)[level - 1], bold=True, colour=ACCENT if level < 3 else INK)
            _para(st, line=1.15, before=(18, 12, 8)[level - 1], after=4, keep=True)

    for i, words in plan.capitals.items():
        parts = [t for t in paras[i].iter(qn("w:t"))]
        parts[0].text = words
        for t in parts[1:]:
            t.text = ""
    # Every heading they left out, before anything moves.
    for at, words in sorted(plan.headings, reverse=True):
        head = _new(doc, paras[at], words, "Heading 1")
        paras.insert(at, head._p)
        roles.insert(at, "h1")
    if plan.headings:
        changes.append(f"Organised into sections: {', '.join(w for _, w in plan.headings)}"[:200])

    title_p = next((p for p, r in zip(paras, roles, strict=True) if r == "title"), None)
    title = _text(title_p).strip() if title_p is not None else ""
    numbered = bool(re.search(r"\[\d{1,2}\]", " ".join(_text(p) for p, r in zip(paras, roles, strict=True) if r == "body")))
    empties = 0
    extra: list[Any] = []  # name lines that say more than the block does: kept, in the block
    sources: list[Any] = []
    first_body = None
    typed_heads = sum(
        1 for p, r in zip(paras, roles, strict=True)
        if r in ("h1", "h2", "h3") and "eading" not in _look(doc, p)
    )

    for p, role in zip(paras, roles, strict=True):
        text = _text(p).strip()
        if not text and not _pictured(p) and not _has(p, "w:sectPr", "w:fldSimple", "w:fldChar") and not any(
            el.tag.endswith("}oMath") for el in p.iter()
        ):
            p.getparent().remove(p)
            empties += 1
            continue
        if role == "detail" and front:
            if _only_details(text, details):
                gone.update(re.findall(r"\w+", text.casefold()))
                p.getparent().remove(p)
            else:
                extra.append(p)
            continue
        listed = _has(p, "w:numPr")
        _bare(p, plain=role in ("title", "h1", "h2", "h3", "sources"))
        par = Paragraph(p, doc._body)
        f = par.paragraph_format
        if role in ("h1", "h2", "h3"):
            _drop(p.find(qn("w:pPr")), "w:numPr")
            par.style = _style(doc, f"Heading {role[1]}")
        elif role == "sources":
            _drop(p.find(qn("w:pPr")), "w:numPr")
            par.style = _style(doc, "Heading 1")
            if paper:
                par.alignment, f.page_break_before = WD_ALIGN_PARAGRAPH.CENTER, True
                want = SOURCES_HEAD[style]
                if text.strip(" :").casefold() != want.casefold() or text != want:
                    gone.update(re.findall(r"\w+", text.casefold()))
                    for t in list(p.iter(qn("w:t")))[1:]:
                        t.text = ""
                    next(p.iter(qn("w:t"))).text = want
                if style == "mla":
                    for run in par.runs:
                        run.bold = False
        else:
            par.style = _style(doc, "Normal")
        if role == "title":
            title_p = p
            par.alignment = WD_ALIGN_PARAGRAPH.CENTER if paper else None
            for run in par.runs:
                run.bold = style != "mla"
                if not paper:
                    run.font.size, run.font.color.rgb = Pt(24), RGBColor.from_string(ACCENT)
            if not paper:
                f.space_after, f.line_spacing = Pt(2), 1.05
        elif role == "source":
            sources.append(p)
            if not numbered:
                taken = _cut_start(p, _BULLET) or _cut_start(p, _NUMBER)
                gone.update(re.findall(r"\w+", taken.casefold()))
            _drop(p.find(qn("w:pPr")), "w:numPr")
            f.left_indent, f.first_line_indent = Inches(0.5), Inches(-0.5)
            if style == "chicago":
                f.line_spacing, f.space_after = 1, Pt(12)
        elif role == "quote":
            f.left_indent = Inches(0.5)
            if not paper:
                f.left_indent = Inches(0.25)
                _edge(p, "left", "B8C7D9", 18, 10)
        elif role == "list" and not listed:
            if _BULLET.match(text):
                _cut_start(p, _BULLET)
                first = next(r for r in p.iter(qn("w:r")) if _text(r))
                lead = copy.deepcopy(first)
                for el in list(lead):
                    if el.tag != qn("w:rPr"):
                        lead.remove(el)
                dot, tab = OxmlElement("w:t"), OxmlElement("w:tab")
                dot.text = "•"
                lead.extend([dot, tab])
                first.addprevious(lead)
            f.left_indent, f.first_line_indent = Inches(0.5), Inches(-0.25)
            f.tab_stops.add_tab_stop(Inches(0.5))
            if not paper:
                f.space_after = Pt(3)
        elif role == "question":
            for run in par.runs:
                run.bold = True
            if not paper:
                _edge(p, "left", ACCENT, 24, 8)
                _wash(p, WASH)
                f.left_indent, f.space_before, f.space_after = Inches(0.15), Pt(14), Pt(8)
                f.keep_with_next = True
        elif role == "caption":
            f.line_spacing = 1.15
            f.space_after = Pt(10)
            if not paper:
                par.alignment = WD_ALIGN_PARAGRAPH.CENTER
                for run in par.runs:
                    run.font.size, run.font.color.rgb = Pt(9.5), RGBColor.from_string(SOFT)
        elif role == "code":
            for run in par.runs:
                run.font.name, run.font.size = "Consolas", Pt(10)
            f.line_spacing, f.space_after = 1, Pt(0)
        elif role == "body":
            if _pictured(p) and not text:
                par.alignment, f.keep_with_next, f.line_spacing = WD_ALIGN_PARAGRAPH.CENTER, True, 1
            elif paper and not listed:
                f.first_line_indent = Inches(0.5)
        if first_body is None and role != "title":
            first_body = p

    # In order of the alphabet, as every style asks, unless the text points at them by number.
    moved = False
    if paper and len(sources) > 1 and not numbered:
        order = sorted(sources, key=lambda p: re.sub(r"^\W*(?:(?:the|a|an)\s+)?", "", _text(p).casefold()))
        if order != sources and all(a.getnext() is b for a, b in itertools.pairwise(sources)):
            spot = sources[-1].getnext()
            for p in order:
                spot.addprevious(p) if spot is not None else doc.element.body.append(p)
            moved = True
    bare_links = sum(1 for p in sources if re.fullmatch(r"\W*(?:https?://|www\.)\S+\W*", _text(p).strip()))

    # The front: a title page, MLA's four lines, or one quiet line under the title.
    top = title_p if title_p is not None and title_p.getparent() is not None else first_body
    student = details.get("student", "")
    if front and top is not None:
        blank = {k: f"[{n}]" for k, n in zip(DETAILS, ("Your name", "School", "Course", "Instructor", "Due date"), strict=True)}

        def line(key: str, at: Any, *, centred: bool) -> Any:
            par = _new(doc, at, details.get(key) or blank[key], mark=key not in details)
            if centred:
                par.alignment = WD_ALIGN_PARAGRAPH.CENTER
            return par

        if style in ("apa", "chicago"):
            head = _new(doc, top, title or "[Title]", mark=not title)
            head.alignment, head.paragraph_format.space_before = WD_ALIGN_PARAGRAPH.CENTER, Pt(144)
            head.paragraph_format.space_after = Pt(24 if style == "apa" else 160)
            for run in head.runs:
                run.bold = True
            for key in ("student", "school", "course", "instructor", "due") if style == "apa" else ("student", "course", "instructor", "due"):
                line(key, top, centred=True)
            for p in extra:
                top.addprevious(p)
                _bare(p)
                Paragraph(p, doc._body).alignment = WD_ALIGN_PARAGRAPH.CENTER
            if style == "chicago" and title_p is not None:
                title_p.getparent().remove(title_p)  # it is on the title page, and only there
                top = first_body
            if top is not None:
                Paragraph(top, doc._body).paragraph_format.page_break_before = True
            changes.append("Title page")
        elif style == "mla":
            for key in ("student", "instructor", "course", "due"):
                line(key, top, centred=False)
            for p in extra:
                top.addprevious(p)
                _bare(p)
            changes.append("Name, instructor, course and date at the top left")
        else:
            under = title_p.getnext() if title_p is not None else top
            said = "   |   ".join(details[k] for k in ("student", "course", "instructor", "school", "due") if k in details)
            for p in extra:
                under.addprevious(p)
                _bare(p)
            if under is not None and (said or title_p is not None):
                meta = _new(doc, under, said)
                for run in meta.runs:
                    run.font.color.rgb, run.font.size = RGBColor.from_string(SOFT), Pt(10.5)
                meta.paragraph_format.space_after = Pt(14)
                _edge(meta._p, "bottom", ACCENT, 8, 6)
        if paper:
            missing = [blank[k] for k in DETAILS if k not in details and not (k == "school" and style != "apa")]
            if missing:
                notes.append(f"Fill in {', '.join(missing)}: marked in yellow.")
            if not title:
                notes.append("It has no title yet.")
    tables = _tables(doc, style)
    _running(doc, style, title, student, front)

    changes.insert(0, "Times New Roman 12, double spaced, one inch margins" if paper else "One font, even spacing, a clear title")
    if plan.capitals:
        changes.append("Even capitals in the headings")
    if any(r in ("h1", "h2", "h3") for r in roles):
        changes.append("Real headings" + (f" ({typed_heads} were only typed in bold)" if typed_heads > 0 else ""))
    if "question" in roles and not paper:
        changes.append("Each question set apart from its answer")
    if sources:
        changes.append("Sources hanging" + (" and in alphabetical order" if moved else "") + (", on their own page" if paper else ""))
    if tables:
        changes.append(f"{tables} table{'s' if tables > 1 else ''} restyled")
    changes.append({"mla": "Surname and page number top right", "apa": "Page number top right"}.get(style, "Page numbers"))
    if empties > 1:
        changes.append(f"{empties} blank lines taken out")
    if bare_links:
        notes.append(f"{bare_links} source{'s are' if bare_links > 1 else ' is'} only a link: each needs an author, date and title.")
    if paper and not sources:
        notes.append(f"There is no {SOURCES_HEAD[style]} list in it.")

    lost = before - _words(doc) - gone
    if lost:
        # Never handed over with a word missing: better no copy than a shorter one.
        log.error("papers: %d words would have been lost", sum(lost.values()))
        raise RuntimeError("I couldn't lay that one out without losing some of your words, so I left it alone.")
    return changes, notes


# ------------------------------------------------------------------------------ a file, start to end
def _open(path: Path) -> Any:
    ext = path.suffix.lower()
    if ext == ".docx":
        return Document(str(path))
    if ext in (".txt", ".md"):
        from pyxi.agents.pixel_render import read_any_text

        doc = Document()
        for line in read_any_text(path).splitlines():
            if m := re.match(r"^(#{1,3})\s+(.*)$", line):
                doc.add_heading(m.group(2).strip(), level=len(m.group(1)))
            else:
                doc.add_paragraph(line)
        return doc
    if ext == ".pdf":
        from pyxi.docs import _pdf_as_word

        if (got := _pdf_as_word(path)) is not None:
            return got[1][0] if isinstance(got[1], tuple) else got[1]
        raise ValueError("That PDF is a scan, a picture of each page, so there is no text to lay out.")
    raise ValueError(f"I can lay out Word, text and typed PDF files, not {ext or 'this kind of file'}. Save it as .docx first.")


async def lay_out(
    path: Path,
    style: str,
    details: dict[str, str],
    ask: Callable[[str, str], Awaitable[tuple[str, float]]] | None,
    *,
    organise: bool = False,
    task: str = "",
    beside: Path | None = None,
) -> Laid:
    """A copy of the paper beside it, laid out in ``style``. The original is never touched.
    ``beside``: the file it is named after and saved next to, when ``path`` is a working copy."""
    from pyxi.agents.pixel_common import out_dir_for, unique_path

    doc = _open(path)
    if not any(_text(p).strip() for p in _body(doc)):
        raise ValueError(f"{path.name} has no text of its own to lay out.")
    plan = await read(doc, ask, organise or bool(_ASKS_ORDER.search(task)))
    plan.details = {**plan.details, **{k: v for k, v in details.items() if v}}
    changes, notes = dress(doc, plan, style)
    home = beside or path
    out = unique_path(out_dir_for(home), f"{home.stem} ({LABEL[style]}).docx")
    doc.save(str(out))
    return Laid(out, changes, notes, plan.cost_usd)
