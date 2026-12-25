"""Ledger building a deck: a plan of the slides first, then the slides, then a check.

"Make a presentation about X", "turn this report into slides", "a 10-slide pitch deck from
this PDF": the result is a real .pptx, built the way Ledger builds a big workbook
(ledger_build.py):

1. The source is read here, with no model: a Word, PDF, text or Markdown file as its headings,
   paragraphs and tables (a PDF through agents/pdf_layout.py, so its tables are tables), a
   spreadsheet as its sheets with each column's totals worked out. Every figure in it is
   noted.
2. One short call plans the deck: its title and theme, and for every slide its layout, its
   title, the ONE point it makes and the visual it carries. The plan is put right here where
   it breaks the rules (a title slide first, a closing slide last, the number of slides asked
   for, no chart where there are no figures).
3. The slides are written a few to a call, all the calls at the same time, each against the
   plan. The title and section slides need no call: the plan says all they hold.
4. A check, done here. A deck made from a document may hold only what the document says: a
   figure that is not in the source (or in the request) goes back to the model once, and if
   it is still there the line that holds it is taken out and said. A chart's figures are
   never typed by the model: it names a table and its columns, and the figures are read from
   the source here, then read back out of the saved file and compared. Text is measured with
   the real fonts so nothing runs off a slide (deck_design.py), every slide gets speaker
   notes, and the saved file is opened again and gone over.

Nothing the model writes is run, and no fact is added here: where the source has nothing for
a slide, the slide is left out.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from itertools import islice
from pathlib import Path
from typing import Any

from pyxi.agents import deck_design as design
from pyxi.agents import vector
from pyxi.agents.ledger_build import _turned_away, read_json
from pyxi.agents.palettes import PALETTES, suits
from pyxi.agents.sheet_facts import not_added

log = logging.getLogger(__name__)

MAX_SLIDES = 40
MIN_SLIDES = 3
PARALLEL = 8  # calls with the model at the same time
BATCH = 3  # slides written in one call
PLAN_CHARS = 24000  # of the source shown to the planner
FILL_CHARS = 14000  # of the source shown with each batch of slides
TABLE_ROWS = 40  # rows of a table shown to the model
TRIES = 3
BACKOFF = 1.5
SOURCE_EXTS = {".pdf", ".docx", ".txt", ".md", ".markdown", ".xlsx", ".xlsm", ".csv", ".pptx"}

Ask = Callable[[str, str], Awaitable[tuple[str, float]]]


class DeckError(ValueError):
    """Why the deck could not be made, said the way you'd tell a person."""


# ---------------------------------------------------------------------------- the source
@dataclass
class SrcTable:
    name: str
    header: list[str]
    rows: list[list[Any]]

    def column(self, said: Any) -> int | None:
        want = _norm(said)
        if not want:
            return None
        names = [_norm(h) for h in self.header]
        if want in names:
            return names.index(want)
        close = [i for i, h in enumerate(names) if h and (want in h or h in want)]
        if len(close) == 1:
            return close[0]
        if re.fullmatch(r"[a-z]", str(said).strip().lower()):  # "B": the second column
            i = ord(str(said).strip().lower()) - 97
            return i if i < len(self.header) else None
        return None

    def numeric(self, c: int) -> list[float]:
        """The figures in a column, the table's own Total row left out (it would count twice)."""
        return [
            v
            for r in self.rows
            if c < len(r) and (v := _number(r[c])) is not None and not _is_total(r)
        ]


@dataclass
class Source:
    names: list[str] = field(default_factory=list)
    kind: str = "topic"  # topic, document, spreadsheet
    text: str = ""
    tables: list[SrcTable] = field(default_factory=list)
    numbers: list[float] = field(default_factory=list)
    pictures: list[tuple[str, bytes, str]] = field(default_factory=list)  # id, the picture, where from
    chars: int = 0

    def table(self, said: Any) -> SrcTable | None:
        want = _norm(said)
        for t in self.tables:
            if _norm(t.name) == want:
                return t
        close = [t for t in self.tables if want and (want in _norm(t.name) or _norm(t.name) in want)]
        if len(close) == 1:
            return close[0]
        return self.tables[0] if len(self.tables) == 1 else None


def _norm(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value if value is not None else "").lower())


_TOTAL = re.compile(r"(?i)^\s*(grand\s+)?(sub\s?)?totals?\b")


def _is_total(row: list[Any]) -> bool:
    first = next((str(c) for c in row if str(c if c is not None else "").strip()), "")
    return bool(_TOTAL.match(first))


_NUMBER = re.compile(r"(?<![\w.])[-+]?\$?\d[\d,]*(?:\.\d+)?%?")


def _number(value: Any) -> float | None:
    """A cell as a number, when it plainly is one."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    t = str(value if value is not None else "").strip()
    if not t or not re.fullmatch(r"\(?[-+]?[$€£]?\s?\d[\d,]*(?:\.\d+)?\)?%?", t):
        return None
    try:
        v = float(re.sub(r"[,$€£\s()%+]", "", t))
    except ValueError:
        return None
    return -v if t.startswith("(") else v


def numbers_in(text: str) -> list[tuple[str, float, int]]:
    """Every figure written in this text: (as written, its value, its decimal places)."""
    out = []
    for m in _NUMBER.finditer(text or ""):
        raw = m.group(0)
        bare = re.sub(r"[,$%+]", "", raw)
        try:
            value = float(bare)
        except ValueError:
            continue
        out.append((raw, value, len(bare.split(".")[1]) if "." in bare else 0))
    return out


def known(value: float, places: int, have: list[float]) -> bool:
    """Is this figure one of the source's: as it stands, rounded, or said in thousands,
    millions or as a per cent of a share?"""
    slack = 0.5 * 10 ** (-places) + 1e-9
    for scale in (1.0, 1e3, 1e6, 1e9, 0.01):
        target, room = abs(value) * scale, slack * scale
        if any(abs(abs(h) - target) <= room for h in have):
            return True
    return False


def _shown(v: Any) -> str:
    if isinstance(v, (date, datetime)):
        return f"{v:%Y-%m-%d}" if not isinstance(v, datetime) or (v.hour, v.minute) == (0, 0) else f"{v:%Y-%m-%d %H:%M}"
    if isinstance(v, float):
        return f"{v:,.2f}".rstrip("0").rstrip(".") if abs(v) < 1e15 else str(v)
    return " ".join(str("" if v is None else v).split())


def _worked_out(t: SrcTable, src: Source) -> str:
    """A spreadsheet's table cleaned, with what its rows come to as tables of their own."""
    from pyxi.agents.sheet_facts import cleaned, split

    out = ""
    try:
        rows, left_out = cleaned(t.header, t.rows)
        t.rows = rows
        out = _table_text(t) + (f"\n({left_out}, so {len(rows)} rows count.)" if left_out else "")
        for name, header, lines in split(t.header, rows):
            made = SrcTable(name, header, lines)
            src.tables.append(made)
            out += "\n\n" + _table_text(made)
        if len(src.tables) > 1 and "\n\n" in out:
            out += "\n\nBuild the slides on the tables that say \"by\": they are what the rows come to. Chart those."
    except Exception as exc:
        log.info("deck: the rows weren't worked out: %s", type(exc).__name__)
        return out or _table_text(t)
    return out


def _table_text(t: SrcTable) -> str:
    def line(cells: list[Any]) -> str:
        return "| " + " | ".join(_shown(c).replace("|", "/")[:60] for c in cells) + " |"

    out = [f"Table \"{t.name}\" ({len(t.rows)} rows):", line(t.header)]
    out += [line(r) for r in t.rows[:TABLE_ROWS]]
    if len(t.rows) > TABLE_ROWS:
        out.append(f"... and {len(t.rows) - TABLE_ROWS} more rows (a chart reads them all)")
    stats = []
    for c, h in enumerate(t.header):
        nums = t.numeric(c)
        if not_added(h) and len(nums) >= max(2, len(t.rows) // 2):
            stats.append(f"{h}: lowest {_shown(float(min(nums)))}, highest {_shown(float(max(nums)))} (never add these up)")
        elif len(nums) >= max(2, len(t.rows) // 2):
            stats.append(
                f"{h}: total {_shown(float(sum(nums)))}, average {_shown(round(sum(nums) / len(nums), 2))}, "
                f"lowest {_shown(float(min(nums)))}, highest {_shown(float(max(nums)))}"
            )
    if stats:
        out.append("Worked out from the rows: " + "; ".join(stats) + ".")
    return "\n".join(out)


def _as_table(name: str, rows: list[list[Any]]) -> SrcTable | None:
    rows = [list(r) for r in rows if any(str(c if c is not None else "").strip() for c in r)]
    if len(rows) < 2:
        return None
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    header = [_shown(c) or f"Column {i + 1}" for i, c in enumerate(rows[0])]
    return SrcTable(name, header, rows[1:])


def _stats(t: SrcTable) -> list[float]:
    out: list[float] = []
    for c in range(len(t.header)):
        nums = t.numeric(c)
        out += nums
        if len(nums) >= 2:
            out += [float(sum(nums)), round(sum(nums) / len(nums), 2), float(len(nums))]
    out.append(float(len(t.rows)))
    return out


def read_source(paths: list[Path]) -> Source:
    """What the deck is made from, read with no model. Raises :class:`DeckError` for a file
    that can't be read or has nothing in it."""
    src = Source()
    parts: list[str] = []
    for path in paths:
        ext = path.suffix.lower()
        if ext not in SOURCE_EXTS:
            raise DeckError(
                f"I can make slides from Word, PDF, text, Markdown, Excel and CSV files, not {path.name}."
            )
        before = len(src.tables)
        try:
            text = _read_one(path, src)
        except DeckError:
            raise
        except Exception as exc:
            from pyxi.plainwords import plain_failure

            log.warning("deck: %s could not be read: %s", path.suffix, type(exc).__name__)
            why = plain_failure(
                exc, "It may be damaged, or open in another app. Close it and ask again.", 200
            )
            raise DeckError(f"I couldn't read {path.name}. {why}") from None
        if not text.strip() and len(src.tables) == before:
            raise DeckError(
                f"{path.name} has nothing in it to make slides from. If it's a scan, ask Pixel "
                "to make it searchable first."
            )
        src.names.append(path.name)
        parts.append(f"# File: {path.name}\n{text}" if len(paths) > 1 else text)
        if ext in (".xlsx", ".xlsm", ".csv"):
            src.kind = "spreadsheet" if src.kind in ("topic", "spreadsheet") else "document"
        else:
            src.kind = "document"
    src.text = "\n\n".join(parts).strip()
    src.chars = len(src.text)
    src.numbers = [v for _, v, _ in numbers_in(src.text)]
    for t in src.tables:
        src.numbers += _stats(t)
    return src


def _read_one(path: Path, src: Source) -> str:
    ext = path.suffix.lower()
    n = len(src.tables)
    if ext == ".pdf":
        from pyxi.agents.pixel_pdf import read_layout

        layout = read_layout(path)
        if layout is None:
            raise DeckError(
                f"I couldn't read {path.name}. It may be damaged, or locked with a password. "
                "Open it yourself to check, save a fresh copy, then ask again."
            )
        if not layout.words and layout.no_reader:
            # A scan, and the reader for scans isn't there: said as that. "Ask Pixel to make
            # it searchable first" sent them to the same missing reader.
            raise DeckError(layout.no_reader)
        out = []
        for b in layout.blocks:
            if hasattr(b, "rows"):
                t = _as_table(f"Table {len(src.tables) + 1}", b.rows)
                if t is not None:
                    src.tables.append(t)
                    out.append(_table_text(t))
            else:
                out.append(("# " if b.kind == "h1" else "## " if b.kind == "h2" else "- " if b.kind == "bullet" else "") + b.text)
        _pdf_pictures(path, src)
        return "\n\n".join(out)
    if ext == ".docx":
        from docx import Document
        from docx.table import Table as WordTable
        from docx.text.paragraph import Paragraph

        doc = Document(str(path))
        out = []
        for child in doc.element.body.iterchildren():
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "p":
                p = Paragraph(child, doc)
                text = p.text.strip()
                if not text:
                    continue
                style = (p.style.name if p.style is not None else "").lower()
                mark = "# " if style in ("title", "heading 1") else "## " if style.startswith("heading") else "- " if "list" in style else ""
                out.append(mark + text)
            elif tag == "tbl":
                wt = WordTable(child, doc)
                t = _as_table(f"Table {len(src.tables) + 1}", [[c.text.strip() for c in r.cells] for r in wt.rows])
                if t is not None:
                    src.tables.append(t)
                    out.append(_table_text(t))
        _docx_pictures(doc, src)
        return "\n\n".join(out)
    if ext in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook

        out = []
        for values in (False, True):  # the results when the file holds them, else what was typed
            wb = load_workbook(path, data_only=values, read_only=True)
            try:
                sheets = {ws.title: [list(r) for r in islice(ws.iter_rows(values_only=True), 2000)] for ws in wb.worksheets}
            finally:
                wb.close()
            if values:
                best = sheets
            else:
                typed = sheets
        for title, rows in best.items():
            rows = [[typed[title][i][j] if c is None and i < len(typed[title]) and j < len(typed[title][i]) and not str(typed[title][i][j] or "").startswith("=") else c for j, c in enumerate(r)] for i, r in enumerate(rows)]
            t = _as_table(title, _trim(rows))
            if t is not None:
                src.tables.append(t)
                out.append(_worked_out(t, src))
        if len(src.tables) == n:
            return ""
        return "\n\n".join(out)
    if ext == ".csv":
        import csv

        from pyxi.agents.pixel_render import read_any_text

        rows = list(csv.reader(read_any_text(path).splitlines()))[:2000]
        t = _as_table(path.stem, rows)
        if t is None:
            return ""
        src.tables.append(t)
        return _worked_out(t, src)
    if ext == ".pptx":
        from pyxi.agents.pixel_pdf import document_lines

        return "\n".join(document_lines(path))
    from pyxi.agents.pixel_render import read_any_text

    text = read_any_text(path).replace("\r\n", "\n")
    for block in re.findall(r"(?m)(?:^\|.*\|[ \t]*\n?){3,}", text):
        rows = [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in block.strip().splitlines()]
        rows = [r for r in rows if not all(re.fullmatch(r":?-{2,}:?", c or "-") for c in r)]
        t = _as_table(f"Table {len(src.tables) + 1}", rows)
        if t is not None:
            src.tables.append(t)
    return text


def _trim(rows: list[list[Any]]) -> list[list[Any]]:
    """A sheet's rows without the empty ones and the empty columns round them."""
    rows = [r for r in rows if any(c not in (None, "") for c in r)]
    if not rows:
        return []
    keep = [j for j in range(max(len(r) for r in rows)) if any(j < len(r) and r[j] not in (None, "") for r in rows)]
    return [[r[j] if j < len(r) else "" for j in keep] for r in rows]


def _pdf_pictures(path: Path, src: Source) -> None:
    try:
        from pypdf import PdfReader

        from pyxi.agents.pixel_pdf import _page_images

        reader = PdfReader(str(path))
        for i, page in enumerate(reader.pages[:60], 1):
            for img in _page_images(page):
                if len(src.pictures) >= 8:
                    return
                if _big_enough(img):
                    src.pictures.append((f"P{len(src.pictures) + 1}", img, f"page {i} of {path.name}"))
    except Exception:
        return


def _docx_pictures(doc: Any, src: Source) -> None:
    try:
        for rel in doc.part.rels.values():
            if "image" in rel.reltype and len(src.pictures) < 8 and _big_enough(rel.target_part.blob):
                src.pictures.append((f"P{len(src.pictures) + 1}", rel.target_part.blob, "the document"))
    except Exception:
        return


def _big_enough(blob: bytes) -> bool:
    try:
        import io

        from PIL import Image

        with Image.open(io.BytesIO(blob)) as im:
            return min(im.size) >= 200 and im.format in ("JPEG", "PNG", "GIF", "BMP", "TIFF")
    except Exception:
        return False


# ---------------------------------------------------------------------------- the request
_WORD_NUMBER = {
    "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40,
}  # fmt: skip
_COUNT = re.compile(rf"(?i)\b(\d{{1,3}}|{'|'.join(_WORD_NUMBER)})[- ]?(?:\w+[- ]){{0,1}}?slides?\b")
_EMPTY_TOPIC = re.compile(
    r"(?i)\b(make|create|build|give|do|write|prepare|put|together|me|us|a|an|the|new|some|please|"
    r"pyxi|ledger|can|you|i|need|want|would|like|powerpoint|ppt|pptx|presentation|deck|slides?|"
    r"slideshow|pitch|file|for|about|on|of|with|to|it|that|this|in|quick|nice|good|simple|short|"
    r"\d+|three|four|five|six|seven|eight|nine|ten|twelve|fifteen|twenty|thirty|forty|untitled)\b"
)


def slides_asked(task: str) -> int | None:
    m = _COUNT.search(task or "")
    if not m:
        return None
    word = m.group(1).lower()
    return int(word) if word.isdigit() else _WORD_NUMBER[word]


def has_topic(task: str, title: str = "") -> bool:
    """Does the request say what the deck is about? "Make me a presentation" does not."""
    left = _EMPTY_TOPIC.sub(" ", f"{task} {title}")
    return len(re.findall(r"[A-Za-z]{3,}", left)) >= 1


_WENT = re.compile(r"(?i)\bfrom\s+(?P<a>[A-Z$\u20ac\u00a3]{0,4}\d(?:[\d,.]*\d)?(?:%|\b)).{0,40}?\bto\s+(?P<b>[A-Z$\u20ac\u00a3]{0,4}\d(?:[\d,.]*\d)?%?)|\bto\s+(?P<b2>[A-Z$\u20ac\u00a3]{0,4}\d(?:[\d,.]*\d)?(?:%|\b)).{0,40}?\bfrom\s+(?P<a2>[A-Z$\u20ac\u00a3]{0,4}\d(?:[\d,.]*\d)?%?)")


_MOVED = re.compile(
    r"(?i)\b(?:r[io]se[ns]?|rising|gr[eo]w(?:n|s|ing|th)?|up|down|f[ae]ll(?:en|s|ing)?|dropp?(?:ed|s|ing)?|climb(?:ed|s)?|went|gone|"
    r"increas(?:ed?|es|ing)|decreas(?:ed?|es|ing)|cut|moved|jump(?:ed|s)?|improv(?:ed?|es|ement)|doubled|tripled|halved|shr[aiu]nk|"
    r"slid|slipped|reduced|raised|lowered|changed?|gain(?:ed)?|lost|reached|soared|surged|before)\b"
)


def _kind(text: str) -> str:
    """What a figure is counted in: "$" for $34,169, "%" for 12%, "year" for 2024, else ""."""
    m = re.search(r"([$\u20ac\u00a3\u09f3])?\s?\d[\d,.]*\s?(%)?", text)
    if m and (m[1] or m[2]):
        return m[1] or "%"
    return "year" if re.fullmatch(r"(?:19|20)\d\d", text.strip(" .")) else ""


def _same_kind(a: str, b: str) -> bool:
    """May one be the other's before? $18,200 and $21,000, never 180 sales and $34,169. Live, 25
    December: "Before 180, Now $34,169" was a slide, from "$34,169 from 180 sales"."""
    ka, kb = _kind(a), _kind(b)
    if "year" in (ka, kb):
        return False
    if ka == kb:
        return True
    if "%" in (ka, kb) or (ka and kb):
        return False
    # Money against a number with no sign: one of them was written short, when they are of a size.
    x, y = (float((_figures_in(t) or ["0"])[0] or 0) for t in (a, b))
    return min(x, y) > 0 and max(x, y) / min(x, y) < 5


def _said_large(base: dict[str, Any], was: str, now: str) -> dict[str, Any]:
    """Two figures that are no before and after: the one the title is about, large, with what the
    slide says of it under it."""
    title, point = str(base.get("title") or ""), str(base.get("point") or "")
    one = next((f for f in (now, was) if _figures_in(f) and set(_figures_in(f)) <= set(_figures_in(title))), now)
    number = (re.search(r"[$\u20ac\u00a3\u09f3]?\s?\d[\d,.]*\d%?|\d%?", one) or [one])[0]
    return {**base, "layout": "big_number", "number": number, "label": "" if point.strip(".") == title.strip(".") else point, "context": ""}


def _figures_in(text: str) -> list[str]:
    return [m.rstrip(".,").replace(",", "").removesuffix(".00") for m in re.findall(r"\d[\d,.]*", text)]


_RANKED = re.compile(r"(?i)\b(?:lead(?:s|ing)?|led|top(?:ped|s)?|best|most|biggest|highest|strongest|largest|busiest)\b")
_NOT_RANKED = re.compile(r"(?i)\b(?:gr[eo]w\w*|rose|risen|fell|fastest|change[ds]?|least|lowest|fewest|smallest|weakest|quietest|not|than|behind|after|but|while|except|per)\b")


# Advice names what did best: "build on", "focus on", "the products to push". Not when it says it
# is there to help what did badly, or gives a reason of its own.
_ADVISES = re.compile(
    r"(?i)\b(?:build(?:ing)? on|focus(?:ing)? on|lean(?:ing)? (?:on|into)|doubl(?:e|ing) down|invest(?:ing)? in|priorit\w+|promot(?:e|ing)|push(?:ing)?|"
    r"feature|back|bet on|protect|keep .{0,30}\b(?:front|stocked|first)|stock(?:ing)? (?:up|more|plenty)|make more|more of|expand(?:ing)?|"
    r"stars?|heroes|core|winners?|favou?rites?|best ?sellers?)\b"
)
_FOR_THE_WEAK = re.compile(r"(?i)\b(?:lift|raise|improve|boost|help|fix|revive|turn around|catch(?:ing)? up|slow(?:er|est)?|quiet(?:er|est)?|weak(?:er|est)?|low(?:er|est)?|least|under\w*|behind|grow\w*|margins?|cheap\w*|because|since|instead|not|don't|less|cut|drop|stop|work(?:ing)? on|needs?)\b")


@dataclass
class Ranking:
    """What a table's rows come to, in order, for each thing it measures."""

    by: str
    names: list[str]
    measures: dict[str, list[float]]

    @property
    def main(self) -> str:
        return next((m for m in self.measures if not re.fullmatch(r"(?i)count|rows|orders|sales count|number.*", m)), next(iter(self.measures)))

    def order(self, measure: str) -> list[int]:
        figures = self.measures[measure]
        return sorted(range(len(self.names)), key=lambda i: -figures[i])

    def line(self) -> str:
        return f"{self.by}, by {self.main}: " + ", ".join(f"{n + 1}. {self.names[i]} {_shown(self.measures[self.main][i])}" for n, i in enumerate(self.order(self.main)[:8]))

    def named(self, text: str) -> set[int]:
        firsts = [n.split()[0].casefold() for n in self.names]
        found = set()
        for i, name in enumerate(self.names):
            short = name.split()[0]
            words = [name, *([short] if len(short) > 3 and firsts.count(short.casefold()) == 1 else [])]
            if any(re.search(rf"(?i)(?<!\w){re.escape(w)}s?(?!\w)", text) for w in words):
                found.add(i)
        return found


def rankings(tables: list[SrcTable]) -> list[Ranking]:
    """Every table of the source that puts a figure against each of three or more names."""
    out = []
    for t in tables:
        rows = [r for r in t.rows if not _is_total(r)]
        if not 3 <= len(rows) <= 40 or not t.header:
            continue
        names = [_shown(r[0]) for r in rows]
        if not all(re.search(r"[^\W\d_]", n) for n in names) or len({n.casefold() for n in names}) != len(names):
            continue
        measures = {}
        for c in range(1, len(t.header)):
            figures = [_number(r[c]) if c < len(r) else None for r in rows]
            if all(f is not None for f in figures) and not not_added(t.header[c]):
                measures[t.header[c]] = [float(f) for f in figures if f is not None]
        if measures:
            out.append(Ranking(t.header[0], names, measures))
    return out


_CLAUSES = re.compile(r"(\s*[;:]\s*|,?\s+(?:but|while|then)\s+|,\s+(?:and\s+)?(?=(?:work|look|bring|give|try|find|use|plan|keep|make|push|promote|focus|build|cut|drop|stop|review|test)\b))", re.I)


def advice_off(text: str, ranks: list[Ranking]) -> tuple[Ranking, str] | None:
    """Advice that passes over what did better, in any of its clauses (see _clause_off)."""
    return next((off for c in _CLAUSES.split(text)[::2] if (off := _clause_off(c, ranks))), None)


def _clause_off(text: str, ranks: list[Ranking]) -> tuple[Ranking, str] | None:
    """Advice that passes over what did better, with the order it should have followed. Live, 25
    December: "Rye loaf and sourdough are the products to build on", with birthday cake second in
    the deck's own chart."""
    if not _ADVISES.search(text) or _FOR_THE_WEAK.search(text):
        return None
    named = [(r, r.named(text)) for r in ranks]
    named = [(r, n) for r, n in named if n]
    if len(named) != 1:
        return None  # a product in one month, or in one region: the whole's order says nothing of it
    r, said = named[0]
    if len(said) >= len(r.names) or len(said) > 4:
        return None
    for m, figures in r.measures.items():
        order = r.order(m)
        if said == set(order[: len(said)]) or figures[order[len(said) - 1]] == figures[order[len(said)]]:
            return None
    return r, f"{r.line()}"


def advice_put_right(text: str, ranks: list[Ranking]) -> str:
    """The same line with the names that came first; '' when a figure in it belongs to the name
    that would go, so the line can only be left out."""
    bits = _CLAUSES.split(text)
    for i in range(0, len(bits), 2):
        if (off := _clause_off(bits[i], ranks)) is None:
            continue
        if re.search(r"\d", bits[i]):
            return ""
        bits[i] = _names_the_top(bits[i], off[0].names, off[0].measures[off[0].main], advice=True)
    return "".join(bits)


def _names_the_top(title: str, names: list[str], figures: list[float], advice: bool = False) -> str:
    """A title that says which came out on top, held to the chart under it. Live, 25 December: "Rye
    loaf and sourdough led the best sellers" stood over a chart with birthday cake second."""
    if (not advice and (not _RANKED.search(title) or _NOT_RANKED.search(title))) or len(names) != len(figures) or len(names) < 3:
        return title
    firsts = [n.split()[0].casefold() for n in names if n.split()]
    said: list[tuple[int, str, int]] = []  # where in the title, as written there, which name
    for i, name in enumerate(names):
        short = name.split()[0] if name.split() and len(name.split()[0]) > 3 and firsts.count(name.split()[0].casefold()) == 1 else name
        m = re.search(rf"(?i)(?<!\w){re.escape(name)}s?(?!\w)", title) or re.search(rf"(?i)(?<!\w){re.escape(short)}(?!\w)", title)
        if m:
            said.append((m.start(), m[0], i))
    order = sorted(range(len(names)), key=lambda i: -figures[i])
    top = order[: len(said)]
    if not said or len(said) >= len(names) or figures[order[len(said) - 1]] == figures[order[len(said)]]:
        return title
    missing = [i for i in top if i not in [k for _, _, k in said]]
    for at, words, i in sorted(said, reverse=True):
        if i in top or not missing:
            continue
        new = names[missing.pop()]
        new = new if at == 0 or words[:1].isupper() else new[:1].lower() + new[1:]
        title = title[:at] + (new[:1].upper() + new[1:] if at == 0 else new) + title[at + len(words):]
    return title


def _from_the_plan(s: Slide) -> dict[str, Any] | None:
    """A slide whose own words couldn't be used, from what it was planned to say. Live, 24
    December: "sales 21000 up from 18200" was a third of what they asked for, and was left out."""
    if any("already on an earlier slide" in n for n in s.notes):
        return None
    title, point = s.title.strip(), (s.point or "").strip()
    if not point and len(title.split()) < 4:
        return None  # a topic, with nothing said about it
    base = {"title": title, "point": point, "notes": design._clean(s.spec.get("notes")) or point or title}
    if m := _WENT.search(point) or _WENT.search(title):
        was, now = m["a"] or m["a2"], m["b"] or m["b2"]
        if not _same_kind(was, now):
            return _said_large(base, was, now)
    else:
        was = now = ""
    if was and _MOVED.search(f"{title} {point}"):
        return {**base, "layout": "comparison", "left": {"heading": "Before", "points": [was]}, "right": {"heading": "Now", "points": [now]}, "verdict": ""}
    return {**base, "layout": "statement", "statement": title, "support": "" if point.strip(".").casefold() == title.strip(".").casefold() else point}


def _told_apart(side: dict[str, Any], own: list[Any], other: list[Any]) -> dict[str, Any]:
    """A side of a comparison without what is the same on both ("Measured in dollars") or says
    only that it is compared ("Baseline for comparison"). Live, 24 December: both were on a slide
    that had one figure a side to show."""
    said = lambda b: design.as_point(b).whole.strip(" .").casefold()  # noqa: E731
    same = {said(b) for b in other}
    kept = [b for b in own if said(b) not in same and not re.search(r"\b(?:baseline|for comparison|starting point|point of reference)\b", said(b))]
    return {**side, "points": kept or own[:1], "bullets": None}


# ---------------------------------------------------------------------------- prompts
_LAYOUT_NOTES = {
    "title": "the opening slide (always slide 1)",
    "section": "a divider that opens a part of the deck (only in a deck of 8 slides or more)",
    "statement": "one big sentence on its own: the claim the deck turns on; it can fill the slide with a photo behind it",
    "bullets": "two to six short points, each with a small picture; it can have a photo down one side",
    "two_columns": "two groups of points side by side, each with a heading",
    "comparison": "two options or a before and after, point for point, with a one-line verdict",
    "gallery": "two to four DIFFERENT things, places, animals or people that have names (three reef animals, four cities), side by side, each with its own photo and a line. Never facets of one thing (its location, its date, its builder): that is a bullets slide with one photo",
    "timeline": "three to six steps or dates in order",
    "cycle": "three to six steps that go round and start again (the water cycle, a life cycle, a feedback loop)",
    "big_number": "one figure that matters, with what it is; it can have a photo behind it",
    "chart": "a native chart of figures from one of the source's tables",
    "picture": "a photo with a caption: one of the source's pictures, or a photo of a real person, place or thing, found for you by what it shows",
    "closing": "the last slide: what to remember and what happens next (always the last slide)",
}

PLANNER = (
    "You are {name}, the documents specialist on the user's team, planning a slide deck. Each "
    "slide is written afterwards from this plan, so the plan is the deck: decide what every "
    "slide is for. Return JSON only:\n"
    '{"title": "<the deck\'s title, 8 words at most>", "subtitle": "<one line under it, or empty>", '
    '"theme": "<one of: {themes}>", "colours": "<one of: {palettes}>", "icon": "<the small picture '
    'that stands for the subject, one of: {icons}>", "cover": "<the photo for the opening slide, 1 to '
    '3 words naming a real thing, place or person as you would search a photo library, like \'honey '
    'bee\' or \'Tokyo skyline\'; or none for a subject no photo shows>", "slides": [{"layout": "<one of the layouts below>", '
    '"title": "<the slide\'s title, 9 words at most, said as the point and not as a topic>", '
    '"point": "<the ONE thing this slide says, in a sentence>", '
    '"visual": "<what it shows: chart: the table\'s name, its label column against its value '
    'column; or picture: P1, or what the photo shows (a gallery: what each photo shows); or none>"}]}\n'
    "Layouts:\n{layouts}\n"
    "Themes (the fonts and the manner): {theme_notes}. Pick the one that suits the subject, or the "
    "one they named. Colours: {palette_notes}. Pick the ones the subject itself has.\n"
    "Rules: one point a slide. Little to say makes a short deck: a slide that has one fact is a big_number (a "
    "count, a figure) or a statement, never bullets filled up with points nobody gave. A figure before and "
    "after is a comparison, once. Steps, dates and plans of THEIR own work only as given: 'we start the blog next "
    "month' is one fact, not a timeline. Slide 1 is the title slide and the last is the closing slide. "
    "{count} Vary the layouts: never the same one three times running, and use bullets for no "
    "more than half the slides. Tell a story in order: where things stand, what was found, what "
    "it means, what to do. When the subject is a set with a known number of members (the seven wonders, the "
    "eight planets), or the request lists the things to cover, EVERY one of them is in the deck: with more of them than "
    "slides, put two to four on a slide together (a gallery is made for it). {source_rule} A chart only where a table below holds the figures "
    "(name the table and the columns in \"visual\"), and a table is charted once: a figure the "
    "source only mentions or shows as a picture has no numbers, so it is never a chart, nor a "
    "slide that says its numbers are missing{picture_rule}. No em dashes."
)

# What a slide's spec holds that isn't words on the slide: never checked for figures.
_NOT_TEXT = ("chart", "n", "picture", "find", "icon", "_image", "_url", "_credit")

PICTURE_RULE = (
    ". A picture slide where a photo of a real person, place or thing helps the story (a "
    "deck about people, places, animals, nature, science, history, products or food reads like a magazine: "
    "photos on about half its slides, as a gallery, as a picture slide, behind a statement or down the side "
    "of a bullets slide), each of a different thing, and never for an idea a photo can't show"
)

SOURCE_RULE = (
    "This deck is made FROM the source below and from nothing else: every fact, name and figure "
    "on a slide must be in it. Do not add what you know from elsewhere, and do not make up a "
    "figure, a date, a quote or a name. If the source has too little for the number of slides "
    "asked for, plan fewer slides and say nothing of it."
)
TOPIC_RULE = (
    "There is no source file: write from what is well known about the subject and from what "
    "the request says. Do not make up statistics, quotes, dates or names of people: where a "
    "figure would be needed and you are not sure of it, plan the slide without one. Charts and "
    "big numbers only from figures the request itself gives."
)

WRITER = (
    "You are {name}, the documents specialist on the user's team, writing slides for a deck "
    "that is already planned. Write ONLY the slides asked for, each to its plan: its layout, "
    "its title and the one point it makes. Return JSON only: {\"slides\": [{\"n\": <slide "
    "number>, ...the fields of its layout..., \"notes\": \"<speaker notes: one to four full "
    "sentences the presenter says aloud; little to go on makes them short>\"}]}\n"
    "Fields by layout:\n"
    '- statement: "statement" (one sentence, 16 words at most), "support" (one short line). Where the plan\'s visual asks for a photo, also "find", as for a picture slide.\n'
    '- gallery: "items": 2 to 4 of {"find": "<the photo, as for a picture slide>", "head": "<the thing\'s name, 1 to 4 words>", "text": "<14 words at most about it>", "icon": "<a picture\'s name>"}.\n'
    '- bullets: "bullets": 2 to 6 of {"head": "<2 to 4 words>", "text": "<14 words at most, a whole thought>", "icon": "<a picture\'s name>"}, no two with the same icon. Where the plan\'s visual asks for a photo, also "find", as for a picture slide, and then 4 points at most.\n'
    '- two_columns: "left" and "right", each {"heading": "..", "icon": "<a picture\'s name>", "bullets": [2 to 4 short points]}.\n'
    '- comparison: "left" and "right", each {"heading": "..", "icon": "<a picture\'s name>", "points": [1 to 4, matched point for point; one figure against another is ONE point a side, a line like \'Sales: $15,900\']}, and "verdict" (one line).\n'
    '- timeline: "steps": [{"label": "<a date, or Step 1>", "text": "<9 words at most>", "icon": "<a picture\'s name>"}], 3 to 6 of them, in order.\n'
    '- cycle: the same "steps" as a timeline, each label 1 to 3 words naming the stage; the last leads back to the first.\n'
    '- big_number: "number" (the figure as it should be read, like 42% or 7,286), "label" (what it is, 8 words at most), "context" (one line). Where the plan\'s visual asks for a photo, also "find".\n'
    '- chart: "chart": {"type": "column|bar|line|pie", "table": "<the table\'s name>", "labels": "<the header of the column of names or dates>", "values": ["<the header of a column of figures>", ..]}, "takeaway" (one line: what the chart shows), "bullets" (0 to 2 short points). Never type the figures: they are read from the table.\n'
    '- picture: "picture" (a source picture\'s id, like P1) or "find" (the subject of the photo in 1 to 3 words, as you would search a photo library: a named person, place or thing, like "Lionel Messi", "Camp Nou" or "sourdough loaf", never a scene described), "caption" (one or two lines; with "find", the photo is chosen after you write, so the caption speaks about the subject and never says what the photo shows: no kit, place, year or action).\n'
    '- closing: "takeaways" (3 at most, each 12 words at most), "next" (one line: the ask, or the next step).\n'
    "The pictures' names, for \"icon\": {icons}. Pick what the words are about; leave it out when none fits.\n"
    "Every slide may also give \"title\" to sharpen the planned one (9 words at most). Plain "
    "words, no markdown, no em dashes, no emoji, nothing in brackets for someone to fill in. "
    "{source_rule}"
)
WRITER_SOURCE = (
    "Everything on a slide must come from the source below: no fact, name or figure from "
    "anywhere else, and every figure exactly as the source has it (rounding is fine). The "
    "speaker notes too."
)
WRITER_TOPIC = (
    "When it is about THEIR work (an update, results, a plan, a pitch), only what the request says "
    "happened: never add on a slide or in its notes that something was checked, went well, was hard, "
    "will be tracked or confirmed, was delivered as agreed, nor why a figure moved: a slide with one fact has "
    "one line, even where its layout asks for more. "
    "Write from what is well known about the subject. Do not make up statistics, quotes, dates "
    "or people; a figure only when the request itself gives it."
)


@dataclass
class Slide:
    n: int
    layout: str
    title: str = ""
    point: str = ""
    visual: str = ""
    spec: dict[str, Any] = field(default_factory=dict)
    state: str = "waiting"  # written, plain, dropped
    notes: list[str] = field(default_factory=list)  # what was changed on it here, for the user


@dataclass
class Deck:
    path: Path | None = None
    title: str = ""
    theme: str = ""
    slides: list[Slide] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    cost_usd: float = 0.0
    asked: int | None = None
    source: str = ""
    look: design.Theme | None = None  # the theme as drawn (a Google deck's has Google's fonts)

    @property
    def kept(self) -> list[Slide]:
        return [s for s in self.slides if s.state != "dropped"]

    def headline(self) -> str:
        n = len(self.kept)
        charts = sum(1 for s in self.kept if s.layout == "chart")
        text = f"Built {self.title}, a {n}-slide deck in the {design.THEMES[self.theme].name} theme"
        text += f" from {self.source}" if self.source else ""
        text += f", with {charts} chart{'s' if charts != 1 else ''} drawn from its figures" if charts else ""
        text += ", and speaker notes on every slide."
        if self.asked and self.asked != n:
            text += f" You asked for {self.asked} slides; " + (
                f"the most I make in one deck is {MAX_SLIDES}."
                if self.asked > MAX_SLIDES
                else f"there was enough in the source for {n}."
                if self.source
                else f"it came to {n}."
            )
        return text

    def changes(self) -> list[str]:
        return [f"Slide {i}: {s.title}" for i, s in enumerate(self.kept, 1)]


class Builder:
    def __init__(
        self,
        task: str,
        title: str,
        *,
        ask: Ask,
        sources: list[Path] | None = None,
        folder: Path,
        name: str = "Ledger",
        context: str = "",
        progress: Callable[[str], Awaitable[None]] | None = None,
        google: bool = False,
    ) -> None:
        self.google = google  # drawn into Google Slides (gslides_build.py): its fonts, no pictures
        self.task = task
        self.title = title
        self._ask = ask
        self.paths = list(sources or [])
        self.folder = folder
        self.name = name
        self.context = context
        self.progress = progress
        self.cost = 0.0
        self.gate = asyncio.Semaphore(PARALLEL)
        self.hold = 0.0
        self.colours = self.icon = ""  # the palette and the picture the planner chose
        self.src = Source()
        self.problems: list[str] = []
        self.failed: Exception | None = None  # the last call that could not be made

    # ------------------------------------------------------------------ talking to the model
    async def ask(self, system: str, prompt: str) -> dict[str, Any] | None:
        async with self.gate:
            for attempt in range(TRIES):
                if (wait := self.hold - time.monotonic()) > 0:
                    await asyncio.sleep(wait)
                try:
                    text, cost = await self._ask(system, prompt)
                    break
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if attempt + 1 == TRIES or not _turned_away(exc):
                        log.warning("deck build: a model call failed", exc_info=True)
                        self.failed = exc
                        return None
                    self.hold = max(self.hold, time.monotonic() + BACKOFF * 2**attempt)
            self.cost += cost
            return read_json(text)

    async def say(self, line: str) -> None:
        if self.progress:
            try:
                await self.progress(line)
            except Exception:
                log.debug("deck build: progress line dropped", exc_info=True)

    def brief(self, chars: int) -> str:
        head = f"Context from your teammates:\n{self.context[:3000]}\n\n" if self.context else ""
        named = f"The deck's working title: {self.title}" if self.title else "The deck has no title yet: give it one."
        text = f"{head}The request:\n{self.task}\n\n{named}"
        if self.src.kind == "topic":
            return text
        shown = self.src.text[:chars]
        if ranks := rankings(self.src.tables):
            text += (
                "\n\nIn order, worked out from the source:\n" + "\n".join(f"- {r.line()}" for r in ranks[:6])
                + "\nAdvice rests on these: a line that says what to build on, push or stock names the ones that come first, in "
                "order, with none passed over; one that says what needs work names the ones that come last. Give no reason, "
                "cause or plan the source doesn't hold."
            )
        cut = f"\n... (the source goes on: {self.src.chars:,} characters in all)" if self.src.chars > chars else ""
        text += f"\n\nThe source ({', '.join(self.src.names)}):\n{shown}{cut}"
        if self.src.pictures:
            text += "\n\nPictures in the source: " + "; ".join(f"{pid} (from {where})" for pid, _, where in self.src.pictures)
        return text

    # ------------------------------------------------------------------ the plan
    def allowed(self) -> list[str]:
        # A gallery needs photos beside words, which a Google deck's slides don't have yet.
        out = [k for k in _LAYOUT_NOTES if k not in ("chart", "picture") and not (k == "gallery" and self.google)]
        if self.chartable():
            out.append("chart")
        # A source's own picture, or a photo found by what it shows (pictures.py). Google takes
        # a picture only from a web address, so in a Google deck only found photos are placed.
        out.append("picture")
        return out

    def chartable(self) -> bool:
        return any(len(t.numeric(c)) >= 2 for t in self.src.tables for c in range(len(t.header)))

    async def plan(self) -> tuple[str, str, str, list[Slide]]:
        asked = slides_asked(self.task)
        want = max(MIN_SLIDES, min(MAX_SLIDES, asked)) if asked else None
        count = (
            f"Plan exactly {want} slides, the title and closing slides included."
            if want
            else "Plan as many slides as the content needs, between 6 and 12."
        )
        layouts = "\n".join(f"- {k}: {_LAYOUT_NOTES[k]}" for k in self.allowed())
        system = (
            PLANNER.replace("{name}", self.name)
            .replace("{themes}", ", ".join(design.THEMES))
            .replace("{palettes}", ", ".join(PALETTES))
            .replace("{palette_notes}", "; ".join(f"{p.key} ({', '.join(p.words.split()[:4])})" for p in PALETTES.values()))
            .replace("{icons}", ", ".join(vector.icons()))
            .replace("{layouts}", layouts)
            .replace("{theme_notes}", "; ".join(f"{t.key} ({t.suits})" for t in design.THEMES.values()))
            .replace("{count}", count)
            .replace("{source_rule}", TOPIC_RULE if self.src.kind == "topic" else SOURCE_RULE)
            .replace("{picture_rule}", PICTURE_RULE + (". A picture is from the list of pictures, or found by what it shows" if self.src.pictures else ""))
        )
        prompt = self.brief(PLAN_CHARS)
        await self.say("planning the slides")
        for attempt in range(2):
            data = await self.ask(
                system,
                prompt
                if attempt == 0
                else prompt + "\n\nYour last reply could not be read. Again: the JSON object only, shorter.",
            )
            if data and isinstance(data.get("slides"), list) and data["slides"]:
                short = want and self.src.kind == "topic" and len(self.put_right(data["slides"], want)) < want
                if not short or attempt:
                    break
                # They asked for seven and six were planned: once more, for the number they said.
                best = data
                data = await self.ask(system, f"{prompt}\n\nYou planned {len(data['slides'])} slides. The request is for {want}, the title and closing slides included. Plan all {want}.")
                if not (data and isinstance(data.get("slides"), list) and len(data["slides"]) > len(best["slides"])):
                    data = best
                break
        else:
            if self.failed is not None:
                raise self.failed  # the model could not be reached: said as that, not as a bad plan
            raise DeckError(
                "I couldn't plan the deck: the plan came back unreadable, twice. Ask again, or for fewer slides."
            )
        title = design._clean(data.get("title")) or self.title or "Presentation"
        slides = self.put_right(data["slides"], want)
        self.colours = str(data.get("colours") or "").strip().lower()
        self.icon = design._icon(data.get("icon"))
        cover = design._clean(data.get("cover"))[:60]
        slides[0].spec = {} if cover.lower() in ("", "none") else {"find": cover}
        return title[:120], design._clean(data.get("subtitle"))[:160], str(data.get("theme") or ""), slides

    def put_right(self, raw: list[Any], want: int | None) -> list[Slide]:
        """The plan as the rules have it: only layouts that can be drawn from this source, a
        title slide first and a closing slide last, no more slides than asked for."""
        ok = set(self.allowed())
        items: list[Slide] = []
        for item in raw[: MAX_SLIDES + 4]:
            if not isinstance(item, dict):
                continue
            layout = str(item.get("layout") or "bullets").strip().lower().replace(" ", "_").replace("-", "_")
            layout = {"two_column": "two_columns", "bignumber": "big_number", "number": "big_number", "content": "bullets", "quote": "statement", "photos": "gallery", "end": "closing"}.get(layout, layout)
            if layout not in ok:
                layout = "bullets"
            title = design._clean(item.get("title"))[:140]
            point = design._clean(item.get("point"))[:300]
            if not title and not point:
                continue
            items.append(Slide(0, layout, title or point, point or title, design._clean(item.get("visual"))[:200]))
        body = [s for s in items if s.layout not in ("title", "closing")]
        closing = next((s for s in reversed(items) if s.layout == "closing"), None)
        limit = (want or MAX_SLIDES) - 2
        body = body[: max(1, limit)]
        for a, b, c in zip(body, body[1:], body[2:], strict=False):  # striking twice running, a habit the third time
            if a.layout == b.layout == c.layout == "gallery":
                c.layout = "bullets"
        if len(body) + 2 < 8:  # a short deck has no dividers
            for s in body:
                if s.layout == "section":
                    s.layout = "statement"
        slides = [Slide(0, "title", self.title or "Title slide", ""), *body, closing or Slide(0, "closing", "Thank you", "What to remember.")]
        for n, s in enumerate(slides, 1):
            s.n = n
        return slides

    # ------------------------------------------------------------------ the slides
    def plan_text(self, slides: list[Slide]) -> str:
        return "\n".join(
            f"{s.n}. [{s.layout}] {s.title}. Point: {s.point}" + (f" Visual: {s.visual}." if s.visual and s.visual.lower() != "none" else "")
            for s in slides
        )

    def writer(self) -> str:
        return WRITER.replace("{name}", self.name).replace("{icons}", ", ".join(vector.icons())).replace(
            "{source_rule}", WRITER_TOPIC if self.src.kind == "topic" else WRITER_SOURCE
        )

    async def write(self, slides: list[Slide], batch: list[Slide], again: str = "") -> None:
        prompt = (
            f"{self.brief(FILL_CHARS)}\n\nThe plan of the whole deck:\n{self.plan_text(slides)}\n\n"
            f"Write slides {', '.join(str(s.n) for s in batch)} now."
            + (f"\n\n{again}" if again else "")
        )
        data = await self.ask(self.writer(), prompt)
        if data is None and not again:
            data = await self.ask(self.writer(), prompt + "\n\nYour last reply could not be read. Again: the JSON object only.")
        got = data.get("slides") if isinstance(data, dict) else None
        by_n = {}
        for item in got if isinstance(got, list) else []:
            if isinstance(item, dict):
                try:
                    by_n[int(item.get("n"))] = item
                except (TypeError, ValueError):
                    continue
        if len(batch) == 1 and not by_n and isinstance(got, list) and len(got) == 1 and isinstance(got[0], dict):
            by_n[batch[0].n] = got[0]
        for s in batch:
            if s.n in by_n:
                s.spec = by_n[s.n]
                s.state = "written"
            elif not again:
                s.state = "plain"  # nothing came back for it: the plan's own words

    # ------------------------------------------------------------------ the check
    def allowed_numbers(self) -> list[float]:
        return [*self.src.numbers, *(v for _, v, _ in numbers_in(f"{self.task} {self.context}"))]

    def strays(self, s: Slide) -> list[str]:
        """Figures on this slide that are in neither the source nor the request."""
        if self.src.kind == "topic":
            return []
        have = self.allowed_numbers()
        seen: list[str] = []
        for text in _texts(s.spec):
            for raw, value, places in numbers_in(text):
                if abs(value) <= 12 and places == 0 and "%" not in raw and "$" not in raw:
                    continue  # "three steps", "2 shops": a count of what is on the slide
                if not known(value, places, have) and raw not in seen:
                    seen.append(raw)
        return seen

    def strip(self, s: Slide, bad: list[str]) -> None:
        """Take out every line that still holds a figure the source doesn't have."""

        def clean(value: Any) -> Any:
            if isinstance(value, str):
                return "" if any(_has(value, b) for b in bad) else value
            if isinstance(value, list):
                return [c for c in (clean(v) for v in value) if c not in ("", None, {}, [])]
            if isinstance(value, dict):
                return {k: (v if k in _NOT_TEXT else clean(v)) for k, v in value.items()}
            return value

        s.spec = clean(s.spec)
        s.notes.append(f"left out {len(bad)} figure{'s' if len(bad) != 1 else ''} that {'are' if len(bad) != 1 else 'is'} not in the source ({', '.join(bad[:4])})")

    def chart_data(self, s: Slide, note: bool = True) -> tuple[dict[str, Any] | None, str]:
        """The figures for this slide's chart, read from the source: (the data, "") or
        (None, why there is no chart)."""
        spec = s.spec.get("chart") if isinstance(s.spec.get("chart"), dict) else {}
        table = self.src.table(spec.get("table")) if spec.get("table") or len(self.src.tables) == 1 else None
        if table is None:
            return None, "it named no table of the source"
        label = table.column(spec.get("labels"))
        values = spec.get("values") if isinstance(spec.get("values"), list) else [spec.get("values")]
        cols = [c for c in (table.column(v) for v in values if v) if c is not None and c != label]
        cols = [c for c in dict.fromkeys(cols) if len(table.numeric(c)) >= 2][:4]
        if not cols:
            return None, "the column it named holds no figures"
        if label is None and _norm(spec.get("labels")):
            return None, f"the table has no {str(spec.get('labels'))[:40]!r} column"
        if label is None:
            label = next((c for c in range(len(table.header)) if c not in cols and len(table.numeric(c)) < len(table.rows) / 2), None)
        if label is None:
            return None, "there is no column of names to put the figures against"
        groups: dict[str, list[float]] = {}
        for r in table.rows:
            name = _shown(r[label])[:40]
            nums = [_number(r[c]) for c in cols]
            if not name or all(v is None for v in nums) or _is_total(r):
                continue
            acc = groups.setdefault(name, [0.0] * len(cols))
            for i, v in enumerate(nums):
                acc[i] += v or 0.0
        if len(groups) < 2:
            return None, "there are fewer than two rows to chart"
        kind = str(spec.get("type") or "column").lower()
        names = list(groups)
        timed = sum(1 for n in names if re.search(r"\d{4}|(?i:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|q[1-4]|week|day)", n)) > len(names) / 2
        if len(names) > (24 if timed else 10):
            # the latest dates, or the biggest rows, biggest first
            names = names[-24:] if timed else sorted(names, key=lambda n: -groups[n][0])[:10]
            if note:
                s.notes.append(f"the chart shows {len(names)} of the table's {len(groups)} rows")
        if timed and kind in ("pie", "bar"):
            kind = "line" if len(names) > 6 else "column"
        data = {
            "categories": names,
            "series": [(table.header[c], [round(groups[n][i], 6) for n in names]) for i, c in enumerate(cols)],
        }
        return {"data": data, "chart_type": kind, "data_source": table.name}, ""

    def ready(self, s: Slide, deck_title: str, subtitle: str, section: int) -> dict[str, Any] | None:
        """One slide as the writer draws it, or None when there is nothing to put on it."""
        spec = dict(s.spec)
        out: dict[str, Any] = {
            "layout": s.layout,
            "title": design._clean(spec.get("title"))[:140] or s.title,
            "point": s.point,
            "notes": design._clean(spec.get("notes")) or s.point or s.title,
        }
        photo = {"image": spec.get("_image"), "image_url": spec.get("_url"), "credit": spec.get("_credit")} if spec.get("_image") else {}
        if s.layout == "title":
            return {**out, **photo, "title": deck_title, "subtitle": subtitle, "notes": subtitle or f"This deck is about {deck_title}."}
        if s.layout == "section":
            return {**out, "number": section, "notes": s.point or s.title}
        if s.state == "plain":
            if not s.point or s.point == s.title:
                return None
            s.notes.append("written from the plan alone")
            return {**out, "layout": "statement", "statement": s.point, "title": s.point}
        if s.layout == "chart":
            found, why = self.chart_data(s)
            if found is None:
                s.notes.append(f"no chart ({why})")
                side = [b for b in [spec.get("takeaway"), *(spec.get("bullets") or [])] if design._clean(b)]
                if not side:
                    return None
                if len(side) == 1:
                    return {**out, "layout": "statement", "statement": side[0], "title": side[0]}
                return {**out, "layout": "bullets", "bullets": side}
            # The same figures under a second title are no second chart. Live, 24 December: the
            # table of where the phone is kept came back as "Hours slept by age".
            drawn = (tuple(found["data"]["categories"]), {n for n, _ in found["data"]["series"]})
            if any(drawn[0] == cats and drawn[1] <= names for cats, names in self.charted):
                s.notes.append("its chart was already on an earlier slide")
                return None
            self.charted.append(drawn)
            if len(found["data"]["series"]) == 1:
                fixed = _names_the_top(out["title"], found["data"]["categories"], found["data"]["series"][0][1])
                if fixed != out["title"]:
                    log.info("deck build: slide %d's title put right against its chart", s.n)
                    out["title"] = fixed
            return {**out, **found, "takeaway": spec.get("takeaway"), "bullets": spec.get("bullets") or []}
        if s.layout == "picture":
            found = spec.get("_image")
            own = None if found or self.google else self.source_picture(s)
            image = found or own
            if image is None:
                if self.google and self.source_picture(s) is not None:
                    s.notes.append("no picture (Google Slides takes only a picture from the web, not one from the file)")
                elif not spec.get("find") and not s.notes:
                    s.notes.append("no picture (it named none of the source's)")
                if not design._clean(spec.get("caption")):
                    return None
                return {**out, "layout": "statement", "statement": spec.get("caption"), "title": spec.get("caption")}
            extra = {"image_url": spec.get("_url"), "credit": spec.get("_credit")} if found else {}
            return {**out, "image": image, "caption": spec.get("caption"), "whole": own is not None, **extra}
        if s.layout == "statement":
            statement = design._clean(spec.get("statement")) or s.point
            return {**out, **photo, "statement": statement, "title": statement, "support": spec.get("support")}
        if s.layout == "gallery":
            items = [i for i in spec.get("items") or [] if isinstance(i, dict) and design.as_point(i).whole][:4]
            items = [{**i, "image": i.get("_image"), "image_url": i.get("_url"), "credit": i.get("_credit")} for i in items]
            if not items:
                return None
            if len(items) > 1 and all(i["image"] for i in items):
                return {**out, "items": items}
            # A photo short: its points beside the photo there is, never a frame with nothing in it.
            one = next(({k: i[k] for k in ("image", "image_url", "credit")} for i in items if i["image"]), {})
            return {**out, **one, "layout": "bullets", "bullets": [{k: i.get(k) or "" for k in ("head", "text", "icon")} for i in items]}
        if s.layout == "big_number":
            if not design._clean(spec.get("number")) or not re.search(r"\d", str(spec.get("number"))):
                rest = [b for b in (spec.get("label"), spec.get("context")) if design._clean(b)]
                if not rest:
                    return None
                s.notes.append("no figure for a big number, so it is a plain slide")
                return {**out, "layout": "bullets", "bullets": rest}
            return {**out, **photo, "number": spec.get("number"), "label": spec.get("label"), "context": spec.get("context")}
        if s.layout in ("timeline", "cycle"):
            steps = [st for st in spec.get("steps") or [] if isinstance(st, dict)]
            if len(steps) < 2:
                texts = [design._clean(st.get("text")) for st in steps]
                return {**out, "layout": "bullets", "bullets": texts} if any(texts) else None
            if len(steps) == 2 and all(design._figure_of([design._clean(st.get("text"))]) for st in steps):
                # A before and an after with a figure each is no timeline: the figures are the slide.
                was, now = (design._clean(st.get("text")) for st in steps)
                if not _same_kind(was, now):
                    return _said_large(out, was, now)
                left, right = ({"heading": st.get("label"), "icon": st.get("icon"), "points": [st.get("text")]} for st in steps)
                return {**out, "layout": "comparison", "left": left, "right": right, "verdict": ""}
            return {**out, "steps": steps, "layout": "timeline" if len(steps) < 3 else s.layout}
        if s.layout in ("two_columns", "comparison"):
            left, right = (spec.get(k) if isinstance(spec.get(k), dict) else {} for k in ("left", "right"))
            items = lambda col: [b for b in (col.get("bullets") or col.get("points") or []) if design.as_point(b).whole]  # noqa: E731
            if not items(left) or not items(right):
                both = items(left) + items(right)
                return {**out, "layout": "bullets", "bullets": both} if both else None
            if s.layout == "comparison":
                left, right = _told_apart(left, items(left), items(right)), _told_apart(right, items(right), items(left))
                a, b = ([design.as_point(p).whole for p in col["points"]] for col in (left, right))
                times = re.compile(r"(?i)^(?:before|then|was|now|after|today|last|this)\b")
                if len(a) == len(b) == 1 and times.match(str(left.get("heading") or "")) and times.match(str(right.get("heading") or "")) and design._figure_of(a) and design._figure_of(b) and not _same_kind(a[0], b[0]):
                    return _said_large(out, a[0], b[0])
            return {**out, "left": left, "right": right, "verdict": spec.get("verdict")}
        if s.layout == "closing":
            takeaways = [b for b in (spec.get("takeaways") or spec.get("bullets") or []) if design.as_point(b).whole]
            return {**out, "takeaways": takeaways, "next": spec.get("next")}
        bullets = [b for b in (spec.get("bullets") or []) if design.as_point(b).whole]
        if not bullets:
            return None
        return {**out, **(photo if len(bullets) <= 5 else {}), "layout": "bullets", "bullets": bullets}

    # ------------------------------------------------------------------ all of it
    def source_picture(self, s: Slide) -> bytes | None:
        said = str(s.spec.get("picture") or "").strip().lower()
        return next((img for pid, img, _ in self.src.pictures if pid.lower() == said), None)

    async def find_pictures(self, slides: list[Slide]) -> None:
        """A real photo for each slide that asked for one by what it shows (deck_photos.py), all
        at once. Its address goes with it, for Google, and its credit goes on the slide."""
        from pyxi.agents import deck_photos, pictures

        spots: list[tuple[Slide, deck_photos.Spot]] = []
        for s in slides:
            if s.state == "dropped" or (self.google and s.layout != "picture"):
                continue  # Google's slides have no photo behind words
            if s.layout == "picture" and not self.google and self.source_picture(s) is not None:
                continue
            if s.layout not in ("picture", "title", "bullets", "statement", "big_number", "gallery"):
                continue
            own = [s.spec] if s.layout != "gallery" else [i for i in s.spec.get("items") or [] if isinstance(i, dict)][:4]
            for d in own:
                if what := str(d.get("find") or "").strip():
                    about = ". ".join(filter(None, [s.title, str(d.get("head") or ""), str(d.get("text") or "")]))
                    spots.append((s, deck_photos.Spot(what, about, d)))
        # The picture slides first when there are more than the photo library will answer for.
        spots.sort(key=lambda p: (p[0].layout not in ("picture", "title"), p[0].layout != "gallery"))
        spots = spots[: deck_photos.MOST]
        if not spots:
            return
        await self.say("finding pictures")
        await deck_photos.fill([spot for _, spot in spots], self.ask)
        for s, spot in spots:
            if s.layout == "picture" and not spot.found:  # the others are whole without one
                s.notes.append(f"no picture (none free to use was found of {pictures._query(spot.what)})")

    async def run(self) -> Deck:
        if self.paths:
            await self.say("reading " + ", ".join(p.name for p in self.paths[:2]))
            self.src = await asyncio.to_thread(read_source, self.paths)
            if self.src.chars > PLAN_CHARS:
                # Said, not left for them to find out: the last chapters are not in the deck.
                share = max(1, round(100 * PLAN_CHARS / self.src.chars))
                self.problems.append(
                    f"{', '.join(self.src.names)} is long: the slides are made from the first "
                    f"{share}% of it. Ask for a deck of one part to cover the rest."
                )
        title, subtitle, theme_said, slides = await self.plan()
        theme = design.pick_theme(self.task, theme_said)
        if not design.names_theme(self.task):  # a look they named keeps its own colours
            about = " ".join(f"{s.title} {s.point}" for s in slides)
            palette = PALETTES.get(self.colours) or suits(title, f"{self.task} {about}")
            theme = design.tinted(theme, palette, self.icon)
        if self.google:
            theme = design.for_google(theme)
        await self.say(f"writing {len(slides)} slides")
        todo = [s for s in slides if s.layout not in ("title", "section")]
        batches = [todo[i : i + BATCH] for i in range(0, len(todo), BATCH)]
        tasks = [asyncio.ensure_future(self.write(slides, b)) for b in batches]
        try:
            await asyncio.gather(*tasks)
        except BaseException:
            for t in tasks:
                t.cancel()
            raise
        # A figure the source doesn't have goes back once, then comes out.
        await self.say("checking every figure against the source")
        wrong = {s.n: bad for s in todo if s.state == "written" and (bad := self.strays(s))}
        ranks = rankings(self.src.tables)
        astray = {s.n: off for s in todo if s.state == "written" and s.n not in wrong for t in _texts(s.spec) if (off := advice_off(t, ranks))}
        if astray:
            log.info("deck build: %d slides give advice that passes over what did better", len(astray))
            await asyncio.gather(
                *(
                    self.write(
                        slides,
                        [s],
                        f"Slide {s.n} as you wrote it gives advice that passes over what did better. The order is: "
                        f"{astray[s.n][1]}. Write it again with advice that follows that order.",
                    )
                    for s in todo
                    if s.n in astray
                )
            )
            wrong |= {s.n: bad for s in todo if s.n in astray and (bad := self.strays(s))}
        if wrong:
            log.info("deck build: %d slides hold figures not in the source: %s", len(wrong), wrong)
            await asyncio.gather(
                *(
                    self.write(
                        slides,
                        [s],
                        f"Slide {s.n} as you wrote it holds figures that are not in the source: "
                        f"{', '.join(wrong[s.n])}. Write it again with only figures the source "
                        "has, or with none.",
                    )
                    for s in todo
                    if s.n in wrong
                )
            )
            for s in todo:
                if s.n in wrong and (bad := self.strays(s)):
                    self.strip(s, bad)
        for s in todo:  # whatever was written the second time
            s.title, s.point = advice_put_right(s.title, ranks) or s.title, advice_put_right(s.point, ranks)
            s.spec = _each_text(s.spec, lambda t: " ".join(p for p in (advice_put_right(x, ranks) for x in re.split(r"(?<=[.!?])\s+", t)) if p))
        await self.find_pictures([slides[0], *todo])
        deck = Deck(title=title, theme=theme.key, slides=slides, asked=slides_asked(self.task), look=theme)
        deck.source = ", ".join(self.src.names)
        await self.say("laying out the slides")
        writer, path = await asyncio.to_thread(self.draw, deck, title, subtitle, theme)
        deck.path = path
        deck.cost_usd = self.cost
        for s in deck.kept:
            if s.notes:
                self.problems.append(f"Slide {s.n} ({s.title[:40]}): {'; '.join(s.notes)}.")
        deck.problems = list(dict.fromkeys([*self.problems, *writer.problems]))
        return deck

    def draw(self, deck: Deck, title: str, subtitle: str, theme: design.Theme) -> tuple[design.DeckWriter, Path]:
        """Draw, save, and go over the saved file. Blocking."""
        from pyxi.agents.pixel_common import unique_path

        writer = design.DeckWriter(theme, title, google=self.google)
        section = 0
        # The small pictures of the deck's own points go round the one on its cover.
        points = [p for s in deck.slides for k in ("bullets", "steps", "items") for p in (s.spec.get(k) or []) if isinstance(p, dict)]
        icons = list(dict.fromkeys(i for p in points if (i := design._icon(p.get("icon")))))[:8]
        expected: dict[int, dict[str, Any]] = {}
        self.charted = []
        for s in deck.slides:
            if s.layout == "section":
                section += 1
            ready = self.ready(s, title, subtitle, section)
            if ready is None:
                ready = _from_the_plan(s)
            if ready is None:
                s.state = "dropped"
                self.problems.append(f"Left out the slide \"{s.title[:60]}\": the source had nothing to put on it.")
                continue
            if ready["layout"] == "title":
                ready["icons"] = icons
            points = [p for b in ready.get("bullets") or [] if (p := design.as_point(b)).whole]
            if ready["layout"] == "bullets" and len(points) == 1:  # one point is said large, not as a list of one
                only, line = points[0].text or points[0].whole, ready["title"]
                ready = {**ready, "layout": "statement", "statement": line, "support": "" if only.strip(".").casefold() == line.strip(".").casefold() else only}
            before = writer.n
            writer.add(ready)
            if writer.n == before:
                s.state = "dropped"
                continue
            s.n = writer.n
            s.title = ready.get("title") or s.title
            if ready.get("layout") == "chart" and writer.n in writer.charts:
                again, _ = self.chart_data(s, note=False)  # read from the source a second time
                expected[writer.n] = (again or {}).get("data") or {"categories": [], "series": []}
            elif s.layout == "chart":
                s.layout = "bullets"
        path = unique_path(self.folder, f"{_file_name(title)}.pptx")
        writer.save(path)
        found = design.audit(path, theme, writer.placed, writer.charts)
        # Every chart, read back from the file, against the source's own figures.
        for n, data in expected.items():
            drawn = writer.charts.get(n) or {}
            if drawn.get("categories") != data["categories"] or [v for _, v in drawn.get("series", [])] != [v for _, v in data["series"]]:
                found.problems.append(f"Slide {n}: the chart's figures are not the ones from the source.")
        self.problems.extend(found.problems)
        log.info(
            "deck build: %d slides, %d texts measured, %d charts checked, %d problems",
            found.slides, found.texts, found.charts, len(found.problems),
        )  # fmt: skip
        return writer, path


def _texts(value: Any) -> list[str]:
    """Every piece of text the model wrote for a slide (never the chart's table reference)."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [t for v in value for t in _texts(v)]
    if isinstance(value, dict):
        return [t for k, v in value.items() if k not in _NOT_TEXT for t in _texts(v)]
    return []


def _each_text(value: Any, change: Callable[[str], str]) -> Any:
    """The same slide with every piece of its text changed; a list's line that comes to nothing goes."""
    if isinstance(value, str):
        return change(value) if value else value
    if isinstance(value, list):
        return [c for v in value if (c := _each_text(v, change)) not in ("", {}, []) or v in ("", {}, [])]
    if isinstance(value, dict):
        return {k: (v if k in _NOT_TEXT else _each_text(v, change)) for k, v in value.items()}
    return value


def _has(text: str, raw: str) -> bool:
    return re.search(rf"(?<![\d.,]){re.escape(raw)}(?![\d])", text) is not None


def _file_name(title: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", title).strip(" .")[:80]
    if name.lower().endswith(".pptx"):
        name = name[:-5].rstrip(" .")
    return " ".join(name.split()) or "Presentation"


async def build(
    task: str,
    title: str,
    *,
    ask: Ask,
    sources: list[Path] | None = None,
    folder: Path,
    name: str = "Ledger",
    context: str = "",
    progress: Callable[[str], Awaitable[None]] | None = None,
    google: bool = False,
) -> Deck:
    """Plan, write, check and save a deck. Raises :class:`DeckError` (with why) when no deck
    could be made; nothing is saved then. ``google``: designed to be drawn into Google Slides
    (gslides_build.py), in fonts Google has."""
    return await Builder(
        task, title, ask=ask, sources=sources, folder=folder, name=name, context=context,
        progress=progress, google=google,
    ).run()  # fmt: skip
