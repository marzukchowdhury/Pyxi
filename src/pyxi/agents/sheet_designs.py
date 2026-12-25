"""Sheets with a shape everybody knows get that shape: a week is drawn as a planner, a budget opens
with what comes in, what goes out and what is left. Only for workbooks Pyxi makes from nothing.

Live, 24 December: "make a weekly schedule for me" came back as a grid with "Work (9 to 5, from
home)" in forty cells and "Free" in fifty-seven, and a monthly budget as eight bare rows behind an
empty sheet. Every figure stays the cell it was, moved down with its formulas; a sheet that isn't
plainly one of these, or that was given a look already, is left to sheet_looks.py."""

from __future__ import annotations

import re
from typing import Any

from pyxi.agents.palettes import Palette, mix
from pyxi.agents.sheet_looks import PLAIN, _rich, dress_chart

_DAY = re.compile(r"(?i)^\s*(mon|tue|wed|thu|fri|sat|sun)(?:s|nes|rs|ur)?(?:day)?\b")
_CLOCK = re.compile(r"(?i)^\s*\d{1,2}(?:[:.]\d\d)?\s*(?:[ap]\.?m\.?)?\s*(?:(?:-|\u2013|to)\s*\d{1,2}(?:[:.]\d\d)?\s*(?:[ap]\.?m\.?)?)?\s*$")
_PART = re.compile(r"(?i)^\s*(?:early |late )?(?:morning|noon|midday|lunch(?:time)?|afternoon|evening|night)\s*$")
_NOT_WORDS = re.compile(r"^\s*[-+$\u20ac\u00a3]?\s*\d[\d.,]*\s*%?\s*$")
_NOTHING = re.compile(r"(?i)^\W*(?:free(?: time)?|none|nothing|empty|open|n/?a)?\W*$")
_IN = re.compile(r"(?i)\b(?:income|salary|wages?|take[- ]home|pay ?(?:check|cheque)?|earnings?|freelance|money in|revenue)\b")
_CELL = re.compile(r"\$?[A-Z]{1,3}\$?\d+")
_SUMMED = re.compile(r"(?i)\b(?:total|average|avg|mean)\b")
_TOTAL = re.compile(r"(?i)\b(?:total|sub ?total|left ?over|remaining|balance|net|what'?s left|surplus)\b")


def _twin(wb: Any, ws: Any) -> bool:
    """Is there a filled sheet whose name says all of this one's and more?"""
    words = lambda t: set(re.findall(r"\w+", t.casefold()))  # noqa: E731
    mine = words(ws.title)
    return bool(mine) and any(mine < words(o.title) and any(c.value not in (None, "") for c in o._cells.values()) for o in wb.worksheets if o is not ws)


def tidy_away(wb: Any) -> None:
    """The blank sheet a new workbook starts with, when what was made went on another. Live, 24
    December: a budget opened, and printed, with an empty page first."""
    if len(wb.worksheets) < 2:
        return
    for ws in list(wb.worksheets):
        # (A tab with a name of its own was left empty for a reason: other sheets may read it.)
        # Unless its name is only another's said short: live, 25 December, "Monthly budget" with a blank
        # "Budget" behind it, one started and then written on under a fuller name.
        spare = re.fullmatch(r"(?i)sheet\s?\d*", ws.title) or (_twin(wb, ws) and not _read_elsewhere(ws))
        if len(wb.worksheets) > 1 and spare and not ws._charts and not ws._images and all(c.value in (None, "") for c in ws._cells.values()):
            wb.remove(ws)
    wb.active = 0


def in_the_order_named(wb: Any, name: str) -> None:
    """Sheets the file is named after, in the order it names them. Live, 24 December: "Weekly Meal
    Plan and Shopping List" opened on the shopping list."""
    at = {ws: i for ws in wb.worksheets if len(ws.title) > 2 and (i := name.casefold().find(ws.title.casefold())) >= 0}
    if len(at) < 2 or len(set(at.values())) < len(at):
        return
    for to, ws in enumerate(sorted(at, key=at.__getitem__)):
        wb.move_sheet(ws, to - wb.index(ws))
    wb.active = 0


def _drawn_on(ws: Any) -> bool:
    """Has it a chart, a picture or a table of its own? Then it was designed on purpose."""
    return bool(ws._charts or ws._images or ws.tables)


def _filled(ws: Any, r: int, first: int = 1) -> list[Any]:
    return [v for c in range(first, ws.max_column + 1) if (v := ws.cell(r, c).value) not in (None, "")]


def _above(ws: Any, head: int, but: re.Pattern[str] | None = None) -> list[str] | None:
    """The lines over the table, one cell each; None when there is more than that up there (a row
    with a formula like ``but`` is passed over: the drawn sheet has its own)."""
    out = []
    for r in range(1, head):
        said = _filled(ws, r)
        if but and len(said) <= 4 and any(isinstance(v, str) and but.match(v) for v in said):
            continue
        if len(said) > 1 or any(not isinstance(v, str) or v.startswith("=") for v in said):
            return None
        out += said
    return out


def _read_elsewhere(ws: Any, but: list[Any] | None = None) -> bool:
    """Does another sheet work with this one's cells? Then none of them may move."""
    return any(
        isinstance(c.value, str) and c.value.startswith("=") and ws.title.casefold() in c.value.casefold()
        for other in ws.parent.worksheets if other is not ws and other not in (but or []) for c in other._cells.values()
    )  # fmt: skip


def repeats(ws: Any) -> list[Any]:
    """The sheets that only say again what this one counts ("Summary": =Tracker!AD2 beside each
    habit): what is drawn has those counts in front of them already."""
    ref = re.compile(rf"(?i)^='?{re.escape(ws.title)}'?!\$?[A-Z]{{1,3}}\$?\d+$")
    out = []
    for other in ws.parent.worksheets:
        if other is ws or _drawn_on(other) or not re.search(r"(?i)\b(?:summary|overview|totals?|progress|stats)\b", other.title):
            continue
        cells = [c.value for c in other._cells.values() if c.value not in (None, "")]
        sums = [v for v in cells if isinstance(v, str) and v.startswith("=")]
        if any(ref.match(v) for v in sums) and all(ref.match(v) or "!" not in v for v in sums) and not any(_figure(v) for v in cells):
            out.append(other)
    return out


def _clean(ws: Any) -> Any:
    """A clean sheet of the same name in the same place: what was read is drawn on it from
    nothing, whichever way it had been laid out."""
    wb, name, at = ws.parent, ws.title, ws.parent.worksheets.index(ws)
    wb.remove(ws)
    return wb.create_sheet(name, at)


def _title(ws: Any, r: int, text: str, last_col: int, look: Palette, *, big: bool) -> None:
    from openpyxl.styles import Alignment, Font

    cell = ws.cell(r, 1, text)
    cell.font = Font(bold=big, size=22 if big else 11, color=look.ink if big else look.muted)
    # A title runs on over the empty cells beside it. Merged, it was cut to its first cell in the
    # PDFs GenOffice makes, on every sheet after the first; only a line that may wrap needs it.
    if not big:
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=last_col)
    cell.alignment = Alignment(vertical="center", wrap_text=not big)
    ws.row_dimensions[r].height = 38 if big else 18 * (1 + len(text) // 130)


def _page(ws: Any, last_col: int, last_row: int) -> None:
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.properties import PageSetupProperties

    ws.sheet_view.showGridLines = False
    ws.print_area = f"A1:{get_column_letter(last_col)}{last_row}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 1
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.print_options.horizontalCentered = True


# ------------------------------------------------------------------------------ days down the side
def days_down(ws: Any, head: int, last: int, name: str, look: Palette = PLAIN) -> bool:
    """A day a row and words beside it (meals, chores, a workout plan): each day a band, each
    column in its own colour. A figure may come with the words (a day's calories, its minutes),
    and be added up below; days that are mostly figures are a table, and stay one."""
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    over = _above(ws, head)
    heads = [str(ws.cell(head, c).value or "").strip() for c in range(1, ws.max_column + 1)]
    while heads and not heads[-1]:
        heads.pop()
    if over is None or not 2 <= len(heads) <= 7 or not all(heads) or any(h.startswith("=") for h in heads) or _drawn_on(ws) or _read_elsewhere(ws):
        return False
    rows, notes, sums, first = [], [], [], 0
    for r in range(head + 1, last + 1):
        said = _filled(ws, r)
        row = [ws.cell(r, c).value for c in range(1, len(heads) + 1)]
        if _DAY.match(str(row[0] or "")) and len(str(row[0])) < 24 and not notes and not sums:
            rows.append(row)
            first = first or r
        elif rows and not notes and len(said) > 1 and _SUMMED.search(str(row[0] or "")):
            sums.append(row)
        elif len(said) == 1 and rows:
            notes.append(str(said[0]))
        elif said:
            return False
    kept = [[row[c] for row in rows if row[c] not in (None, "")] for c in range(len(heads))]
    count = [c for c in range(1, len(heads)) if kept[c] and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in kept[c])]
    words = [v for c in range(1, len(heads)) if c not in count for v in kept[c]]
    if not 5 <= len(rows) <= 14 or len(words) < len(rows) or any(not isinstance(v, str) or v.startswith("=") for v in words):
        return False
    if count and len(heads) - 1 - len(count) < max(2, len(count) + 1):
        return False
    # What is added up below has to be the days above it, all of them: its cells move with them.
    here = first + len(rows) - 1
    for row in sums:
        for c, v in enumerate(row[1:], 1):
            if v in (None, ""):
                continue
            of = get_column_letter(c + 1)
            if c not in count or not isinstance(v, str) or not v.startswith("=") or _CELL.findall(v) != [f"{of}{first}", f"{of}{here}"]:
                return False
    if sums and any(r != first + i for i, r in enumerate(r for r in range(head + 1, last + 1) if _DAY.match(str(ws.cell(r, 1).value or "")))):
        return False  # a gap between the days: what the sum covers isn't plain
    shown = {c: next((f for r in range(first, here + 1) if (f := ws.cell(r, c + 1).number_format) != "General"), "#,##0" if all(float(v).is_integer() for v in kept[c]) else "#,##0.0#") for c in count}
    if any(_NOT_WORDS.match(v) for v in words) or len(_filled(ws, head)) > len(heads):
        return False

    ws = _clean(ws)
    wide = len(heads)
    _title(ws, 1, over[0] if over else name, wide, look, big=True)
    lines = [*over[1:], *notes][:3]
    for i, line in enumerate(lines, 2):
        _title(ws, i, line, wide, look, big=False)
    top = 3 + len(lines)
    ws.row_dimensions[top - 1].height = 8
    solid = lambda color: PatternFill("solid", fgColor=color)  # noqa: E731
    gap = Side(style="medium", color="FFFFFF")
    shades = [look.accent, look.accent2, "2E9E6B", "8A5CD1", "D6577A", "2B8FB8"]
    ws.column_dimensions["A"].width = 15
    each = max(18, min(34, 116 // max(1, wide - 1 - len(count))))
    for c in range(1, wide + 1):
        cell = ws.cell(top, c, heads[c - 1])
        cell.fill = solid(look.ink if c == 1 else shades[(c - 2) % len(shades)])
        cell.font, cell.border = Font(bold=True, size=11, color="FFFFFF"), Border(left=gap, right=gap)
        cell.alignment = Alignment(horizontal="center", vertical="center")
        if c > 1:
            ws.column_dimensions[get_column_letter(c)].width = max(13, min(20, len(heads[c - 1]) + 4)) if c - 1 in count else each
    ws.row_dimensions[top].height = 28
    for r, row in enumerate(rows, top + 1):
        off = bool(re.match(r"(?i)\s*(?:sat|sun)", str(row[0])))
        for c, v in enumerate(row, 1):
            cell, ink = ws.cell(r, c, v), look.ink if c == 1 else shades[(c - 2) % len(shades)]
            cell.fill = solid(mix(ink, "FFFFFF", (0.80 if off else 0.88) if c == 1 else 0.82 if off else 0.90))
            cell.border = Border(left=gap, right=gap, top=gap, bottom=gap)
            cell.font = Font(bold=c == 1, size=12 if c == 1 else 11, color=look.ink if c == 1 else mix(ink, "111827", 0.72))
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            if c - 1 in shown:
                cell.number_format = shown[c - 1]
        ws.row_dimensions[r].height = max(40, 15.5 * max(-(-len(str(v or "")) // max(1, each - 3)) for v in row[1:]) + 12)
    end = top + len(rows)
    for r, row in enumerate(sums, end + 1):
        for c, v in enumerate(row, 1):
            of = get_column_letter(c)
            if c > 1 and v not in (None, ""):
                ends = iter((f"{of}{top + 1}", f"{of}{end}"))
                v = _CELL.sub(lambda _, ends=ends: next(ends), v)
            cell = ws.cell(r, c, v)
            cell.fill, cell.font = solid(mix(look.ink, "FFFFFF", 0.80)), Font(bold=True, size=11, color=look.ink)
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            if c - 1 in shown:
                cell.number_format = shown[c - 1]
        ws.row_dimensions[r].height = 30
    ws.freeze_panes = ws.cell(top + 1, 2)
    _page(ws, wide, end + len(sums))
    return True


# ------------------------------------------------------------------------------ a month to tick
_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
_DONE = re.compile(r"(?i)^\W*(?:habits? |days? |total |all |times )*(?:done|complet(?:ed?|ion)|total|progress|score|streak)\b|^\W*%")
MARK = "\u2713"


_DATE = re.compile(r"(?i)^=\s*DATE\(\s*(\d{4})\s*,\s*(\d{1,2})\s*,\s*(\d{1,2})\s*\)$")
_MON = "jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec"
_DAY_NAMED = re.compile(rf"(?i)\b(?:(?P<d>\d{{1,2}})(?:st|nd|rd|th)?[\s-]+(?P<m>{_MON})[a-z]*\.?(?:[\s,-]+(?P<y>\d{{4}}))?|(?P<m2>{_MON})[a-z]*\.?\s+(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?\b(?:[\s,]+(?P<y2>\d{{4}}))?)")
_DAY_NUMBER = re.compile(r"(?i)^\s*(?:[a-z]{1,9}\.?[\s,]*)?(\d{1,2})(?:[\s,]*[a-z]{1,9}\.?)?\s*$")


def _day_of(v: Any) -> tuple[int, int, int]:
    """(year, month, day) a heading stands for, 0 for what it doesn't say: 7, "Mon 7", a date."""
    if hasattr(v, "day") and hasattr(v, "year"):
        return v.year, v.month, v.day
    if m := _DATE.match(str(v if v is not None else "")):
        return int(m[1]), int(m[2]), int(m[3])
    if m := _DAY_NAMED.search(str(v if v is not None else "")):  # "Tue 1 Jun 2027", "June 1"
        return int(m["y"] or m["y2"] or 0), [x[:3] for x in _MONTHS].index((m["m"] or m["m2"]).lower()) + 1, int(m["d"] or m["d2"])
    m = _DAY_NUMBER.match(str(v if v is not None else ""))
    return 0, 0, int(m[1]) if m else 0


def _month_days(ws: Any, r: int) -> int:
    """How many days this row counts across from its second cell, 1 to 28..31 (0: it doesn't)."""
    from calendar import monthrange

    from openpyxl.utils import get_column_letter

    n, (year, which, _) = 0, _day_of(ws.cell(r, 2).value)
    # A day may be the one before and one: =B1+1. A row of them runs on into the next month.
    while _day_of(v := ws.cell(r, n + 2).value)[2] == n + 1 or (n and str(v).replace(" ", "").replace("$", "") == f"={get_column_letter(n + 1)}{r}+1"):
        n += 1
    whole = monthrange(year, which)[1] if year and 1 <= which <= 12 else 0
    return whole if whole and whole <= n <= whole + 4 else n if 28 <= n <= 31 else 0


def _habits_down(ws: Any, head: int, last: int) -> tuple[list[str], int, Any, list[str], list[str]] | None:
    """(the lines above, how many days, the first day, the habits, the lines below) of a month with
    its days across and nothing ticked; None when it isn't one."""
    head = next((r for r in range(1, min(ws.max_row, 12) + 1) if _month_days(ws, r)), head)
    over = _above(ws, head, but=re.compile("="))  # figures over the table are the table's own counts
    days = _month_days(ws, head)
    if over is None or not days or ws.max_column > days + 6:
        return None
    for c in range(days + 2, ws.max_column + 1):
        if (v := ws.cell(head, c).value) in (None, "") or _DONE.match(str(v)) or hasattr(v, "day") or re.fullmatch(r"=\$?[A-Z]{1,2}\$?\d+\s*\+\s*1", str(v)):
            continue
        under = [x for r in range(head + 1, last + 1) if (x := ws.cell(r, c).value) not in (None, "")]
        if not under or not all(isinstance(x, str) and x.startswith("=") for x in under):
            return None  # a column of their own, not a count of the days
    names, notes = [], []
    for r in range(head + 1, last + 1):
        said, label = _filled(ws, r), str(ws.cell(r, 1).value or "").strip()
        if not said:
            continue
        counted = [str(v).startswith("=") for c in range(2, days + 2) if (v := ws.cell(r, c).value) not in (None, "")]
        weekdays = not names and all(_DAY.match(str(v)) or len(str(v)) == 1 for v in said[1:] or ["-"])
        if (label and (_TOTAL.search(label) or _DONE.match(label) or (counted and all(counted)))) or (weekdays and len(said) > 20):
            continue  # its own counts: there are some below
        if not label and all(isinstance(v, str) and v.startswith("=") for v in said):
            continue  # a row left for a habit of their own: there are some below too
        if any(ws.cell(r, c).value not in (None, "", False, "\u2610") for c in range(2, days + 2)) or not label:
            return None  # already being used
        (notes if notes or (len(said) == 1 and len(label) > 45) else names).append(label)
    return over, days, ws.cell(head, 2).value, names, notes


_MEASURED = re.compile(r"(?i)\((?:hrs?|hours|kg|lbs?|steps|mins?|minutes|l|litres|\$|\d+\s*(?:-|to)\s*\d+)\)|\b(?:weight|mood|rating|steps|calories|expenses?|spent|amount|notes?|comments?)\b")


def _habits_across(ws: Any, last: int) -> tuple[list[str], int, Any, list[str], list[str]] | None:
    """The same, for days that go down the side with the habits across (live, 24 December: June
    came out on two pages of empty cells)."""
    top = next((r for r in range(2, min(ws.max_row, 12) + 1) if _day_of(ws.cell(r, 1).value)[2] == 1), 0)
    days = 0
    while top and _day_of(ws.cell(top + days, 1).value)[2] == days + 1:
        days += 1
    if not 28 <= days <= 31 or (over := _above(ws, top - 1, but=re.compile("="))) is None:
        return None
    heads = {c: str(v).strip() for c in range(2, ws.max_column + 1) if (v := ws.cell(top - 1, c).value) not in (None, "")}
    names = {c: h for c, h in heads.items() if not _DONE.match(h) and not re.match(r"(?i)(?:week ?day|day)\b", h)}
    if any(h.startswith("=") or _MEASURED.search(h) or _figure(ws.cell(top - 1, c).value) for c, h in names.items()):
        return None
    if any(ws.cell(r, c).value not in (None, "", False, BOX) for r in range(top, top + days) for c in names):
        return None
    notes = []
    for r in range(top + days, last + 1):
        said = _filled(ws, r)
        if len(said) == 1 and isinstance(said[0], str) and not said[0].startswith("="):
            notes.append(said[0])
        elif said and not all(isinstance(v, str) and v.startswith("=") for v in said[1:]):
            return None
    return over, days, ws.cell(top, 1).value, list(names.values()), notes


def month(ws: Any, head: int, last: int, name: str, look: Palette = PLAIN) -> bool:
    """Habits down, the days of a month across, nothing ticked yet: square boxes that fill with the
    habit's own colour, the weekdays over them, how often each was done. On one page."""
    import calendar
    from datetime import date

    from openpyxl.formatting.rule import DataBarRule, FormulaRule
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    again = repeats(ws)
    got = _habits_down(ws, head, last)
    if got is None and re.search(r"(?i)\b(?:habits?|routine|challenge|streak)\b", f"{name} {ws.title} {ws['A1'].value}"):
        got = _habits_across(ws, last)
    if got is None or _drawn_on(ws) or _read_elsewhere(ws, again):
        return False
    over, days, first_day, names, notes = got
    if not 1 <= len(names) <= 25:
        return False
    names += [""] * max(2, 6 - len(names))  # rows for their own
    title = over[0] if over else name
    said = f"{title} {name} {ws.title}".lower()
    which = next((i for i, m in enumerate(_MONTHS, 1) if re.search(rf"\b{m}\b", said)), 0)
    dated = _day_of(first_day)
    which = dated[1] or which
    year = dated[0] if dated[0] else int(m[0]) if (m := re.search(r"\b20\d\d\b", said)) else (date.today().year + (which < date.today().month) if which else 0)
    first = calendar.weekday(year, which, 1) if which and calendar.monthrange(year, which)[1] == days else None

    for other in again:
        ws.parent.remove(other)
    ws = _clean(ws)
    wide, foot = days + 3, 5 + len(names)
    solid = lambda color: PatternFill("solid", fgColor=color)  # noqa: E731
    line = Side(style="thin", color="D5DBE6")
    letter = get_column_letter
    _title(ws, 1, title, wide, look, big=True)
    _title(ws, 2, f"Pick {MARK} on the days you did it. The counts follow.", wide, look, big=False)
    ws.row_dimensions[3].height = 8
    ws.column_dimensions["A"].width = max(20, min(34, max(map(len, names)) + 3))
    for c in range(2, days + 2):
        ws.column_dimensions[letter(c)].width = 4.1
    ws.column_dimensions[letter(days + 2)].width, ws.column_dimensions[letter(days + 3)].width = 8, 14
    off = [first is not None and (first + d) % 7 >= 5 for d in range(days)]
    for c in range(1, wide + 1):
        day = 2 <= c <= days + 1
        for r in (4, 5):
            cell = ws.cell(r, c)
            cell.fill = solid(mix(look.ink, "FFFFFF", 0.28) if day and off[c - 2] else look.ink)
            cell.font = Font(bold=r == 5, size=11 if r == 5 else 9, color="FFFFFF" if r == 5 else "D5DBE6")
            cell.alignment = Alignment(horizontal="left" if c == 1 else "center", vertical="center", indent=1 if c == 1 else 0)
        if day:
            ws.cell(5, c).value = c - 1
            if first is not None:
                ws.cell(4, c).value = "MTWTFSS"[(first + c - 2) % 7]
    ws["A5"], ws.cell(5, days + 2).value, ws.cell(5, days + 3).value = "Every day", "Days", "So far"
    ws.row_dimensions[4].height, ws.row_dimensions[5].height = 17, 21
    end = letter(days + 1)
    shades = [look.accent, "2E9E6B", "8A5CD1", "D6577A", "2B8FB8", look.accent2]
    pick = DataValidation(type="list", formula1=f'"{MARK}"', allow_blank=True)
    pick.add(f"B6:{end}{foot}")
    ws.add_data_validation(pick)
    for i, label in enumerate(names):
        r, ink = 6 + i, shades[i % len(shades)]
        ws.row_dimensions[r].height = 27
        cell = ws.cell(r, 1, label or None)
        cell.font, cell.fill = Font(bold=True, size=11, color=mix(ink, "111827", 0.55)), solid(mix(ink, "FFFFFF", 0.86))
        cell.alignment, cell.border = Alignment(vertical="center", indent=1, wrap_text=True), Border(left=Side(style="thick", color=ink), bottom=Side(style="thin", color="FFFFFF"))
        for c in range(2, days + 2):
            box = ws.cell(r, c)
            box.border, box.alignment = Border(left=line, right=line, top=line, bottom=line), Alignment(horizontal="center", vertical="center")
            box.font = Font(bold=True, size=12, color=ink)
            if off[c - 2]:
                box.fill = solid("F3F5F9")
        ws.conditional_formatting.add(f"B{r}:{end}{r}", FormulaRule(formula=[f'B{r}="{MARK}"'], fill=PatternFill(bgColor=ink, fill_type="solid"), font=Font(bold=True, color="FFFFFF")))
        for c, sum_, shape in ((days + 2, f'=COUNTIF(B{r}:{end}{r},"{MARK}")', "0"), (days + 3, f"={letter(days + 2)}{r}/{days}", "0%")):
            cell = ws.cell(r, c, sum_)
            cell.number_format, cell.font = shape if label else f"{shape};;", Font(bold=True, size=11, color=look.ink)
            cell.alignment, cell.border = Alignment(horizontal="center", vertical="center"), Border(bottom=line)
    far = letter(days + 3)
    ws.conditional_formatting.add(f"{far}6:{far}{foot}", DataBarRule(start_type="num", start_value=0, end_type="num", end_value=1, color=mix(look.accent, "FFFFFF", 0.45)))
    r = foot + 1
    ws.row_dimensions[r].height = 23
    for c in range(1, wide + 1):
        cell = ws.cell(r, c, "Done that day" if c == 1 else f'=COUNTIF({letter(c)}6:{letter(c)}{foot},"{MARK}")' if c <= days + 1 else None)
        cell.fill, cell.font = solid(look.soft), Font(bold=c == 1, size=11 if c == 1 else 9, color=look.ink)
        cell.number_format = "0;;"  # a day with nothing done yet says nothing
        cell.alignment = Alignment(horizontal="left" if c == 1 else "center", vertical="center", indent=1 if c == 1 else 0)
    for text in [*over[1:], *notes][:2]:
        if not _HOW_TO.search(text):
            r += 1
            _title(ws, r, text, wide, look, big=False)
    ws.freeze_panes = "B6"
    _page(ws, wide, r)
    return True


# ------------------------------------------------------------------------------ a week
def week(ws: Any, head: int, last: int, name: str, look: Palette = PLAIN) -> bool:
    """Times down, days across, as a planner: each thing one block as long as it lasts, in its own
    colour, and nothing where nothing is."""
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    days = [c for c in range(2, ws.max_column + 1) if _DAY.match(str(ws.cell(head, c).value or ""))]
    over = _above(ws, head)
    if len(days) < 5 or days != list(range(2, 2 + len(days))) or over is None or _drawn_on(ws) or _read_elsewhere(ws):
        return False
    beside = [v for r in range(head, last + 1) for v in _filled(ws, r, days[-1] + 1)]
    inside = {str(ws.cell(r, c).value).strip().casefold() for r in range(head + 1, last + 1) for c in days}
    if any(str(v).strip().casefold() not in inside | {"legend", "key", "colour", "color", "colours", "colors", "free"} for v in beside):
        return False  # more than a key to the colours, which these blocks don't need
    rows, notes, r = [], [], head + 1
    while r <= last and (_CLOCK.match(str(ws.cell(r, 1).value or "")) or _PART.match(str(ws.cell(r, 1).value or ""))):
        rows.append([str(ws.cell(r, 1).value).strip(), *(ws.cell(r, c).value for c in days)])
        r += 1
    for under in range(r, last + 1):
        said = [v for c in range(1, days[-1] + 1) if (v := ws.cell(under, c).value) not in (None, "")]
        if len(said) > 1:
            return False  # a second table: not only a week
        notes += [str(v) for v in said]
    if not 3 <= len(rows) <= 60 or any(isinstance(v, str) and v.startswith("=") for row in rows for v in row):
        return False
    heads = [str(ws.cell(head, c).value).strip() for c in (1, *days)]
    # What is written in a slot; "Free" is an empty one.
    grid = [[None if _NOTHING.match(str(v if v is not None else "")) else str(v).strip() for v in row[1:]] for row in rows]
    # Hours with nothing in them before the first thing of the week and after its last: one is kept.
    used = [i for i, row in enumerate(grid) if any(row)]
    if not used:
        return False
    a, b = max(0, used[0] - 1), min(len(rows), used[-1] + 2)
    times, grid = [row[0] for row in rows[a:b]], grid[a:b]

    ws = _clean(ws)
    wide = len(days) + 1
    _title(ws, 1, over[0] if over else name, wide, look, big=True)
    lines = [x for x in (*over[1:], *notes) if not re.match(r"(?i)\s*(?:legend|key)\b", x)]
    for i, line in enumerate(lines[:3], 2):
        _title(ws, i, line, wide, look, big=False)
    top = 3 + len(lines[:3])
    ws.row_dimensions[top - 1].height = 8

    solid = lambda color: PatternFill("solid", fgColor=color)  # noqa: E731
    thin = Side(style="thin", color="E4E8F0")
    for c, text in enumerate(heads, 1):
        cell = ws.cell(top, c, text)
        cell.fill = solid(look.ink if not re.match(r"(?i)\s*(?:sat|sun)", text) else look.muted)
        cell.font, cell.alignment = Font(bold=True, color="FFFFFF", size=11), Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[top].height = 28
    order: dict[str, int] = {}
    count: dict[str, int] = {}
    for row in grid:
        for v in row:
            if v:
                order.setdefault(v.casefold(), len(order))
                count[v.casefold()] = count.get(v.casefold(), 0) + 1
    # What fills most of the week is quiet, so what is special in it stands out.
    most = max(count, key=lambda k: count[k]) if len(count) > 1 and max(count.values()) > sum(count.values()) / 2 else ""
    bright = [k for k in order if k != most]
    shades = [look.accent, look.accent2, "2E9E6B", "8A5CD1", "D6577A", "2B8FB8", "C98A1B", "6B7A90"]
    ink_of = {k: shades[i % len(shades)] for i, k in enumerate(bright)}
    if most:
        ink_of[most] = mix(look.ink, "FFFFFF", 0.45)
    for i, (when, row) in enumerate(zip(times, grid, strict=True)):
        r = top + 1 + i
        ws.row_dimensions[r].height = 25
        cell = ws.cell(r, 1, when)
        cell.font, cell.alignment = Font(size=10, color=look.muted), Alignment(horizontal="right", vertical="top", indent=1)
        cell.border = Border(top=thin)
        for c, v in enumerate(row, 2):
            cell = ws.cell(r, c)
            cell.border = Border(top=thin, left=thin)
            if re.match(r"(?i)\s*(?:sat|sun)", heads[c - 1]):
                cell.fill = solid("F8F9FC")
            if not v or (i and grid[i - 1][c - 2] == v):
                continue
            end = i
            while end + 1 < len(grid) and grid[end + 1][c - 2] == v:
                end += 1
            ink = ink_of[v.casefold()]
            for k in range(i, end + 1):
                part = ws.cell(top + 1 + k, c)
                part.fill = solid(mix(ink, "FFFFFF", 0.82))
                # Its strong edge is its own left side: the block before it draws none on its right.
                part.border = Border(left=Side(style="thick", color=ink), top=thin if k == i else None, bottom=thin if k == end else None)
            cell.value = v
            cell.font = Font(bold=True, size=11, color=mix(ink, "111827", 0.55))
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            if end > i:
                ws.merge_cells(start_row=r, start_column=c, end_row=top + 1 + end, end_column=c)
            elif len(v) > 20:
                ws.row_dimensions[r].height = max(ws.row_dimensions[r].height, 15.5 * -(-len(v) // 18) + 6)
    foot = top + len(grid)
    ws.column_dimensions["A"].width = max(11, min(20, max(len(t) for t in times) + 4))
    for c in days:
        ws.column_dimensions[get_column_letter(c)].width = 23
    ws.freeze_panes = ws.cell(top + 1, 2)
    _page(ws, wide, foot)
    return True


# ------------------------------------------------------------------------------ a budget
_OUT = re.compile(r"(?i)\b(?:expens|spend|outgoing|going out|money out|bills?|costs?|categor)")
_COLUMN = re.compile(r"(?i)^\W*(?:categor(?:y|ies)|items?|description|name|type|kind|notes?|comments?|amounts?|monthly|cost|budget|share|percent(?:age)?|of|income|total|cad?|usd|gbp|eur|per month|\W)+\W*$")


# "Income" on a line of its own heads the income; it is not what the budget is called.
_PART_ONLY = re.compile(r"(?i)^\W*(?:(?:my|your|monthly|weekly|money)\s+)?(?:income|expenses?|spending|money in|money out|coming in|going out|outgoings?|bills)\W*$")


# "Savings rate" =B5/B2: the drawn budget says every line's share of the income already.
_SHARE = re.compile(r"(?i)\b(?:rate|share|percent(?:age)?|ratio|portion)\b|%")


def _figure(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _rows_added(formula: str, letter: str) -> set[int] | None:
    """The rows of one column a formula only adds and takes away, or None when it does more."""
    f = re.sub(r"\s|\$", "", formula).lstrip("=").upper()
    cell = rf"{letter}\d+(?::{letter}\d+)?"
    if not re.fullmatch(rf"[-+]?\(*(?:SUM\({cell}(?:,{cell})*\)|{cell})\)*(?:[-+]\(*(?:SUM\({cell}(?:,{cell})*\)|{cell})\)*)*", f):
        return None
    out: set[int] = set()
    for a, b in re.findall(rf"{letter}(\d+)(?::{letter}(\d+))?", f):
        out |= set(range(int(a), int(b or a) + 1))
    return out


def _money_rows(ws: Any, last: int) -> dict[str, Any] | None:
    """What a budget says, however it was laid out: {came, went: [(name, amount, note)], title,
    lines, shape}. None when it isn't only that (planned against actual, months across)."""
    wide = ws.max_column
    sums = lambda v: isinstance(v, str) and v.startswith("=")  # noqa: E731
    plain = {c: sum(_figure(ws.cell(r, c).value) for r in range(1, last + 1)) for c in range(2, wide + 1)}
    if sum(n > 0 for n in plain.values()) != 1:
        return None
    col = max(plain, key=lambda c: plain[c])
    came: list[tuple[str, Any, str]] = []
    went: list[tuple[str, Any, str]] = []
    words: list[str] = []
    title, part, shape, signs, kind, note = "", "", "", "", 0, 0
    out_rows: set[int] = set()
    other: list[str] = []  # sums under a name of their own ("Unassigned", "Free to spend")
    for r in range(1, last + 1):
        label, amount, row = ws.cell(r, 1).value, ws.cell(r, col).value, _filled(ws, r)
        if not row:
            continue
        others = [(c, ws.cell(r, c).value) for c in range(2, wide + 1) if c != col and ws.cell(r, c).value not in (None, "")]
        if not isinstance(label, str) or sums(label):
            return None
        label = label.strip()
        if _figure(amount):
            which = str(ws.cell(r, kind).value or "") if kind else ""
            says = " ".join(str(v).strip() for c, v in others if c != kind and not sums(v) and not _figure(v))
            if any(_figure(v) for _, v in others) or (not kind and says and not note):
                return None
            if _TOTAL.search(label):
                return None  # a total typed in as a number: whose sum it is can't be told
            is_in = bool(_IN.search(which)) if which else part == "in" or (not part and bool(_IN.search(label)))
            (came if is_in else went).append((label, amount, says))
            if not is_in:
                out_rows.add(r)
            shape = shape or (f if (f := ws.cell(r, col).number_format) != "General" else "")
        elif sums(amount):
            if not (_TOTAL.search(label) or _IN.search(label) or (_SHARE.search(label) and "/" in amount)):
                other.append(amount)
        elif len(row) == 1:
            if not title and not came and not went and not _PART_ONLY.match(label):
                title = label
            elif _IN.search(label) and len(label) < 30:
                part = "in"
            elif _OUT.search(label) and len(label) < 30:
                part = "out"
            else:
                words.append(label)
        else:  # headings
            heads = {c: str(v) for c, v in ((1, label), (col, amount), *others) if v not in (None, "")}
            if any(sums(v) or not (_COLUMN.match(v) or _IN.search(v) or _OUT.search(v)) for v in heads.values()):
                return None
            kind = next((c for c, v in heads.items() if v.strip().casefold() in ("type", "kind", "in or out", "in/out")), kind)
            note = next((c for c, v in heads.items() if re.match(r"(?i)\s*(?:notes?|comments?)", v)), note)
            signs += " ".join(heads.values())
            if not kind:
                part = "in" if _IN.search(label) else "out" if _OUT.search(label) and part else part
    if not came or len(went) < 3 or len(went) > 40:
        return None
    from openpyxl.utils import get_column_letter

    # Whatever it is called, a sum over everything that goes out is the total, or what is left. Any
    # other is one of its own that would be lost (tax to set aside), and the sheet stays as it is.
    letter = get_column_letter(col)
    if any((rows := _rows_added(f, letter)) is None or not out_rows <= rows for f in other):
        return None
    cents = any(not float(v).is_integer() for _, v, _ in (*came, *went))
    sign = next((x for x in ("$", "\u20ac", "\u00a3") if x in shape + signs), "")
    return {"came": came, "went": went, "title": title, "lines": words, "shape": f"{sign}#,##0" + (".00" if cents else "")}


def budget(ws: Any, head: int, last: int, name: str, look: Palette = PLAIN) -> bool:
    """What comes in, what goes out and what is left, across the top; where it goes, drawn; and the
    two lists they change, with sums of their own."""
    from openpyxl.chart import BarChart, Reference
    from openpyxl.formatting.rule import CellIsRule
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    said = " ".join(str(v) for r in range(1, min(last, head + 1) + 1) for v in _filled(ws, r))
    if not re.search(r"(?i)\bbudget|\bexpens|\bspending", f"{name} {ws.title} {said}") or ws.max_column > 7 or last > 70 or _drawn_on(ws) or _read_elsewhere(ws):
        return False
    got = _money_rows(ws, last)
    if got is None:
        return False
    came, went, shape = got["came"], got["went"], got["shape"]
    ws = _clean(ws)
    solid = lambda color: PatternFill("solid", fgColor=color)  # noqa: E731
    _title(ws, 1, got["title"] or name, 10, look, big=True)
    _title(ws, 2, "Change any amount and everything else follows.", 10, look, big=False)
    for r, tall in ((3, 8), (4, 22), (5, 36), (6, 3), (7, 14)):
        ws.row_dimensions[r].height = tall
    for letter, w in zip("ABCDEFGHIJ", (28, 16, 16, 26, 3, 14, 14, 14, 14, 14), strict=True):
        ws.column_dimensions[letter].width = w

    r, rule = 8, Side(style="thin", color=look.rule)
    spans = []
    for heading, rows in (("Coming in", came), ("Going out", went)):
        for c, text in enumerate((heading, "Amount", "Share of income", "Notes"), 1):
            cell = ws.cell(r, c, text)
            cell.fill, cell.font = solid(look.ink), Font(bold=True, size=11, color="FFFFFF")
            cell.alignment = Alignment(horizontal="right" if c in (2, 3) else "center" if c == 4 else "left", vertical="center", indent=0 if c == 4 else 1)
        ws.row_dimensions[r].height = 27
        spans.append((r + 1, r + len(rows)))
        for k, (label, amount, note) in enumerate(rows, 1):
            at = r + k
            ws.cell(at, 1, label), ws.cell(at, 2, amount), ws.cell(at, 4, note or None)
            ws.row_dimensions[at].height = 23
            for c in range(1, 5):
                cell = ws.cell(at, c)
                if k % 2 == 0:
                    cell.fill = solid(look.soft)
                cell.border = Border(bottom=rule)
                cell.alignment = Alignment(horizontal="right" if c in (2, 3) else "left", vertical="center", indent=1, wrap_text=c == 4)
        r += len(rows) + 1
    (in1, in2), (out1, out2) = spans
    # The sums, in the forms ledger_results.py works out too, so a PC with no office app shows them.
    total, left = r, r + 1
    ws.cell(total, 1, "Total going out"), ws.cell(total, 2, f"=SUM(B{out1}:B{out2})")
    ws.cell(left, 1, "Left over"), ws.cell(left, 2, f"=A5-B{total}")
    tint = mix(look.accent, "FFFFFF", 0.84)
    for at in (total, left):
        ws.row_dimensions[at].height = 25
        for c in range(1, 5):
            cell, same = ws.cell(at, c), Side(style="thin", color=tint)  # some apps draw a line where none is named
            cell.fill, cell.font = solid(tint), Font(bold=True, size=11, color=look.ink)
            cell.border = Border(left=same, right=same, top=same, bottom=same)
            cell.alignment = Alignment(horizontal="right" if c in (2, 3) else "left", vertical="center", indent=1)
    for at in (*range(in1, in2 + 1), *range(out1, left + 1)):
        ws.cell(at, 2).number_format = shape
        if at >= out1 and any(v for _, v, _ in came):
            ws.cell(at, 3, f"=B{at}/$A$5").number_format = "0%"

    tiles = (("Coming in", f"=SUM(B{in1}:B{in2})", 1, 1), ("Going out", f"=SUM(B{total})", 2, 4), ("Left over", f"=SUM(B{left})", 6, 10))
    for label, sum_, a, b in tiles:
        for at, v in ((4, label), (5, sum_)):
            for c in range(a, b + 1):
                ws.cell(at, c).fill = solid(look.soft)
                ws.cell(6, c).fill = solid(look.accent)  # the line under it: a row of its own
            cell = ws.cell(at, a, v)
            cell.font = Font(size=10, color=look.muted) if at == 4 else Font(bold=True, size=20, color=look.ink)
            cell.alignment = Alignment(horizontal="left", vertical="bottom" if at == 4 else "center", indent=1)
            if b > a:
                ws.merge_cells(start_row=at, start_column=a, end_row=at, end_column=b)
        ws.cell(5, a).number_format = shape
    ws.conditional_formatting.add("F5", CellIsRule(operator="lessThan", formula=["0"], font=Font(color="B3261E", bold=True)))
    # Bars, not a pie: a small bill is still a bar with its figure beside it.
    bars = BarChart()
    bars.type = "bar"
    bars.width, bars.height = 14.6, max(7.4, min(22, 0.82 * (left - 7)))
    bars.add_data(Reference(ws, min_col=2, min_row=out1, max_row=out2), titles_from_data=False)
    bars.set_categories(Reference(ws, min_col=1, min_row=out1, max_row=out2))
    dress_chart(bars, "Where it goes", look=look)
    bars.x_axis.scaling.orientation = "maxMin"  # in the table's own order, from the top
    bars.x_axis.txPr = _rich(11, look.ink)
    bars.y_axis.delete, bars.y_axis.majorGridlines = True, None  # each bar says its figure
    ws.add_chart(bars, "F8")
    foot = left
    for line in got["lines"][:4]:
        foot += 1
        _title(ws, foot, line, 4, look, big=False)
    _page(ws, 10, max(foot, 8 + int(bars.height * 1.25)))
    return True


# ------------------------------------------------------------------------------ a checklist
_TICKED = re.compile(r"(?i)^\W*(?:packed|done|completed?|bought|got it|checked?|ticked?|finished|ready)\b")
_COUNTS = re.compile(r"(?i)^=.*\bCOUNT(?:IFS?|A|BLANK)?\(")
_HOW_TO = re.compile(r"(?i)\b(?:tick|check|mark|type|enter|updates? (?:automatically|by itself)|count above)\b")  # said by the boxes themselves
_GROUP = re.compile(r"(?i)^\W*(?:categor(?:y|ies)|group|section|area|room|aisle|type)\W*$")
_NOT_YET = ("", "no", "n", "false", "\u2610", "[ ]", "to do", "not yet", "pending")
BOX, TICK = "\u2610", "\u2611"


def checklist(ws: Any, head: int, last: int, name: str, look: Palette = PLAIN) -> bool:
    """Things to tick off, under the heading each belongs to, with how many are done at the top. A
    box is ticked from its own list of two, and what is ticked is struck through."""
    from openpyxl.formatting.rule import FormulaRule
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    over = _above(ws, head, but=_COUNTS)
    over = [v for v in over if not _HOW_TO.search(v)] if over is not None else None
    heads = {c: str(v).strip() for c in range(1, ws.max_column + 1) if (v := ws.cell(head, c).value) not in (None, "")}
    tick = next((c for c, v in heads.items() if _TICKED.match(v)), 0)
    if over is None or not tick or not 2 <= len(heads) <= 7 or last - head > 150 or _drawn_on(ws) or _read_elsewhere(ws):
        return False
    group = next((c for c, v in heads.items() if _GROUP.match(v)), 0)
    # Chores with a day each belong under their day: that is what they are looked up by.
    when = next((c for c in heads if c != tick and (d := [str(v) for r in range(head + 1, last + 1) if (v := ws.cell(r, c).value) not in (None, "")]) and len(d) > 2 and all(_DAY.match(x) and len(x) < 12 for x in d)), 0)
    group = when or group
    kept = [c for c in heads if c not in (tick, group)]
    rows, notes = [], []
    for r in range(head + 1, last + 1):
        said = _filled(ws, r)
        if not said:
            continue
        if any(isinstance(v, str) and v.startswith("=") for v in said):
            if len(said) <= 3 and r >= last - 3:
                continue  # its own count of what is done: there is one at the top
            return False
        if len(said) == 1 and (not kept or ws.cell(r, kept[0]).value in (None, "") or (rows and not _filled(ws, r - 1))):
            notes.append(str(said[0]))
            continue
        if str(ws.cell(r, tick).value if ws.cell(r, tick).value is not None else "").strip().casefold() not in _NOT_YET:
            return False  # already being used
        rows.append((str(ws.cell(r, group).value or "").strip() if group else "", [ws.cell(r, c).value for c in kept]))
    if not kept or len(rows) < 3:
        return False
    names = [heads[c] for c in kept]
    done = re.sub(r"\s*[(\[].*$", "", heads[tick]).strip().lower()
    ws = _clean(ws)
    wide = len(kept) + 1
    solid = lambda color: PatternFill("solid", fgColor=color)  # noqa: E731
    thin = Side(style="thin", color=look.rule)
    for c in range(1, wide + 1):
        cells = [str(row[c - 2] or "") for _, row in rows] if c > 1 else []
        ws.column_dimensions[get_column_letter(c)].width = 7 if c == 1 else max(12 if c > 2 else 34, min(46, max([len(names[c - 2]), *map(len, cells)]) + 5))
    _title(ws, 1, over[0] if over else name, wide, look, big=True)
    ws.row_dimensions[2].height, ws.row_dimensions[3].height = 21, 8
    r, boxes = 4, []
    parts = list(dict.fromkeys(g for g, _ in rows))
    if when:
        parts.sort(key=lambda g: ("mon", "tue", "wed", "thu", "fri", "sat", "sun").index(g[:3].lower()) if _DAY.match(g) else 7)
        rows.sort(key=lambda row: parts.index(row[0]))
    for i, part in enumerate(parts):
        for c in range(1, wide + 1):
            cell = ws.cell(r, c, (part or names[0]) if c == 1 else names[c - 2] if i == 0 and c > 2 else None)
            cell.fill, cell.font = solid(look.accent if part else look.ink), Font(bold=True, size=11, color="FFFFFF")
            cell.alignment = Alignment(horizontal="left" if c == 1 else "center", vertical="center", indent=1 if c == 1 else 0)
        ws.row_dimensions[r].height = 25
        for own, values in rows:
            if own != part:
                continue
            r += 1
            boxes.append(r)
            ws.cell(r, 1, BOX).font = Font(size=15, color=look.accent)
            for c, v in enumerate(values, 2):
                ws.cell(r, c, v).font = Font(size=11, color="1F2937")
            for c in range(1, wide + 1):
                cell = ws.cell(r, c)
                cell.border = Border(bottom=thin)
                cell.alignment = Alignment(horizontal="left" if c == 2 else "center", vertical="center", wrap_text=c > 1)
            ws.row_dimensions[r].height = 23 + 15 * (max((len(str(v or "")) // 44 for v in values), default=0))
        r += 1
    foot = r - 1
    where = f"A{boxes[0]}:{get_column_letter(wide)}{foot}"
    ws["A2"] = f'=COUNTIF(A{boxes[0]}:A{foot},"{TICK}")&" of {len(boxes)} {done}"'
    ws["A2"].font, ws["A2"].alignment = Font(bold=True, size=12, color=look.accent), Alignment(vertical="center")
    pick = DataValidation(type="list", formula1=f'"{BOX},{TICK}"', allow_blank=True)
    for at in boxes:
        pick.add(f"A{at}")
    ws.add_data_validation(pick)
    ws.conditional_formatting.add(where, FormulaRule(formula=[f'$A{boxes[0]}="{TICK}"'], font=Font(strike=True, color="8A94A6"), fill=PatternFill(bgColor="F1F5F4", fill_type="solid")))
    for line in notes[:3]:
        foot += 1
        _title(ws, foot, line, wide, look, big=False)
    ws.freeze_panes = "A4"
    _page(ws, wide, foot)
    ws.page_setup.orientation = "portrait"
    return True


def design(ws: Any, head: int, last: int, name: str, look: Palette = PLAIN) -> bool:
    """One of the shapes above, when this sheet plainly is one. False: nothing was changed."""
    return any(shape(ws, head, last, name, look) for shape in (week, days_down, month, budget, checklist))


def about(path: Any) -> str:
    """What is in a workbook Pyxi just made, in one sentence for its card ("" when it can't tell).
    Live, 24 December, under "Your spreadsheet is ready": "Renamed the sheet Sheet to Weekly
    schedule; set 78 cells on Weekly schedule; set 7 cells on Weekly schedule (x2)"."""
    import openpyxl

    try:
        wb = openpyxl.load_workbook(path, data_only=True)
    except Exception:
        return ""
    if len(wb.worksheets) > 1:
        names = [ws.title for ws in wb.worksheets]
        return f"{len(names)} sheets: {', '.join(names[:5])}{' and more' if len(names) > 5 else ''}."
    ws = wb.active
    if ws["A4"].value == "Coming in" and all(isinstance(ws.cell(5, c).value, (int, float)) for c in (1, 2)):
        left = next((c for c in ws[5][2:] if isinstance(c.value, (int, float))), None)
        sign = "$" if "$" in str(ws["A5"].number_format) else ""
        say = lambda v: f"{'-' if v < 0 else ''}{sign}{abs(v):,.0f}" if float(v).is_integer() else f"{'-' if v < 0 else ''}{sign}{abs(v):,.2f}"  # noqa: E731
        over = f", {say(left.value)} left over" if left is not None else ""
        return f"{say(ws['A5'].value)} coming in, {say(ws['B5'].value)} going out{over}. Change any amount and the rest follows."
    if str(ws["A1"].value or "").lower() in ("invoice", "quote", "estimate", "receipt") and str(ws["A4"].value or "").upper() in ("BILL TO", "FOR"):
        beside = {str(row[2].value or "").lower(): row[3] for row in ws.iter_rows(min_col=1, max_col=4)}
        due = next((c for label, c in beside.items() if label.startswith("total")), None)
        sign = next((x for x in re.findall(r'"([^"]{1,4})"|([$\u20ac\u00a3])', str(due.number_format))), ("", "")) if due is not None else ("", "")
        total = f", {''.join(sign)}{due.value:,.2f}" if due is not None and _figure(due.value) else ""
        by = f", due {beside['due'].value}" if beside.get("due") is not None and beside["due"].value else ""
        return f"{str(ws['A1'].value).capitalize()} for {ws['A5'].value}{total}{by}."
    for r in range(1, min(ws.max_row, 8) + 1):
        if days := _month_days(ws, r):
            named = [str(v) for at in range(r + 1, ws.max_row + 1) if (v := ws.cell(at, 1).value) and not _TOTAL.search(str(v)) and not _DONE.match(str(v))]
            return f"{len(named)} to tick off each day for {days} days: {', '.join(named[:4])}{' and more' if len(named) > 4 else ''}." if named else ""
    boxes = sum(1 for c in ws["A"] if c.value in (BOX, TICK))
    if boxes:
        parts = [str(ws.cell(r, 1).value) for r in range(4, ws.max_row) if ws.cell(r + 1, 1).value in (BOX, TICK) and ws.cell(r, 1).value not in (BOX, TICK)]
        return f"{boxes} things to tick off" + (f": {', '.join(parts[:5])}{' and more' if len(parts) > 5 else ''}." if len(parts) > 1 else ".")
    rows = [[v for v in row if v not in (None, "")] for row in ws.iter_rows(values_only=True)]
    at = next((i for i, row in enumerate(rows[:20]) if len(row) > 1), None)
    if at is None:
        return ""
    heads = [str(v).strip() for v in rows[at]]
    if sum(bool(_DAY.match(h)) for h in heads) >= 5:
        things = list(dict.fromkeys(str(v).strip() for row in rows[at + 1 :] for v in row if not _CLOCK.match(str(v)) and not _PART.match(str(v))))
        named = ", ".join(things[:4]) + (" and more" if len(things) > 4 else "")
        return f"Your week, {heads[1]} to {heads[-1]}: {named}." if things else ""
    count = sum(1 for row in rows[at + 1 :] if row)
    return f"{count} row{'' if count == 1 else 's'}, with {', '.join(heads[:5])}{' and more' if len(heads) > 5 else ''}."
