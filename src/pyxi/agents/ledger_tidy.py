"""A table Ledger wrote into a Google Sheet, laid out the way a careful person would.

Live, 6 December: a two-player stats sheet went in as typed. The notes wrapped and stretched
every row, numbers sat at the bottom of tall rows with no thousands separators, and nothing
said which row was the header, until "can you make it more organized and clean?". Whatever
Pyxi puts in a sheet is laid out at once, every time, without being asked.

``plan`` reads the tab as it shows and returns the Sheets API requests:
- each table (rows with no blank row between them): its header bold on a light fill, the
  whole table centred top to bottom, every row only as tall as its words;
- a column of figures right-aligned, with thousands separators (unless it holds percentages,
  money or dates, which keep the look they were given);
- a column of long text wrapped at a set width; every other column as wide as its table
  cells need (a sources line or a title runs across the cells beside it instead);
- a one-cell line on its own ("Comparison") bold, as the title it is; a "Sources:" or
  "Note:" line small and grey, running across the cells beside it;
- the top row frozen when the first table starts there.
What the model already styled itself in this job (a format, a width, a freeze) is left alone.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

HEADER_FILL = {"red": 0.91, "green": 0.93, "blue": 0.97}
FOOT_GREY = {"red": 0.4, "green": 0.42, "blue": 0.45}
LONG = 45  # characters: a cell longer than this makes its column a text column that wraps
LONG_PX = 320
_NUMBER = re.compile(r"^[-+]?\(?\d[\d,]*(\.\d+)?\)?$")
_KEEP_LOOK = re.compile(r"[%$€£¥]|\d{1,4}[/-]\d{1,2}[/-]\d{1,4}")
_FOOT = re.compile(r"(?i)^(sources?|notes?|data|figures)\b[^:]{0,20}:")


def _text(v: Any) -> str:
    return str(v if v is not None else "").strip()


def number_pattern(column: list[str]) -> str:
    """Thousands separators, and as many decimals as the figures were given with (up to 4).
    Live, 6 December: "#,##0.0#" showed a $0.065 price as 0.07 and $1.475 as 1.48."""
    places = max((len(m.group(1)) for c in column if (m := re.search(r"\.(\d+)\s*$", str(c)))), default=0)
    if not places:
        return "#,##0"
    return "#,##0.0" + "#" * (min(places, 4) - 1)


def is_number(v: Any) -> bool:
    return bool(_NUMBER.match(_text(v).replace(" ", "")))


@dataclass
class Block:
    top: int  # 0-based rows, end exclusive
    bottom: int
    left: int
    right: int  # exclusive
    rows: list[list[str]]


def blocks(values: list[list[Any]]) -> list[Block]:
    out: list[Block] = []
    start = None
    grid = [[_text(c) for c in row] for row in values]
    for i in range(len(grid) + 1):
        filled = i < len(grid) and any(grid[i])
        if filled and start is None:
            start = i
        if not filled and start is not None:
            rows = grid[start:i]
            cols = [j for row in rows for j, c in enumerate(row) if c]
            out.append(Block(start, i, min(cols), max(cols) + 1, rows))
            start = None
    return out


def texts(rows: Any) -> Counter[str]:
    """What a tab says, cell by cell, wherever on it: a formula counts as a figure. Taken before
    a job, for telling its tables from those that were there."""
    said = (_text("0" if isinstance(v, str) and v.startswith("=") else v) for row in rows for v in row)
    return Counter(s for s in said if s)


def was_there(b: Block, before: Counter[str] | None) -> bool:
    """Is this table mostly what the tab held before the job? Then it has the look its owner gave
    it. Live, 25 December: one line added to a drawn budget, and its dark heading came out pale with
    white words, its big figures small and without their $."""
    if not before:
        return False
    now = texts(b.rows)
    return sum((now & before).values()) * 2 > sum(now.values())


def _range(sheet: int, top: int, bottom: int, left: int, right: int) -> dict[str, int]:
    return {"sheetId": sheet, "startRowIndex": top, "endRowIndex": bottom, "startColumnIndex": left, "endColumnIndex": right}


def _cells(rng: dict[str, int], fmt: dict[str, Any], fields: str) -> dict[str, Any]:
    return {"repeatCell": {"range": rng, "cell": {"userEnteredFormat": fmt}, "fields": fields}}


def _only(row: list[str]) -> int | None:
    """The one filled cell of a row, when it has only one."""
    filled = [j for j, c in enumerate(row) if c]
    return filled[0] if len(filled) == 1 else None


def box(a1: str) -> tuple[int, int, int, int] | None:
    """An A1 range as 0-based rows and columns, ends exclusive: (top, bottom, left, right).
    A whole column or row runs to the sheet's edge. None when it can't be read."""
    from openpyxl.utils.cell import range_boundaries

    ref = str(a1 or "").split("!")[-1].replace("$", "").strip()
    if not ref:
        return None
    try:
        c0, r0, c1, r1 = range_boundaries(ref if ":" in ref else f"{ref}:{ref}")
    except Exception:
        return None
    big = 1_000_000
    return ((r0 or 1) - 1, r1 or big, (c0 or 1) - 1, c1 or big)


def _hits(boxes: list[tuple[int, int, int, int]], top: int, bottom: int, left: int, right: int) -> bool:
    return any(t < bottom and top < b and lft < right and left < rgt for t, b, lft, rgt in boxes)


def plan(
    values: list[list[Any]],
    sheet: int,
    *,
    styled: set[str] | None = None,
    formatted: list[tuple[int, int, int, int]] | None = None,
    frozen: int = 0,
    before: Counter[str] | None = None,
) -> list[dict[str, Any]]:
    """The requests that lay out this tab's tables. ``styled`` holds the kinds of edit the
    model already made on it in this job ("resize", "freeze", "banding"), and ``formatted``
    the cells its own format edits covered: those keep the look the model gave them.
    ``before`` is what the tab said when the job began (`texts`): a table that was there is
    left as it is, and so are the widths of the columns it stands in."""
    styled = styled or set()
    marked = list(formatted or [])
    look = not ({"banding", "make_table"} & styled)
    if "format" in styled and not marked:
        look = False  # formatted, but where isn't known: leave every look alone
    reqs: list[dict[str, Any]] = []
    fit: dict[int, int] = {}  # column: the characters its widest cell needs
    first_header = False
    rows_fit: list[dict[str, Any]] = []
    theirs: set[int] = set()  # columns of tables that were there
    for b in blocks(values):
        if was_there(b, before):
            theirs |= set(range(b.left, b.right))
            continue
        rows = [r + [""] * (b.right - len(r)) for r in b.rows]
        # One-cell lines: a title above a table, or a sources line under one.
        feet = {i for i, r in enumerate(rows) if _only(r) is not None and _FOOT.match(r[_only(r)])}
        singles = {i for i, r in enumerate(rows) if _only(r) is not None and i not in feet}
        for i in sorted(feet):
            j = _only(rows[i])
            rng = _range(sheet, b.top + i, b.top + i + 1, j, j + 1)
            reqs.append(_cells(rng, {"textFormat": {"italic": True, "fontSize": 9, "foregroundColor": FOOT_GREY}, "wrapStrategy": "OVERFLOW_CELL"}, "userEnteredFormat(textFormat,wrapStrategy)"))
        if look:
            for i in sorted(singles):
                j = _only(rows[i])
                if j is None or _hits(marked, b.top + i, b.top + i + 1, j, j + 1):
                    continue
                if i + 1 < len(rows) and i + 1 not in feet and _only(rows[i + 1]) is None:
                    rng = _range(sheet, b.top + i, b.top + i + 1, j, j + 1)
                    reqs.append(_cells(rng, {"textFormat": {"bold": True, "fontSize": 12}, "wrapStrategy": "OVERFLOW_CELL"}, "userEnteredFormat(textFormat,wrapStrategy)"))
        body = [i for i in range(len(rows)) if i not in feet and i not in singles]
        if len(body) < 2:
            continue
        head = body[0]
        header = [c for c in rows[head][b.left:] if c]
        has_header = len(header) >= 2 and not any(is_number(c) for c in header)
        data = body[1:] if has_header else body
        top, bottom = b.top + body[0], b.top + body[-1] + 1
        reqs.append(_cells(_range(sheet, top, bottom, b.left, b.right), {"verticalAlignment": "MIDDLE"}, "userEnteredFormat.verticalAlignment"))
        for j in range(b.left, b.right):
            column = [rows[i][j] for i in data if rows[i][j]]
            if not column:
                continue
            numeric = all(is_number(c) or (_KEEP_LOOK.search(c) and re.search(r"\d", c)) for c in column) and any(is_number(c) for c in column)
            data_rng = _range(sheet, b.top + data[0], b.top + data[-1] + 1, j, j + 1)
            if numeric:
                fmt: dict[str, Any] = {"horizontalAlignment": "RIGHT"}
                fields = "userEnteredFormat.horizontalAlignment"
                if look and not _hits(marked, b.top + data[0], b.top + data[-1] + 1, j, j + 1) and not any(_KEEP_LOOK.search(c) for c in column):
                    fmt["numberFormat"] = {"type": "NUMBER", "pattern": number_pattern(column)}
                    fields += ",userEnteredFormat.numberFormat"
                reqs.append(_cells(data_rng, fmt, fields))
                chars = max(len(c) + (len(c) // 3 if "numberFormat" in fmt else 0) for c in column)
            elif max(len(c) for c in column) > LONG:
                reqs.append(_cells(data_rng, {"wrapStrategy": "WRAP"}, "userEnteredFormat.wrapStrategy"))
                chars = LONG * 2
            else:
                reqs.append(_cells(data_rng, {"wrapStrategy": "OVERFLOW_CELL"}, "userEnteredFormat.wrapStrategy"))
                chars = max(len(c) for c in column)
            if has_header and rows[head][j]:
                # A header wraps: its longest word fits, and short ones stay on one line.
                words = rows[head][j].split()
                chars = max(chars, max(len(w) for w in words), min(len(rows[head][j]), 14))
            # Sized from the table's own cells, never a sources line or a title above it
            # (which run across the cells beside them): live, a sources line made column A
            # four times as wide as its names.
            fit[j] = max(fit.get(j, 0), chars)
        if has_header:
            if b.top + head == 0:
                first_header = True
            rng = _range(sheet, b.top + head, b.top + head + 1, b.left, b.right)
            if look and not _hits(marked, b.top + head, b.top + head + 1, b.left, b.right):
                reqs.append(_cells(rng, {"textFormat": {"bold": True}, "backgroundColor": HEADER_FILL, "wrapStrategy": "WRAP", "verticalAlignment": "MIDDLE"}, "userEnteredFormat(textFormat,backgroundColor,wrapStrategy,verticalAlignment)"))
            else:  # styled by the model: still wrapped, so no header is cut off
                reqs.append(_cells(rng, {"wrapStrategy": "WRAP", "verticalAlignment": "MIDDLE"}, "userEnteredFormat(wrapStrategy,verticalAlignment)"))
        # Measured last, once the columns have their widths: a row as tall as its words.
        rows_fit.append({"autoResizeDimensions": {"dimensions": {"sheetId": sheet, "dimension": "ROWS", "startIndex": top, "endIndex": bottom}}})
    if "resize" not in styled:
        for j, chars in sorted((j, n) for j, n in fit.items() if j not in theirs):
            px = max(56, min(LONG_PX, chars * 7 + 22))
            reqs.append({"updateDimensionProperties": {"range": {"sheetId": sheet, "dimension": "COLUMNS", "startIndex": j, "endIndex": j + 1}, "properties": {"pixelSize": px}, "fields": "pixelSize"}})
    if first_header and not frozen and "freeze" not in styled:
        reqs.append({"updateSheetProperties": {"properties": {"sheetId": sheet, "gridProperties": {"frozenRowCount": 1}}, "fields": "gridProperties.frozenRowCount"}})
    return reqs + rows_fit


# ------------------------------------------------------------------ the same, in an Excel file
def _hex(colour: dict[str, float]) -> str:
    return "".join(f"{round(colour.get(k, 0) * 255):02X}" for k in ("red", "green", "blue"))


def lay_out(ws: Any, *, styled: set[str] | None = None, formatted: list[tuple[int, int, int, int]] | None = None, before: Counter[str] | None = None) -> int:
    """The layout ``plan`` gives a Google tab, put on an openpyxl worksheet. A formula's result
    isn't known until Excel opens the file, so a formula counts as a figure. Returns how many
    requests were applied."""
    from copy import copy

    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    values = [
        ["0" if isinstance(v, str) and v.startswith("=") else ("" if v is None else str(v)) for v in row]
        for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 300), max_col=min(ws.max_column, 26), values_only=True)
    ]
    frozen = 1 if ws.freeze_panes else 0
    reqs = plan(values, 0, styled=styled, formatted=formatted, frozen=frozen, before=before)
    for r in reqs:
        if "repeatCell" in r:
            rng, fmt = r["repeatCell"]["range"], r["repeatCell"]["cell"]["userEnteredFormat"]
            for row in range(rng["startRowIndex"] + 1, rng["endRowIndex"] + 1):
                for col in range(rng["startColumnIndex"] + 1, rng["endColumnIndex"] + 1):
                    cell = ws.cell(row=row, column=col)
                    if "textFormat" in fmt:
                        tf, font = fmt["textFormat"], copy(cell.font)
                        cell.font = Font(
                            name=font.name, size=tf.get("fontSize", font.size), bold=tf.get("bold", font.bold),
                            italic=tf.get("italic", font.italic),
                            color=_hex(tf["foregroundColor"]) if "foregroundColor" in tf else font.color,
                        )
                    if "backgroundColor" in fmt:
                        cell.fill = PatternFill("solid", fgColor=_hex(fmt["backgroundColor"]))
                    if any(k in fmt for k in ("horizontalAlignment", "verticalAlignment", "wrapStrategy")):
                        al = copy(cell.alignment)
                        cell.alignment = Alignment(
                            horizontal=str(fmt.get("horizontalAlignment", al.horizontal or "")).lower() or None,
                            vertical={"MIDDLE": "center"}.get(fmt.get("verticalAlignment", ""), al.vertical),
                            wrap_text=fmt["wrapStrategy"] == "WRAP" if "wrapStrategy" in fmt else al.wrap_text,
                        )
                    if "numberFormat" in fmt:
                        cell.number_format = fmt["numberFormat"]["pattern"]
        elif "updateDimensionProperties" in r:
            d = r["updateDimensionProperties"]["range"]
            px = r["updateDimensionProperties"]["properties"]["pixelSize"]
            ws.column_dimensions[get_column_letter(d["startIndex"] + 1)].width = round(px / 7, 1)
        elif "updateSheetProperties" in r:
            ws.freeze_panes = "A2"
        # A row's height: Excel fits a row to its wrapped words itself when none is set.
    return len(reqs)
