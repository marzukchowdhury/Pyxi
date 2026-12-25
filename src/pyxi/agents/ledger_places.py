"""The outline's numbers, kept meaning the outline's while an edit list adds and takes away.

Ledger plans every edit against the outline it was shown: "add a heading after 3, then make
paragraph 7 a quote" means the paragraph that was 7 in the outline. Applied in order, the
heading moves that paragraph to 8, and the quote used to land one paragraph off. Deletions
were already kept straight (bottom_up, renumber); an addition before a later number was not.

``Places`` follows each file's paragraphs, rows, columns, table rows and slides through the
edits as they go in, and turns each edit's numbers from the outline's into where those things
are now. What it can't follow (a sort, a find-and-replace that split a paragraph, a raw API
request) stops it for that file's axis, and later numbers go through as they came, as before.

Things added after the same number go in the order they were listed: "a heading after 5, then
its words after 5" puts the words under the heading. A slide just added can be named "new".
Word open in the app keeps its own count (ledger_live_docs), so only its tables come here."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pyxi.agents.ledger_common import LedgerError

_TOP = -1
_END = 10**9

DOCS = {"docx", "gdoc"}
SHEETS = {"xlsx", "gsheet", "xlsx_live"}
DECKS = {"pptx", "gslides", "pptx_live"}

# Doc edits that add paragraphs after "after"; how many is measured (text after an empty line
# fills it, and adds none).
_DOC_ADDS = {"add_heading", "add_paragraph", "add_bullets", "page_break", "add_table", "add_image", "add_chart"}
_DOC_ITEM_KEYS = ("i", "paragraph", "from", "to")
# Sheet edits whose places are cells or ranges, by key.
_CELL_KEYS = ("range", "cell", "at", "to", "from", "start")
_TABLE_OPS = {
    "set_table_cells", "add_table_row", "add_table_column", "delete_table_row",
    "delete_table_column", "format_table", "merge_cells",
}  # fmt: skip
_A1 = re.compile(r"(?<![A-Za-z0-9_.])(\$?)([A-Z]{1,3})(\$?)([1-9]\d{0,6})(?![A-Za-z0-9_(])")


@dataclass
class Axis:
    """One line of numbered things (a doc's paragraphs, a sheet's rows), 0-based."""

    adds: list[tuple[int, int]] = field(default_factory=list)  # (after which outline place, how many)
    gone: set[int] = field(default_factory=set)  # outline places taken away
    lost: bool = False  # moved in a way that can't be followed: numbers go through as they came
    shuffled: bool = False  # and so that a row's number is another row's now (a sort)
    fresh: int | None = None  # where the newest added thing is now (slides: "new")

    def item(self, n: int, what: str = "That") -> int:
        if n in self.gone:
            raise LedgerError(f"{what} isn't there any more: an edit before this one took it away.")
        return n - sum(1 for g in self.gone if g < n) + sum(c for a, c in self.adds if a < n)

    def slot(self, a: int) -> int:
        """Where something added "after outline place a" goes now: after this place (-1 is the
        top). After anything already added there, so additions keep the order they came in."""
        if a >= _END:
            return a
        return a - sum(1 for g in self.gone if g <= a) + sum(c for at, c in self.adds if at <= a)

    def edge(self, n: int, end: bool) -> int:
        """A range's first or last place, even when that one was taken away."""
        if n not in self.gone:
            return self.item(n)
        return self.slot(n) if end else self.slot(n) + 1

    def added(self, a: int, count: int, now: int | None = None) -> None:
        if count <= 0:
            return
        at = self.slot(a) if a < _END else None
        if self.fresh is not None and at is not None and at < self.fresh:
            self.fresh += count
        self.adds.append((a, count))
        if at is not None:
            self.fresh = at + count
        elif now is not None:
            self.fresh = now - 1  # added at the end: the last one there is
        else:
            self.fresh = None

    def took(self, n: int) -> None:
        if n in self.gone:
            return
        now = self.item(n)
        if self.fresh is not None and now < self.fresh:
            self.fresh -= 1
        self.gone.add(n)

    @property
    def moved(self) -> bool:
        return bool(self.adds or self.gone)


def _int(v: Any) -> int | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    s = str(v).strip() if v is not None else ""
    return int(s) if re.fullmatch(r"-?\d+", s) else None


def _col(s: str) -> int:
    n = 0
    for ch in s:
        n = n * 26 + ord(ch) - 64
    return n


def _letters(n: int) -> str:
    out = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out


def _letters_only(v: Any) -> str | None:
    s = str(v).strip() if isinstance(v, str) else ""
    return s if re.fullmatch(r"[A-Z]{1,3}", s) else None


def _tab_key(name: Any) -> str:
    return str(name or "").strip().strip("'").strip().lower()


def _first_tab(target: Any) -> str:
    default = getattr(target, "default", None)
    if isinstance(default, str):
        return default
    fn = getattr(target, "_default", None)
    if callable(fn):
        try:
            return str(fn())
        except Exception:
            return ""
    return ""


class Places:
    """Each file's places through one pass of edits. ``reset`` when a fresh outline is shown."""

    def __init__(self) -> None:
        self.axes: dict[tuple[Any, ...], Axis] = {}

    def reset(self) -> None:
        self.axes.clear()

    def axis(self, *key: Any) -> Axis:
        return self.axes.setdefault(key, Axis())

    # ------------------------------------------------------------------ counting
    @staticmethod
    async def count(target: Any) -> int | None:
        """How many paragraphs a doc has now, or slides a deck has; None when it can't say."""
        kind = getattr(target, "kind", "")
        try:
            if kind == "docx":
                return len(target.doc.paragraphs)
            if kind == "gdoc":
                if getattr(target, "stale", False):
                    await target.load()
                return len(target._blocks())
            if kind == "pptx":
                return len(target.prs.slides)
            if kind == "gslides":
                if getattr(target, "stale", False):
                    await target.load()
                return len(target.slides)
        except Exception:
            return None
        return None

    # ------------------------------------------------------------------ before an edit
    def place(self, index: int, target: Any, op: dict[str, Any]) -> dict[str, Any]:
        """The edit with its outline numbers turned into where those things are now."""
        kind = getattr(target, "kind", "")
        name = str(op.get("op") or "")
        out = dict(op)
        if kind in DOCS:
            self._place_paragraphs(index, target, name, op, out)
        if (kind in DOCS or kind == "docx_live") and name in _TABLE_OPS:
            self._place_table(index, name, op, out)
        if kind in SHEETS:
            self._place_sheet(index, target, name, op, out)
        if kind in DECKS:
            self._place_slides(index, name, op, out)
        return out

    def _place_paragraphs(self, index: int, target: Any, name: str, op: dict, out: dict) -> None:
        ax = self.axes.get((index, "para"))
        if ax is None or (not ax.moved and not ax.lost):
            return
        if ax.lost:
            seen = getattr(target, "seen", None)
            if getattr(target, "kind", "") == "gdoc" and seen is not None:
                from pyxi.agents.ledger import renumber

                out.update(renumber(op, seen, target._texts()))  # by the words, as before
            return
        for k in _DOC_ITEM_KEYS:  # a spacing edit's "after" is points, and isn't among these
            n = _int(op.get(k)) if k in op else None
            if n is not None and n >= 0:
                out[k] = ax.item(n, f"Paragraph {n}")
        if name in _DOC_ADDS and "after" in op:
            a = self._doc_after(op.get("after"))
            if a is not None and a < _END:
                s = ax.slot(a)
                out["after"] = "start" if s < 0 else s

    @staticmethod
    def _doc_after(v: Any) -> int | None:
        if v is None or v == "" or str(v).strip().lower() == "end":
            return _END
        if str(v).strip().lower() in ("start", "top", "-1", "before"):
            return _TOP
        return _int(v)

    def _place_table(self, index: int, name: str, op: dict, out: dict) -> None:
        table = _int(op.get("table")) or 1
        rows = self.axes.get((index, "trow", table))
        cols = self.axes.get((index, "tcol", table))
        live_rows = rows is not None and rows.moved and not rows.lost
        live_cols = cols is not None and cols.moved and not cols.lost
        if not (live_rows or live_cols):
            return
        if live_rows:
            if name == "add_table_row" and op.get("after") not in (None, ""):
                a = _int(op.get("after"))
                if a is not None:
                    out["after"] = rows.slot(a - 1) + 1
            elif "row" in op and (n := _int(op["row"])) is not None and n >= 1:
                out["row"] = rows.item(n - 1, f"Row {n} of table {table}") + 1
            if isinstance(op.get("rows"), list) and name == "delete_table_row":
                out["rows"] = [
                    rows.item(n - 1, f"Row {n} of table {table}") + 1 if (n := _int(v)) else v
                    for v in op["rows"]
                ]
        if live_cols:
            if name == "add_table_column" and (c := _letters_only(op.get("after"))):
                out["after"] = _letters(cols.slot(_col(c) - 1) + 1) or "0"
            elif name == "delete_table_column" and (c := _letters_only(op.get("column"))):
                out["column"] = _letters(cols.item(_col(c) - 1, f"Column {c} of table {table}") + 1)
        tr = rows if live_rows else None
        tc = cols if live_cols else None
        for k in ("range", "start"):
            if isinstance(op.get(k), str):
                out[k] = self._cells(op[k], lambda _t: (tr, tc))
        if isinstance(op.get("cells"), dict):
            out["cells"] = {self._cells(str(k), lambda _t: (tr, tc)): v for k, v in op["cells"].items()}

    def _place_sheet(self, index: int, target: Any, name: str, op: dict, out: dict) -> None:
        if not any(k[0] == index and k[1] in ("row", "col") for k in self.axes):
            return
        here = _tab_key(op.get("sheet")) or _tab_key(_first_tab(target))
        first = _tab_key(_first_tab(target))

        def axes(tab: str | None) -> tuple[Axis | None, Axis | None]:
            key = _tab_key(tab) if tab else here
            key = key or first
            r = self.axes.get((index, "row", key))
            c = self.axes.get((index, "col", key))
            return (
                r if r is not None and r.moved and not r.lost else None,
                c if c is not None and c.moved and not c.lost else None,
            )

        rows, cols = axes(None)
        if name == "insert_rows" and rows and (a := _int(op.get("at"))):
            out["at"] = rows.slot(a - 2) + 2
        elif name == "insert_columns" and cols and (c := _letters_only(op.get("at"))):
            out["at"] = _letters(cols.slot(_col(c) - 2) + 2)
        elif name == "delete_rows" and rows:
            for k in ("from", "to"):
                if (n := _int(op.get(k))) is not None and n >= 1:
                    out[k] = rows.item(n - 1, f"Row {n}") + 1
        elif name == "delete_columns" and cols:
            for k in ("from", "to"):
                if c := _letters_only(op.get(k)):
                    out[k] = _letters(cols.item(_col(c) - 1, f"Column {c}") + 1)
        else:
            for k in _CELL_KEYS:
                if isinstance(op.get(k), str) and not op[k].startswith("="):
                    out[k] = self._cells(op[k], axes)
            if isinstance(op.get("cells"), dict):
                out["cells"] = {self._cells(str(k), axes): v for k, v in op["cells"].items()}
            if name == "resize":
                if rows and isinstance(op.get("rows"), str):
                    out["rows"] = self._span(op["rows"], rows, digits=True)
                if cols and isinstance(op.get("columns"), str):
                    out["columns"] = self._span(op["columns"], cols, digits=False)

    @staticmethod
    def _span(text: str, ax: Axis, digits: bool) -> str:
        """"5:7" (rows) or "C:D" (columns): each end where it is now."""
        parts = text.split(":")
        if len(parts) not in (1, 2):
            return text
        out = []
        for i, p in enumerate(parts):
            p = p.strip()
            if digits and p.isdigit():
                out.append(str(ax.edge(int(p) - 1, end=i == 1 and len(parts) == 2) + 1))
            elif not digits and re.fullmatch(r"[A-Z]{1,3}", p):
                out.append(_letters(ax.edge(_col(p) - 1, end=i == 1 and len(parts) == 2) + 1))
            else:
                return text
        return ":".join(out)

    @staticmethod
    def _cells(text: str, axes: Callable[[str | None], tuple[Axis | None, Axis | None]]) -> str:
        """Every A1 address in a range or cell (a tab named in it counts), where it is now. The
        start of a range that was taken away is the next one still there, its end the last."""
        tab: str | None = None
        body = text
        if "!" in text:
            tab, body = text.rsplit("!", 1)
        rows, cols = axes(tab)
        if rows is None and cols is None:
            return text
        whole = re.fullmatch(r"\s*(\d+)\s*:\s*(\d+)\s*", body)
        if whole and rows:
            a, b = int(whole.group(1)), int(whole.group(2))
            body = f"{rows.edge(a - 1, False) + 1}:{rows.edge(b - 1, True) + 1}"
            return f"{tab}!{body}" if tab is not None else body
        ends = list(_A1.finditer(body))
        span = len(ends) == 2 and ":" in body[ends[0].end() : ends[1].start()]

        def moved(m: re.Match[str]) -> str:
            last = span and m.start() == ends[1].start()
            c_d, letters, r_d, digits = m.group(1), m.group(2), m.group(3), m.group(4)
            r, c = int(digits), _col(letters)
            if rows:
                r = (rows.edge(r - 1, last) if span else rows.item(r - 1, f"Row {r}")) + 1
            if cols:
                c = (cols.edge(c - 1, last) if span else cols.item(c - 1, f"Column {letters}")) + 1
            return f"{c_d}{_letters(c)}{r_d}{r}"

        body = _A1.sub(moved, body)
        return f"{tab}!{body}" if tab is not None else body

    def _place_slides(self, index: int, name: str, op: dict, out: dict) -> None:
        ax = self.axes.get((index, "slide"))
        if str(op.get("slide") or "").strip().lower() in ("new", "last added", "added"):
            if ax is None or ax.fresh is None:
                raise LedgerError('"new" is the slide an edit before this one added, and none has.')
            out["slide"] = ax.fresh + 1
            return
        if ax is None or not ax.moved or ax.lost:
            return
        if name == "add_slide" and op.get("after") not in (None, ""):
            a = _int(op.get("after"))
            if a is not None:
                out["after"] = ax.slot(a - 1) + 1
        if (n := _int(op.get("slide"))) is not None and n >= 1:
            out["slide"] = ax.item(n - 1, f"Slide {n}") + 1

    # ------------------------------------------------------------------ after an edit
    def noted(
        self,
        index: int,
        target: Any,
        op: dict[str, Any],
        before: int | None,
        after: int | None,
    ) -> None:
        """What an edit that went in did to the places after it. ``op`` is in the outline's
        numbers; ``before`` and ``after`` are the paragraph or slide count around it."""
        kind = getattr(target, "kind", "")
        name = str(op.get("op") or "")
        grew = None if before is None or after is None else after - before
        if kind in DOCS:
            ax = self.axis(index, "para")
            if name in _DOC_ADDS:
                a = self._doc_after(op.get("after"))
                if grew is None or grew < 0 or a is None:
                    ax.lost = ax.lost or grew != 0
                elif a < _END:
                    ax.added(a, grew)
            elif name == "delete_paragraph" and (n := _int(op.get("i"))) is not None and grew == -1:
                ax.took(n)
            elif grew:  # a paragraph came or went somewhere no number says
                ax.lost = True
            if name in ("add_table", "delete_table"):
                for key in [k for k in self.axes if k[0] == index and k[1] in ("trow", "tcol")]:
                    self.axes[key].lost = True  # the tables' numbers moved
        if (kind in DOCS or kind == "docx_live") and name in _TABLE_OPS:
            table = _int(op.get("table")) or 1
            if name == "add_table_row":
                n = _int(op.get("count")) or 1
                a = _int(op.get("after"))
                self.axis(index, "trow", table).added(_END if a is None else a - 1, max(1, n))
            elif name == "delete_table_row":
                ax = self.axis(index, "trow", table)
                many = op.get("rows") if isinstance(op.get("rows"), list) else [op.get("row")]
                for v in many:
                    if (n := _int(v)) is not None and n >= 1:
                        ax.took(n - 1)
            elif name == "add_table_column":
                c = _letters_only(op.get("after"))
                a = _col(c) - 1 if c else (_TOP if str(op.get("after")) == "0" else _END)
                self.axis(index, "tcol", table).added(a, 1)
            elif name == "delete_table_column" and (c := _letters_only(op.get("column"))):
                self.axis(index, "tcol", table).took(_col(c) - 1)
        if kind in SHEETS:
            tab = _tab_key(op.get("sheet")) or _tab_key(_first_tab(target))
            n = max(1, _int(op.get("count")) or 1)
            if name == "insert_rows" and (a := _int(op.get("at"))):
                self.axis(index, "row", tab).added(a - 2, n)
            elif name == "insert_columns" and (c := _letters_only(op.get("at"))):
                self.axis(index, "col", tab).added(_col(c) - 2, n)
            elif name in ("delete_rows", "delete_columns"):
                rows = name == "delete_rows"
                f, t = op.get("from"), op.get("to") or op.get("from")
                lo = _int(f) if rows else (_col(c) if (c := _letters_only(f)) else None)
                hi = _int(t) if rows else (_col(c) if (c := _letters_only(t)) else None)
                ax = self.axis(index, "row" if rows else "col", tab)
                if lo is None or hi is None:
                    ax.lost = True
                else:
                    for k in range(min(lo, hi), max(lo, hi) + 1):
                        ax.took(k - 1)
            elif name in ("sort", "remove_duplicates", "clean_table"):
                ax = self.axis(index, "row", tab)
                gone = getattr(target, "rows_gone", None) if name != "sort" else None
                if gone is not None and not ax.moved and not ax.lost:
                    # Which rows went is known, so what is said of the ones after them is still
                    # about them. Live, 25 December: a cleaned export had one customer's date and
                    # amount put on another's line, two rows further up.
                    for n in gone:
                        ax.took(n - 1)
                else:
                    ax.lost = ax.shuffled = True  # rows took new places
                if gone is not None:
                    target.rows_gone = None
        if kind in DECKS:
            ax = self.axis(index, "slide")
            if name == "add_slide":
                a = _int(op.get("after"))
                ax.added(_END if a is None else a - 1, 1, now=after)
            elif name == "duplicate_slide" and (n := _int(op.get("slide"))):
                ax.added(n - 1, 1)
            elif name == "delete_slide" and (n := _int(op.get("slide"))):
                ax.took(n - 1)
            elif name == "move_slide":
                ax.lost = True
