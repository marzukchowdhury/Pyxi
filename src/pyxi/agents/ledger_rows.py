"""A new row in the middle of a sheet: its cells, its look, and the totals that count it.

Live, 25 December: "add a phone bill of 65 dollars" to a budget whose lines end at row 13 and
whose total is row 14. The plan was "insert a row at 14", then "Phone, 65" in row 14 and the
new total in row 15: numbers read off the sheet as it would be by then. Every number in an edit
list is taken as the outline's (ledger_places.py), so they went to 15 and 16, over the total
and over what was left. Two things keep that from happening:

- ``insert_rows`` carries what the new rows hold ("rows"), and ``fill`` puts it there, gives the
  rows the look of the lines beside them, and has every total, chart and colour rule that ended
  at the line above (or began at the line below) take the new ones in.
- ``settle`` reads a list that still puts the new row's cells in an edit of their own, and works
  out which way its numbers were counted, by what is in the cells they would land on."""

from __future__ import annotations

import re
from collections.abc import Callable
from copy import copy
from typing import Any

from pyxi.agents.ledger_common import LedgerError, cell_rc, col_letter

Cells = dict[tuple[int, int], Any]

_MOST = 200  # rows of cells one insert may carry
_REF = re.compile(r"\$?[A-Z]{1,3}\$?\d{1,7}")
_ADDS_UP = re.compile(r"(?i)\b(?:SUM|SUBTOTAL|AVERAGE|COUNTA?|MIN|MAX|AGGREGATE)\s*\(")
_MOVES = {"insert_rows", "delete_rows", "sort", "remove_duplicates", "clean_table"}


def _number(v: Any) -> int | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    s = str(v if v is not None else "").strip()
    return int(s) if re.fullmatch(r"\d+", s) else None


def _formula(v: Any) -> bool:
    return isinstance(v, str) and v.startswith("=")


def _empty(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


# ------------------------------------------------------------------ what a sheet holds now
async def cells_of(target: Any, sheet: Any) -> Cells:
    """What is typed in a tab's cells (a formula as its formula), 1-based."""
    kind = getattr(target, "kind", "")
    if kind == "xlsx":
        ws = target.sheet(sheet)
        return {at: c.value for at, c in list(ws._cells.items()) if not _empty(c.value)}
    if kind == "gsheet":
        title = target._title(sheet) if sheet else target._default()
        if not title:
            raise LedgerError(f"There's no sheet called {sheet!r}.")
        await target._fresh([title])
        rows = target.grids.get(title, [])
        return {
            (r, c): v
            for r, row in enumerate(rows, 1)
            for c, v in enumerate(row, 1)
            if not _empty(v)
        }
    if kind == "xlsx_live":
        from pyxi.agents.ledger_live import Grid

        def read() -> Cells:
            grid = Grid(target.sheet(sheet))
            return {
                (r, c): grid.formula(r, c)
                for r in range(1, grid.last + 1)
                for c in range(1, grid.width + 1)
                if grid.filled(r, c)
            }

        return await target._run(read)
    return {}


def _tab(target: Any, op: dict[str, Any]) -> str:
    from pyxi.agents.ledger_places import _first_tab, _tab_key

    return _tab_key(op.get("sheet")) or _tab_key(_first_tab(target))


# ------------------------------------------------------------------ which way it counted
def _shape(v: Any) -> str:
    """A formula without its addresses, to know a total again after it has moved."""
    return re.sub(r"\s+", "", _REF.sub("#", str(v).upper()))


def _same(new: Any, old: Any) -> bool:
    if _empty(new) or _empty(old):
        return False
    if _formula(new) or _formula(old):
        return _formula(new) and _formula(old) and _shape(new) == _shape(old)
    if isinstance(new, str) and isinstance(old, str):
        return new.strip().lower() == old.strip().lower()
    return False


def _words(v: Any) -> set[str]:
    return set(re.findall(r"[^\W\d_]{3,}", str(v).lower())) if isinstance(v, str) else set()


def _for_the_new(written: dict[tuple[int, int], Any], was: Cells, at: int, count: int) -> bool:
    """Are these cells, in the rows an insert opened, the new rows' own? Yes when they would
    otherwise take the place of a line that was there: its name, or more than one of its cells.
    One cell that isn't the line's name, or a name put a little differently, is that line's."""
    mine = {rc: v for rc, v in written.items() if at <= rc[0] < at + count and not _empty(v)}
    if not mine:
        return False
    for r in sorted({r for r, _ in mine}):
        here = {c: v for (rr, c), v in mine.items() if rr == r}
        old = {c: v for (rr, c), v in was.items() if rr == r}
        if all(_same(v, old.get(c)) for c, v in here.items()):
            continue
        name = min(old) if old else None
        if len(here) == 1 and name is not None:
            (c, v), = here.items()
            if c != name or _words(v) & _words(old[name]):
                continue
        return True
    return False


def _counted_on(later: list[dict[tuple[int, int], Any]], was: Cells, at: int, count: int) -> int:
    """Do the numbers past an insert count the new rows (above 0) or not (below 0)? Told by
    where a rewritten total or heading was before: its own line, or the line ``count`` up.

    Live, 25 December: "Total going out" was written again where it now was, beside a share of
    income that reads the same on every line. Those shares said "not counted", it came out even,
    and the total went over "Left over" ($2,215 left of $3,200, with $2,215 spent)."""
    score = 0
    for cells in later:
        for (r, c), v in cells.items():
            if r < at or _empty(v):
                continue
            stays, moved = _same(v, was.get((r, c))), r - count >= at and _same(v, was.get((r - count, c)))
            if stays and _same(was.get((r, c)), was.get((r - 1, c))):
                stays = False  # every line of this column reads like that: it tells nothing
                moved = False
            up = was.get((r - count, c)) if r - count >= at else None
            if _formula(v) and _formula(up) and _formula(was.get((r, c))) and not _same(v, was.get((r, c))):
                # Word for word what the total ``count`` up becomes once the new rows are in it.
                grown = stretch_formula(str(up), "", "", at, count, {c}, True, False)
                moved = 3 if _plain(grown) == _plain(v) else moved
            score += int(moved) - int(stays)
    return score


def _cells(op: dict[str, Any]) -> dict[tuple[int, int], Any] | None:
    cells = op.get("cells")
    if op.get("op") != "set_cells" or not isinstance(cells, dict):
        return None
    try:
        return {cell_rc(ref): v for ref, v in cells.items()}
    except LedgerError:
        return None


async def settle(
    edits: list[dict[str, Any]], targets: list[Any]
) -> tuple[list[dict[str, Any]], set[tuple[int, str]]]:
    """The edits with each new row's cells inside the insert that makes it, and the tabs
    (file, name) whose later numbers count the new rows already, to be used as they come."""
    out = [dict(e) for e in edits]
    as_they_come: set[tuple[int, str]] = set()
    known: dict[tuple[int, str], Cells] = {}
    for i, e in enumerate(out):
        if e.get("op") != "insert_rows":
            continue
        try:
            index = int(e.get("file") or 0)
            target = targets[index]
        except (ValueError, IndexError):
            continue
        at, count = _number(e.get("at")), max(1, _number(e.get("count")) or 1)
        if at is None or at < 1 or getattr(target, "kind", "") not in ("xlsx", "gsheet", "xlsx_live"):
            continue
        tab = _tab(target, e)
        rows = e.get("rows")
        given = isinstance(rows, list) and bool(rows)
        if given:
            count = max(count, len(rows)) if isinstance(rows[0], list) else count
        later: list[tuple[int, dict[tuple[int, int], Any]]] = []
        for j in range(i + 1, len(out)):
            o = out[j]
            if str(o.get("file") or 0) != str(index) or _tab(target, o) != tab:
                continue
            if o.get("op") in _MOVES:
                break  # past this the numbers may mean something else again
            if (cells := _cells(o)) is not None:
                later.append((j, cells))
        if not any(r >= at for _, cells in later for r, _ in cells):
            continue
        key = (index, tab)
        if key not in known:
            try:
                known[key] = await cells_of(target, e.get("sheet"))
            except Exception:
                known[key] = {}  # it can't be read: the numbers stay the outline's
                continue
        was = known[key]
        if not was:
            continue
        counting = key in as_they_come
        mine = False
        if not given:
            every = {rc: v for _, cells in later for rc, v in cells.items()}
            mine = counting or _for_the_new(every, was, at, count)
        if mine:
            new: list[list[Any]] = [[] for _ in range(count)]
            for j, _written in later:
                keep = {}
                for ref, v in out[j]["cells"].items():
                    r, c = cell_rc(ref)
                    if at <= r < at + count:
                        line = new[r - at]
                        line.extend([None] * (c - len(line)))
                        line[c - 1] = v
                    else:
                        keep[ref] = v
                out[j]["cells"] = keep
            if any(new):
                e["rows"], e["count"] = new, count
        if counting:
            continue
        if given and not mine:
            _its_own(e, [out[j]["cells"] for j, _ in later], was, at, count)
        rest = [
            {rc: v for rc, v in cells.items() if not (mine and at <= rc[0] < at + count)}
            for _, cells in later
        ]
        score = _counted_on(rest, was, at, count)
        if score > 0 or (mine and score == 0):
            as_they_come.add(key)
        else:
            for j, _written in later:  # what a line already says, said again: it moves by itself
                out[j]["cells"] = {
                    ref: v
                    for ref, v in out[j]["cells"].items()
                    if cell_rc(ref)[0] < at or not _formula(v) or _plain(v) != _plain(was.get(cell_rc(ref)))
                }
    return [e for e in out if not (e.get("op") == "set_cells" and e.get("cells") == {})], as_they_come


def _its_own(e: dict[str, Any], later: list[dict[str, Any]], was: Cells, at: int, count: int) -> None:
    """A new row given with some of its cells, and one it was left without written after it in
    the very words of the line that stood there: the new row's own. Live, 25 December: the phone
    bill's share of income went on "Savings", and the phone bill had none."""
    try:
        rows = [list(r) for r in given_rows(e)]
    except LedgerError:
        return  # said when the insert itself is done
    if len(rows) != count:
        return
    took = False
    for cells in later:
        for ref in list(cells):
            r, c = cell_rc(ref)
            v = cells[ref]
            if not at <= r < at + count or not _formula(v) or _plain(v) != _plain(was.get((r, c))):
                continue
            line = rows[r - at]
            line.extend([None] * (c - len(line)))
            if _empty(line[c - 1]):
                line[c - 1], took = v, True
                del cells[ref]
    if took:
        e["rows"] = rows


_ROWED = re.compile(r"(?<![A-Za-z0-9_.!'$])(\$?[A-Z]{1,3})(\$?)(\d{1,7})(?![\d(A-Za-z_])")


def _along(formula: Any, row: int, to: int) -> str:
    """A formula that works only on its own line (and on fixed cells), written for another line;
    "" for one that looks at other lines, or at another sheet."""
    text = str(formula)
    if not _formula(formula) or "!" in text or '"' in text or ":" in text:
        return ""
    own = [m for m in _ROWED.finditer(text) if not m.group(2)]
    if not own or any(int(m.group(3)) != row for m in own):
        return ""
    return _ROWED.sub(lambda m: m.group(0) if m.group(2) else f"{m.group(1)}{to}", text)


def _like_its_lines(rows: list[list[Any]], before: Cells, at: int) -> Cells:
    """A new row left without a column that two lines in a row beside it both work out the same
    way gets that formula, as a spreadsheet does by itself. Live, 25 December: a phone bill with
    no share of income, among lines that all had theirs."""
    out: Cells = {}
    for c in {c for r, c in before if at - 2 <= r <= at + 1}:
        for a, b in ((at - 2, at - 1), (at - 1, at), (at, at + 1)):
            one = _along(before.get((a, c)), a, a)
            if not one or _plain(_along(before.get((b, c)), b, a)) != _plain(one):
                continue
            for i, line in enumerate(rows):
                if sum(not _empty(v) for v in line) < 2:
                    continue  # a heading, or a gap
                if len(line) < c or _empty(line[c - 1]):
                    out[(at + i, c)] = _along(one, a, at + i)
            break
    return out


async def same_rows(op: dict[str, Any], target: Any, index: int, places: Any) -> None:
    """Refuses cells written by the outline's row numbers after a sort (or a removal nobody can
    follow) gave those numbers to other rows: what would be written over is another line's."""
    ax = places.axes.get((index, "row", _tab(target, op))) if places.axes else None
    if ax is None or not ax.shuffled or (cells := _cells(op)) is None:
        return
    now = await cells_of(target, op.get("sheet"))
    last = max((r for r, _ in now), default=0)
    wide = {c for _, c in now}
    for (r, c), v in cells.items():
        old = now.get((r, c))
        if (not _empty(old) and not _same(v, old) and v != old) or (r > last and c in wide):
            raise LedgerError(
                f"the rows are in new places after the edit before this one, so {col_letter(c)}{r} isn't the cell "
                "it was in the outline. Nothing was written: give the row it has in the file as it is now, if it is still needed"
            )


async def not_twice(placed: dict[str, Any], target: Any, index: int, places: Any) -> None:
    """After rows went in: refuses a total written over a different sum when the line beside it
    already holds that very total. It was meant for that line, and "Left over" would be lost."""
    ax = places.axes.get((index, "row", _tab(target, placed))) if places.axes else None
    if ax is None or not ax.moved or (cells := _cells(placed)) is None:
        return
    if not any(_formula(v) and _ADDS_UP.search(str(v)) for v in cells.values()):
        return
    now = await cells_of(target, placed.get("sheet"))
    for (r, c), v in cells.items():
        if not (_formula(v) and _ADDS_UP.search(str(v))) or not _formula(now.get((r, c))) or _same(v, now[(r, c)]):
            continue
        for beside in (r - 1, r + 1):
            held = cells.get((beside, c), now.get((beside, c)))
            if _formula(held) and _plain(held) == _plain(v):
                raise LedgerError(
                    f"{col_letter(c)}{beside} already has {v}, and {col_letter(c)}{r} is another line ({now[(r, c)]}). "
                    "Nothing was written: the rows added before this moved it. If that total is right, leave both alone"
                )


def _plain(formula: Any) -> str:
    return re.sub(r"[\s$]+", "", str(formula)).upper()


# ------------------------------------------------------------------ taking the new rows in
def _stretched(ref: str, at: int, count: int, cols: set[int], end: bool, start: bool) -> str:
    """One range, after ``count`` rows went in at ``at``: with them in it, when it ended just
    above them (``end``) or began just below (``start``) and covers a column they fill."""
    m = re.fullmatch(r"(\$?)([A-Z]{1,3})(\$?)(\d+):(\$?)([A-Z]{1,3})(\$?)(\d+)", ref)
    if not m:
        return ref
    c1, r1, c2, r2 = _col(m.group(2)), int(m.group(4)), _col(m.group(6)), int(m.group(8))
    if r2 <= r1 or not any(c1 <= c <= c2 for c in cols):
        return ref  # one row, or columns the new rows leave empty
    if end and r2 == at - 1:
        r2 = at + count - 1
    elif start and r1 == at + count:
        r1 = at
    else:
        return ref
    return f"{m.group(1)}{m.group(2)}{m.group(3)}{r1}:{m.group(5)}{m.group(6)}{m.group(7)}{r2}"


def _col(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n


def stretch_formula(
    formula: str, owner: str, tab: str, at: int, count: int, cols: set[int], end: bool, start: bool
) -> str:
    from openpyxl.formula.tokenizer import Token, Tokenizer

    try:
        tokens = Tokenizer(formula).items
    except Exception:
        return formula
    changed = False
    for t in tokens:
        if t.type != Token.OPERAND or t.subtype != Token.RANGE:
            continue
        prefix, bang, ref = t.value.rpartition("!")
        if (prefix.strip("'").replace("''", "'") if bang else owner).lower() != tab.lower():
            continue
        new = _stretched(ref, at, count, cols, end, start)
        if new != ref:
            t.value, changed = f"{prefix}{bang}{new}", True
    return "=" + "".join(t.value for t in tokens) if changed else formula


def _sides(cells: Cells, at: int, filled: Cells) -> tuple[bool, bool]:
    """Are rows about to go in at ``at`` more of the lines above, or of the lines below? By which is
    made like them: a number where they have a number. Neither, for a heading or a total."""
    if any(_formula(v) and _ADDS_UP.search(v) for v in filled.values()):
        return False, False  # a total of its own: counted again in the total under it
    numbers = {c for (_, c), v in filled.items() if isinstance(v, int | float) or _formula(v)}
    if not numbers:
        return False, False

    def like(r: int) -> bool:
        return any(
            isinstance(v := cells.get((r, c)), int | float) or (_formula(v) and not _ADDS_UP.search(v))
            or (isinstance(v, str) and re.fullmatch(r"\s*[-$€£]?[\d,]+(?:\.\d+)?\s*%?\s*", v) is not None)
            for c in numbers
        )

    above = like(at - 1)
    return above, not above and like(at)


def stretches(cells: Cells, owner: str, tab: str, at: int, count: int, filled: Cells, sides: tuple[bool, bool]) -> Cells:
    """The formulas on tab ``owner`` that should take in the rows just put into ``tab``, as
    they should read. ``cells`` is ``owner`` as it is now, with the rows in."""
    end, start = sides
    if not (end or start):
        return {}
    cols = {c for _, c in filled}
    out: Cells = {}
    here = owner.lower() == tab.lower()
    for (r, c), v in cells.items():
        if not _formula(v) or (here and (at <= r < at + count or (end and r == at - 1) or (start and r == at + count))):
            continue  # a running total on the next line is right as it is
        new = stretch_formula(v, owner, tab, at, count, cols, end, start)
        if new != v:
            out[(r, c)] = new
    return out


def given_rows(op: dict[str, Any]) -> list[list[Any]]:
    """What an insert says its new rows hold; one row may come without its outer list."""
    rows = op.get("rows")
    if rows in (None, "", []):
        return []
    if not isinstance(rows, list):
        raise LedgerError('insert_rows "rows" is a list of rows, each a list of cells from column A.')
    if not isinstance(rows[0], list):
        rows = [rows]
    if len(rows) > _MOST or not all(isinstance(r, list) for r in rows):
        raise LedgerError(f'insert_rows "rows" is a list of up to {_MOST} rows, each a list of cells.')
    return rows


def _look_like(ws: Any, at: int, count: int, beside: int) -> None:
    for c in range(1, ws.max_column + 1):
        src = ws.cell(beside, c)
        if src.has_style:
            for r in range(at, at + count):
                ws.cell(r, c)._style = copy(src._style)
    height = ws.row_dimensions[beside].height
    if height:
        for r in range(at, at + count):
            ws.row_dimensions[r].height = height


def _more_in_the_book(wb: Any, ws: Any, at: int, count: int, cols: set[int], sides: tuple[bool, bool]) -> None:
    """A local workbook's charts, colour rules, dropdowns, filter and tables take them in too."""
    from openpyxl.formatting.formatting import ConditionalFormattingList

    end, start = sides

    def ref(a1: Any) -> str:
        return " ".join(_stretched(p, at, count, cols, end, start) for p in str(a1).split())

    rules = ConditionalFormattingList()
    for cf in ws.conditional_formatting:
        for rule in cf.rules:
            rules.add(ref(cf.sqref), rule)
    ws.conditional_formatting = rules
    for dv in ws.data_validations.dataValidation:
        dv.sqref = ref(dv.sqref)
    if ws.auto_filter.ref:
        ws.auto_filter.ref = ref(ws.auto_filter.ref)
    for table in ws.tables.values():
        if not table.totalsRowCount:
            table.ref = ref(table.ref)
            if table.autoFilter is not None and table.autoFilter.ref:
                table.autoFilter.ref = ref(table.autoFilter.ref)
    for sheet in wb.worksheets:
        for chart in getattr(sheet, "_charts", []):
            for series in getattr(chart, "series", None) or []:
                for part in ("val", "cat", "xVal", "yVal", "bubbleSize"):
                    for kind in ("numRef", "strRef", "multiLvlStrRef"):
                        source = getattr(getattr(series, part, None), kind, None)
                        if source is None or not getattr(source, "f", None):
                            continue
                        new = stretch_formula("=" + source.f, sheet.title, ws.title, at, count, cols, end, start)[1:]
                        if new != source.f:
                            source.f = new
                            for cache in ("numCache", "strCache", "multiLvlStrCache"):
                                if getattr(source, cache, None) is not None:
                                    setattr(source, cache, None)  # the values as they were


def _plan(op: dict[str, Any], before: Cells) -> tuple[int, int, Cells, tuple[bool, bool], str]:
    """Where the rows go, how many, what is in them, what they are like, and their names."""
    rows = given_rows(op)
    at = _number(op.get("at"))
    if at is None or at < 1:
        raise LedgerError("insert_rows needs at (a row number).")
    count = max(len(rows), _number(op.get("count")) or 1)
    filled = {
        (at + i, c): v for i, row in enumerate(rows) for c, v in enumerate(row, 1) if not _empty(v)
    }
    if any(_sides(before, at, filled)):
        filled |= _like_its_lines(rows, before, at)
    names = [str(next((v for v in row if isinstance(v, str) and v.strip() and not _formula(v)), "")).strip() for row in rows]
    names = [n[:60] for n in names if n]
    what = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
    return at, count, filled, _sides(before, at, filled), what or (f"{count} rows" if count > 1 else "a row")


def _said(what: str, tab: str, counted: bool) -> str:
    return f"Added {what} on {tab}" + (", counted in the totals" if counted else "")


def fill_book(book: Any, op: dict[str, Any], insert: Callable[[dict[str, Any]], str], put: Callable[[Any, Any], Any]) -> str:
    """``fill`` for a local workbook (``ledger.Workbook``). ``put(ws, cell)`` finishes a cell
    that was just written (a date typed as text becomes one)."""
    ws = book.sheet(op.get("sheet"))
    before = {rc: c.value for rc, c in list(ws._cells.items()) if not _empty(c.value)}
    at, count, filled, sides, what = _plan(op, before)
    said = insert({k: v for k, v in op.items() if k != "rows"} | {"count": count})
    if not filled:
        return said
    if any(sides):
        _look_like(ws, at, count, at + count if sides[1] else at - 1)
    for (r, c), v in filled.items():
        put(ws, ws.cell(r, c, v))
    counted = False
    if any(sides):
        for sheet in book.wb.worksheets:
            now = {rc: c.value for rc, c in list(sheet._cells.items()) if _formula(c.value)}
            for (r, c), v in stretches(now, sheet.title, ws.title, at, count, filled, sides).items():
                sheet.cell(r, c).value = v
                counted = True
        _more_in_the_book(book.wb, ws, at, count, {c for _, c in filled}, sides)
    return _said(what, ws.title, counted)


async def fill(op: dict[str, Any], target: Any) -> str:
    """``insert_rows`` with what the rows hold, in a Google Sheet or the workbook open in
    Excel: the rows, their cells, and the totals on the same tab."""
    sheet = op.get("sheet")
    at, count, filled, sides, what = _plan(op, await cells_of(target, sheet))
    bare = {k: v for k, v in op.items() if k != "rows"} | {"count": count}
    if sides[1]:
        bare["like"] = "below"
    if getattr(target, "kind", "") == "gsheet":
        tab = (target._title(sheet) if sheet else target._default()) or ""
    else:
        tab = str(sheet or getattr(target, "default", ""))
    was = dict(getattr(target, "filled", None) or {})
    said = await target.apply(bare)
    if not filled:
        return said

    async def write(cells: Cells) -> None:
        named = {f"{col_letter(c)}{r}": v for (r, c), v in cells.items()}
        await target.apply({"op": "set_cells", **({"sheet": sheet} if sheet else {}), "cells": named})

    await write(filled)
    fixed = {}
    if any(sides):
        fixed = stretches(await cells_of(target, sheet), tab, tab, at, count, filled, sides)
        if fixed:
            await write(fixed)
    if isinstance(getattr(target, "filled", None), dict):
        # A line added to their own table is not a new table: it isn't laid out again.
        target.filled = {**was, tab: was.get(tab, 0) + 1}
    return _said(what, tab, bool(fixed))


__all__ = ["cells_of", "fill", "fill_book", "given_rows", "same_rows", "settle", "stretch_formula", "stretches"]
