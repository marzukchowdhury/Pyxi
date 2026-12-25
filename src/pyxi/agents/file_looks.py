"""A new look for a Word document or a spreadsheet someone already has: "make this more beautiful".

The decks' side of it is deck_restyle.py. Here the file itself is kept, with everything in it
(pictures, links, footnotes, formulas, comments), and only how it looks is changed: the design
new documents have (doc_looks.py) and the one new sheets have (sheet_looks.py). Every word and
every cell is compared with what it was before anything is saved, and a file that would lose one
is not saved at all."""

from __future__ import annotations

import logging
import re
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pyxi.agents.palettes import Palette, suits

log = logging.getLogger(__name__)
Ask = Callable[[str, str], Awaitable[tuple[str, float]]]


@dataclass
class Dressed:
    what: str = ""  # "3 headings, 2 tables": what was drawn anew
    changes: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    cost_usd: float = 0.0


def _count(n: int, thing: str) -> str:
    return f"{n} {thing}{'' if n == 1 else 's'}"


# ---------------------------------------------------------------------------- a Word document
async def document(path: Path, out: Path, ask: Ask | None) -> Dressed:
    """The document at ``path`` in a designed look, saved as ``out``."""
    import asyncio

    from docx import Document

    from pyxi.agents import papers

    doc = await asyncio.to_thread(Document, str(path))
    if not any(papers._text(p).strip() for p in papers._body(doc)):
        raise ValueError(f"{path.name} has no text of its own to lay out")
    plan = await papers.read(doc, ask, False)
    done = await asyncio.to_thread(_dress_document, doc, plan.roles, path.stem)
    done.cost_usd = plan.cost_usd
    await asyncio.to_thread(doc.save, str(out))
    return done


def _things(doc: Any) -> Counter[str]:
    """What is in the body that isn't words: pictures, links, notes, equations."""
    from docx.oxml.ns import qn

    tags = ("w:drawing", "w:pict", "w:object", "w:hyperlink", "w:footnoteReference", "w:endnoteReference", "w:commentReference", "w:sdt", "w:tbl")
    return Counter({t: sum(1 for _ in doc.element.body.iter(qn(t))) for t in tags})


def _starts_page(p: Any) -> bool:
    """Does a new page start with this paragraph, or with a break before its first word?"""
    from docx.oxml.ns import qn

    if (own := p.find(qn("w:pPr") + "/" + qn("w:pageBreakBefore"))) is not None and own.get(qn("w:val")) not in ("0", "false"):
        return True
    for el in p.iter(qn("w:t"), qn("w:br")):
        if el.tag == qn("w:br") and el.get(qn("w:type")) == "page":
            return True
        if el.tag == qn("w:t") and (el.text or "").strip():
            return False
    return False


def _titled(texts: list[str], roles: list[str]) -> list[str]:
    """A title nobody made look like one: the short first line, and the short one under it."""
    if "title" in roles:
        return roles
    said = [i for i, t in enumerate(texts) if t]

    def short(i: int) -> bool:
        return len(texts[i]) <= 80 and len(texts[i].split()) <= 11 and texts[i][-1] not in ".,;:?!"

    if len(said) < 4 or roles[said[0]] not in ("body", "detail", "h1") or not short(said[0]) or re.match(r"[\d\W]", texts[said[0]]):
        return roles
    out = list(roles)
    out[said[0]] = "title"
    if out[said[1]] in ("body", "detail") and short(said[1]):
        out[said[1]] = "detail"
    return out


def _dress_document(doc: Any, roles: list[str], name: str) -> Dressed:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt
    from docx.text.paragraph import Paragraph

    from pyxi.agents import doc_looks, papers

    paras = papers._body(doc)
    texts = [papers._text(p).strip() for p in paras]
    words, things = papers._words(doc), _things(doc)
    whole = "\n\n".join(texts)
    roles = _titled(texts, roles) if not doc_looks.is_letter(whole) else roles
    title = next((t for t, r in zip(texts, roles, strict=True) if r == "title"), "")
    letter = not title and doc_looks.is_letter(whole)
    look = suits(title or name, whole)
    d = doc_looks.Doc(look, letter=letter, doc=doc)
    made = Counter[str]()
    band: list[Any] = []  # the title and the lines that go with it
    begun = False  # past the title and what is said under it
    for i, (p, text, role) in enumerate(zip(paras, texts, roles, strict=True)):
        par = Paragraph(p, doc._body)
        if papers._has(p, "w:sectPr") or role == "code":
            continue
        if not text:
            if not papers._pictured(p) and not papers._has(p, "w:br", "w:footnoteReference", "w:bookmarkStart", "m:oMath", "w:sdt"):
                p.getparent().remove(p)  # the spaces between things are the styles' to make now
                made["blank line"] += 1
            elif papers._pictured(p):
                par.alignment = WD_ALIGN_PARAGRAPH.CENTER
            continue
        was = (par.style.name if par.style is not None else "") or "Normal"
        listed = papers._has(p, "w:numPr") or was.startswith("List ")
        side, starts = par.alignment, _starts_page(p)
        note = None if letter else doc_looks._NOTE.match(text)
        papers._bare(p, plain=role in ("title", "detail", "h1", "h2", "h3") and not letter)
        if role == "title" and not letter:
            band.append(d.panel(par, "Title"))
        elif role == "detail" and not letter and not begun:
            band.append(d.panel(par, "Title Line"))
        elif role in ("h1", "h2", "h3", "sources"):
            par.style = d.doc.styles[{"h2": "Heading 2", "h3": "Heading 3"}.get(role, "Heading 1")]
            made["heading"] += 1
            begun = True
        elif listed or papers._BULLET.match(text):
            if not listed:
                papers._cut_start(p, papers._BULLET)
            par.style = papers._style(doc, was if was.startswith("List ") else "List Paragraph" if listed else "List Bullet")
            if listed and not was.startswith("List "):
                par.paragraph_format.space_after = Pt(5)
            begun = True
        elif role == "quote" or (note and note.group(2) and len(text) < 600):
            d.panel(par, "Note")
            made["highlighted note"] += 1
            begun = True
        elif role == "question":
            par.style = d.doc.styles["Heading 3"]
            begun = True
        elif role == "caption":
            par.style = d.doc.styles["Caption"]
            under = i and papers._pictured(paras[i - 1])
            par.alignment = WD_ALIGN_PARAGRAPH.CENTER if under else side
        elif role == "source":
            par.style = d.doc.styles["Normal"]
            par.paragraph_format.left_indent, par.paragraph_format.first_line_indent = Pt(28), Pt(-28)
        elif band and not begun and len(text) <= 420 and not papers._pictured(p):
            par.style = d.doc.styles["Subtitle"]
            begun = True
        else:
            par.style = d.doc.styles["Normal"]
            begun = begun or bool(band)
            if side == WD_ALIGN_PARAGRAPH.CENTER or papers._pictured(p) or (letter and side is not None):
                par.alignment = side
        if starts and not _starts_page(p):  # a page they started themselves still starts there
            par.paragraph_format.page_break_before = True
    if band:
        band[-1].paragraph_format.space_after = Pt(22)
    for table in doc.tables:
        made["table"] += d.dress_table(table)
    foot = doc.sections[0].footer
    if band and not any(q.text.strip() or papers._has(q._p, "w:fldSimple", "w:instrText", "w:drawing") for q in foot.paragraphs):
        d.foot(title)
        made["page numbers"] = 1
    lost = words - papers._words(doc)
    if lost or things - _things(doc):
        log.error("file looks: %s would have lost %d words", name, sum(lost.values()))
        raise ValueError("it would have lost some of the words")
    parts = [_count(made[k], k) for k in ("heading", "table", "highlighted note") if made[k]]
    changes = [f"One look in {look.key} colours with one set of fonts, sizes and spacing"]
    if band:
        changes.append("The title on a band of colour")
    changes += [f"{_count(made[k], k)} redesigned" for k in ("heading", "table") if made[k]]
    if made["highlighted note"]:
        changes.append(f"{_count(made['highlighted note'], 'note')} set on a panel")
    if made.get("page numbers"):
        changes.append("Page numbers at the foot")
    return Dressed(" and ".join([", ".join(parts[:-1]), parts[-1]]) if len(parts) > 1 else "".join(parts), changes)


# ---------------------------------------------------------------------------- a spreadsheet
def workbook(book: Any) -> Dressed:
    """Every sheet of an opened workbook (ledger.Workbook) in the look a new one has. Values,
    formulas, comments and what a number is written as stay; saving it is the caller's."""
    from pyxi.agents.ledger import _header_row

    before = {ws.title: {at: c.value for at, c in ws._cells.items() if c.value is not None} for ws in book.wb.worksheets}
    look = book._palette()
    done = Dressed()
    tables = 0
    for ws in book.wb.worksheets:
        if ws.title in getattr(book, "own_look", ()):  # a summary comes designed (ledger_summary.py)
            continue
        try:
            n = _dress_sheet(ws, _header_row(ws), look)
        except Exception:
            log.warning("file looks: %s is left as it was", ws.title, exc_info=True)
            n = 0
        tables += n
        if n:
            done.changes.append(f"{ws.title}: {_count(n, 'table')} in {look.key} colours")
    after = {ws.title: {at: c.value for at, c in ws._cells.items() if c.value is not None} for ws in book.wb.worksheets}
    if before != after:
        raise ValueError("it would have changed something in the cells")
    if not tables:
        raise ValueError("there is no table in it to design")
    done.what = _count(tables, "table")
    return done


def _blocks(ws: Any, head: int) -> list[tuple[int, int]]:
    """The tables on a sheet, one under the other: (heading row, last row)."""
    filled = sorted({r for (r, _), c in ws._cells.items() if c.value not in (None, "")})
    out: list[tuple[int, int]] = []
    start = last = head
    for r in [*(r for r in filled if r > head), None]:
        if r == last + 1:
            last = r
            continue
        out.append((start, last))
        if r is not None:
            start = last = r
    # A line of its own above a later table is that table's name, not its headings.
    return [(a, b) for a, b in out if b > a]


def _dress_sheet(ws: Any, head: int, look: Palette) -> int:
    from openpyxl.styles import Font

    from pyxi.agents.sheet_looks import _shown, _tags, dress_sheet, dress_table

    blocks = _blocks(ws, head)
    if not blocks or ws.sheet_state != "visible":
        return 0
    n = 0
    for top, last in blocks:
        columns = _columns(ws, top)
        while columns is None and top + 1 < last:  # its name is on the row above its headings
            cells = [c for c in range(1, ws.max_column + 1) if ws.cell(top, c).value not in (None, "")]
            if len(cells) != 1:
                break
            if not ws.cell(top, cells[0]).fill.fill_type:
                ws.cell(top, cells[0]).font = Font(bold=True, size=13, color=look.ink)
            top += 1
            columns = _columns(ws, top)
        if columns is None:
            continue
        first, final = columns
        _plain(ws, top, last, first, final)
        _figures(ws, top, last, first, final)
        if n == 0:
            dress_sheet(ws, top, last, look)
        else:
            label = str(ws.cell(last, first).value or "").strip().casefold()
            for c in range(first, final + 1):  # as wide as the longest of its own words
                letter = ws.cell(top, c).column_letter
                longest = max((_shown(v) for r in range(top, last + 1) if (v := ws.cell(r, c).value) not in (None, "")), default=8)
                ws.column_dimensions[letter].width = max(ws.column_dimensions[letter].width or 13, min(52, longest + 5))
                _tags(ws, top, last, c)
            dress_table(ws, top, last, first, final, total=label in _TOTALS, look=look)
        n += 1
        beside = _columns(ws, top, final + 1)
        while beside is not None:  # totals per client, to the right of the timesheet
            a, b = beside
            end = top
            while end < last and any(ws.cell(end + 1, c).value not in (None, "") for c in range(a, b + 1)):
                end += 1
            if end > top:
                _plain(ws, top, end, a, b)
                _figures(ws, top, end, a, b)
                for c in range(a, b + 1):
                    letter = ws.cell(top, c).column_letter
                    longest = max((_shown(v) for r in range(top, end + 1) if (v := ws.cell(r, c).value) not in (None, "")), default=8)
                    ws.column_dimensions[letter].width = max(12, min(52, longest + 5))
                dress_table(ws, top, end, a, b, total=str(ws.cell(end, a).value or "").strip().casefold() in _TOTALS, look=look)
                n += 1
            beside = _columns(ws, top, b + 1)
    if n > 1:
        ws.print_area = None  # all of the tables, not only the first
    return n


_TOTALS = ("total", "totals", "grand total", "sum", "average")


def _columns(ws: Any, head: int, start: int = 1) -> tuple[int, int] | None:
    """The table's first and last column from ``start`` on, when that row reads as headings."""
    filled = [c for c in range(start, ws.max_column + 1) if ws.cell(head, c).value not in (None, "")]
    if len(filled) < 2 or not all(isinstance(ws.cell(head, c).value, str) and not ws.cell(head, c).value.startswith("=") for c in filled):
        return None
    final = filled[0]
    while final + 1 in filled:
        final += 1
    return (filled[0], final) if final > filled[0] else None


def _plain(ws: Any, head: int, last: int, first: int, final: int) -> None:
    """The old look off the table, so the new one can go on. Colours that say something (some
    rows red, some green) are kept: they are part of what the sheet says."""
    from openpyxl.styles import Alignment, Border, Font, PatternFill

    def colour(cell: Any) -> str:
        return str(cell.fill.fgColor.rgb or cell.fill.fgColor.theme) if cell.fill.fill_type else ""

    body = [ws.cell(r, c) for r in range(head + 1, last + 1) for c in range(first, final + 1)]
    kinds = {k for cell in body if (k := colour(cell))}
    rows = {r: {colour(ws.cell(r, c)) for c in range(first, final + 1)} for r in range(head + 1, last + 1)}
    striped = len(kinds) <= 2 and all(len(k) == 1 for k in rows.values())
    meant = len(kinds) > 1 and not striped
    for cell in [*(ws.cell(head, c) for c in range(first, final + 1)), *body]:
        if type(cell).__name__ == "MergedCell":
            continue
        if cell.row == head or not meant:
            cell.fill = PatternFill()
            if not cell.hyperlink:
                cell.font = Font(size=11, italic=cell.font.italic, strike=cell.font.strike, underline=cell.font.underline)
        cell.border = Border()
        cell.alignment = Alignment(wrap_text=cell.alignment.wrap_text)
    for table in ws.tables.values():
        table.tableStyleInfo = None


_MONEY = re.compile(r"(?i)\b(?:planned|budget\w*|costs?|prices?|spent|spend|amounts?|paid|left|remaining|actual|income|revenue|fees?|balance|due|expenses?|savings?|profit|subtotal)\b|[$€£]")


def _figures(ws: Any, head: int, last: int, first: int, final: int) -> None:
    """175.5 under 270: one way of writing the figures of a column that has no way of its own."""
    parts = []
    for c in range(first, final + 1):
        cells = [ws.cell(r, c) for r in range(head + 1, last + 1) if ws.cell(r, c).value not in (None, "")]
        worked = [x for x in cells if isinstance(x.value, str) and x.value.startswith("=")]
        typed = [x for x in cells if isinstance(x.value, (int, float)) and not isinstance(x.value, bool)]
        if cells and len(worked) + len(typed) == len(cells) and all(x.number_format == "General" for x in cells):
            money = bool(_MONEY.search(str(ws.cell(head, c).value or "")))
            parts.append((typed, cells, money, any(isinstance(x.value, float) and not x.value.is_integer() for x in typed)))
    most = max((len(str(abs(x.value)).split(".")[-1]) for typed, _, _, cents in parts if cents for x in typed if isinstance(x.value, float)), default=0)
    if not 1 <= most <= 2:
        return
    # A column of cents, and one worked out from them; never a column of whole numbers (years, counts).
    for typed, cells, money, cents in parts:
        if cents or money or not typed:
            for x in cells:
                x.number_format = "#,##0.00"


NAMED = re.compile(r"(?i)\b(?:rows?|columns?|cells?|headers?|footers?|headings?|titles?|tabs?|margins?|page numbers?|bullets?)\b")


def about_a_part(asked: str) -> bool:
    """"Make the header row look nicer": one part of the file, not the file."""
    return bool(NAMED.search(asked or ""))
