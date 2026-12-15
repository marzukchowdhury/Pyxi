"""What every Ledger target shares: its error, colours, and spreadsheet addresses."""

from __future__ import annotations

import re
from typing import Any


class LedgerError(ValueError):
    """An edit that can't be applied; its message is written for the user."""


_COLORS = {
    "red": "#D93025",
    "blue": "#1A73E8",
    "green": "#188038",
    "orange": "#E8710A",
    "purple": "#8E24AA",
    "black": "#000000",
    "gray": "#5F6368",
    "grey": "#5F6368",
    "yellow": "#FBBC04",
    "white": "#FFFFFF",
    "pink": "#E91E63",
    "teal": "#00897B",
    "navy": "#1A237E",
    "brown": "#795548",
    "light blue": "#CFE2F3",
    "light green": "#D9EAD3",
    "light yellow": "#FFF2CC",
    "light red": "#F4CCCC",
    "light gray": "#EFEFEF",
    "light grey": "#EFEFEF",
}


def hex_color(color: Any) -> str | None:
    """'#1A73E8', '1a73e8', 'red', 'light blue' -> 'RRGGBB' (upper case), or None."""
    c = _COLORS.get(str(color or "").strip().lower(), str(color or "").strip())
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", c)
    return m.group(1).upper() if m else None


def rgb(color: Any) -> tuple[float, float, float] | None:
    """'#1A73E8', 'red', 'blue' -> 0-1 floats."""
    h = hex_color(color)
    if h is None:
        return None
    return tuple(int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]


def rgb_json(color: Any, what: str = "color") -> dict[str, float]:
    """Google's {"red": .., "green": .., "blue": ..}, or a plain error for a colour it can't read."""
    c = rgb(color)
    if c is None:
        raise LedgerError(
            f"I can't read the {what} {color!r}: use a name like red or a code like #1A73E8."
        )
    return {"red": c[0], "green": c[1], "blue": c[2]}


def col_number(letters: str) -> int:
    """'A' -> 1, 'AB' -> 28."""
    n = 0
    for ch in letters.upper():
        n = n * 26 + (ord(ch) - 64)
    return n


def col_letter(n: int) -> str:
    """1 -> 'A', 28 -> 'AB'."""
    out = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out = chr(65 + rem) + out
    return out


_A1 = re.compile(r"^\$?([A-Za-z]{0,3})\$?(\d*)(?::\$?([A-Za-z]{0,3})\$?(\d*))?$")


def a1_bounds(a1: str) -> tuple[int | None, int | None, int | None, int | None]:
    """'B2:D9' -> (2, 2, 4, 9) as (first column, first row, last column, last row), 1-based.
    Open ends are None: 'A:C' is (1, None, 3, None), '2:5' is (None, 2, None, 5), 'B2' is one cell."""
    m = _A1.match(str(a1).strip())
    if not m or not (m.group(1) or m.group(2)):
        raise LedgerError(f"{a1!r} isn't a cell range like A1:D5.")
    c1 = col_number(m.group(1)) if m.group(1) else None
    r1 = int(m.group(2)) if m.group(2) else None
    if m.group(3) is None and m.group(4) is None:
        return c1, r1, c1, r1
    c2 = col_number(m.group(3)) if m.group(3) else None
    r2 = int(m.group(4)) if m.group(4) else None
    return c1, r1, c2, r2


def a1_grid(a1: str, sheet_id: int) -> dict[str, Any]:
    """A Google Sheets GridRange (0-based, end exclusive) for an A1 range; open ends are left out."""
    c1, r1, c2, r2 = a1_bounds(a1)
    grid: dict[str, Any] = {"sheetId": sheet_id}
    if r1 is not None:
        grid["startRowIndex"] = r1 - 1
    if r2 is not None:
        grid["endRowIndex"] = r2
    if c1 is not None:
        grid["startColumnIndex"] = c1 - 1
    if c2 is not None:
        grid["endColumnIndex"] = c2
    return grid


def a1_tab(title: Any) -> str:
    """A tab's name the way a range needs it: in single quotes, an apostrophe in it doubled
    ('Mom''s budget'), or Google can't read the range."""
    return "'" + str(title).replace("'", "''") + "'"


def split_tab(a1: Any) -> tuple[str | None, str]:
    """'Summary'!A1:B4 -> ("Summary", "A1:B4"); a range with no tab -> (None, "A1:B4")."""
    raw = str(a1 or "").strip()
    if "!" not in raw:
        return None, raw
    tab, rest = raw.rsplit("!", 1)
    tab = tab.strip()
    if len(tab) >= 2 and tab[0] == tab[-1] == "'":
        tab = tab[1:-1].replace("''", "'")
    return tab, rest.strip()


def cell_rc(ref: Any) -> tuple[int, int]:
    """'B3' -> (row 3, column 2), 1-based: a cell in a table."""
    c1, r1, c2, r2 = a1_bounds(str(ref))
    if c1 is None or r1 is None or (c1, r1) != (c2, r2):
        raise LedgerError(f"{ref!r} isn't a cell like B3.")
    return r1, c1


_CELL = r"\$?[A-Za-z]{1,3}\$?[1-9]\d{0,6}"
_CELL_LIKE = re.compile(rf"{_CELL}(?::{_CELL})?")


def cell_like(name: Any) -> bool:
    """Does this read as a cell or a block of cells (H1, $H$1, H1:J9, 'Sheet1'!H1) and not as
    a tab's name? Live, a pivot asked for "beside the data, for example starting at column H"
    came with the destination "H1", and a tab called H1 was made for it."""
    return bool(_CELL_LIKE.fullmatch(split_tab(name)[1]))


def not_a_tab(name: Any, what: str = "tab") -> str:
    """What an edit is told when the new tab it asked for is named like a cell."""
    return (
        f"{str(name)!r} reads as a cell, not a {what}'s name, so no {what} was made. To put "
        'something at that cell, name the cell in the edit that makes it ("at", or its range). '
        f"If they did ask for a {what} called {name}, send add_sheet again with "
        '"cell_like_name": true.'
    )


def asked_place(op: dict[str, Any], is_tab: Any) -> tuple[str, str | None, tuple[int, int] | None, str]:
    """Where a pivot's edit wants it, as (the tab of its own it names or "", the tab a cell
    was named on or None, that cell as (row, column) or None, the "target" that turned out to
    be a cell or ""). "at" is a cell. "target" is a tab's name, unless no tab is called that
    and it reads as a cell ("H1", "Sheet1!H1", "H1:J9"): then it is the cell."""
    target = str(op.get("target") or "").strip()
    on, spot, was_cell = None, None, ""
    if op.get("at"):
        on, raw = split_tab(op["at"])
        spot = top_left(raw)
    if target and not is_tab(target) and cell_like(target):
        tab, raw = split_tab(target)
        if spot is None:
            on, spot = tab, top_left(raw)
        target, was_cell = "", cell_name(*top_left(raw))
    return target, on, spot, was_cell


def cell_name(r: int, c: int) -> str:
    """(row 1, column 8) -> 'H1'."""
    return f"{col_letter(c)}{r}"


def top_left(a1: Any) -> tuple[int, int]:
    """'H1' or 'H1:J9' -> (row 1, column 8), 1-based: the cell a thing placed there starts at."""
    c1, r1, _, _ = a1_bounds(str(a1).replace("$", ""))
    if c1 is None or r1 is None:
        raise LedgerError(f"{a1!r} isn't a cell like H1.")
    return r1, c1


# A Google Sheet's column and row as they come (pixels), and the chart Google draws when no
# size is given. An Excel column is narrower, but the same few rows weigh about one column.
COL_PX, ROW_PX = 100, 21
CHART_PX = (600, 371)


def px_cells(width: float, height: float, off_x: float = 0, off_y: float = 0) -> tuple[int, int]:
    """How many (rows, columns) a thing this many pixels big covers from its corner cell."""
    return max(1, -int(-(off_y + height) // ROW_PX)), max(1, -int(-(off_x + width) // COL_PX))


class Taken:
    """What is on a sheet already, as boxes of cells (first row, first column, last row, last
    column, 1-based): the filled cells, a pivot's cells, each chart at its real size. A new
    thing goes where it was asked for when that is clear of all of them, and otherwise to the
    nearest place that is: right of everything or below everything, one blank column or row
    between. Live, a chart was asked for at the very cell a pivot made a minute earlier
    started at, and was drawn on top of it."""

    def __init__(self) -> None:
        self.boxes: list[tuple[int, int, int, int]] = []

    def add(self, r1: int, c1: int, r2: int, c2: int) -> None:
        self.boxes.append((r1, c1, max(r1, r2), max(c1, c2)))

    def add_rows(self, rows: list[list[Any]], r0: int = 1, c0: int = 1) -> None:
        """The filled cells of a grid, each run of them along a row as one box."""
        for i, row in enumerate(rows):
            start = None
            for j, v in enumerate([*row, None]):
                if v not in (None, ""):
                    start = j if start is None else start
                elif start is not None:
                    self.boxes.append((r0 + i, c0 + start, r0 + i, c0 + j - 1))
                    start = None

    def hit(self, r1: int, c1: int, r2: int, c2: int) -> tuple[int, int, int, int] | None:
        """The first thing a box of cells would land on, or None when it is clear."""
        for b in self.boxes:
            if b[0] <= r2 and r1 <= b[2] and b[1] <= c2 and c1 <= b[3]:
                return b
        return None

    def place(self, r: int, c: int, rows: int, cols: int, *, asked: bool = True) -> tuple[int, int]:
        """Where a thing ``rows`` by ``cols`` goes that was meant for (r, c). A place they
        asked for gives way to whichever free one is nearer; the usual place, beside the
        data, gives way to the right, so the thing stays level with the header row."""
        if self.hit(r, c, r + rows - 1, c + cols - 1) is None:
            return r, c
        right = max(b[3] for b in self.boxes) + 2
        below = max(b[2] for b in self.boxes) + 2
        if not asked or (right - c) * COL_PX <= (below - r) * ROW_PX:
            return r, right
        return below, c


def table_cells(op: dict[str, Any]) -> dict[tuple[int, int], str]:
    """The cells an edit names, as {(row, column): text}, 1-based. Either "cells" ({"A1": ".."}),
    "row" (a row number) with "values", "column" with "values", or "rows" (a block from "start")."""
    out: dict[tuple[int, int], str] = {}
    for ref, v in (op.get("cells") or {}).items():
        out[cell_rc(ref)] = "" if v is None else str(v)
    values = op.get("values")
    if isinstance(values, list) and op.get("row") is not None:
        r = int(op["row"])
        for c, v in enumerate(values, 1):
            out[(r, c)] = "" if v is None else str(v)
    elif isinstance(values, list) and op.get("column") is not None:
        col = op["column"]
        c = int(col) if str(col).isdigit() else col_number(str(col))
        for r, v in enumerate(values, int(op.get("from_row") or 1)):
            out[(r, c)] = "" if v is None else str(v)
    if isinstance(op.get("rows"), list):
        r0, c0 = cell_rc(op.get("start") or "A1")
        for dr, row in enumerate(op["rows"]):
            for dc, v in enumerate(row if isinstance(row, list) else [row]):
                out[(r0 + dr, c0 + dc)] = "" if v is None else str(v)
    if not out:
        raise LedgerError('Which cells? Give "cells" ({"A1": ".."}), or "row" with "values".')
    return out
