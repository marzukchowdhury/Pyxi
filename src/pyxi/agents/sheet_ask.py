"""Questions about a spreadsheet, answered by adding it up in code.

"What's the total revenue?", "which rep sold the most?", "how many orders are unpaid and what
are they worth?", "are there duplicates?", "which month was best?". The model says what is
being asked as a small query; every number in the answer is worked out here from the cells.
A model that reads 240 rows and adds them in its head is wrong often enough to be useless,
and when it could only see the 50 rows on screen it could not answer at all.

A query (all but ``op`` optional):

    {"op": "sum" | "average" | "min" | "max" | "count" | "duplicates" | "problems" | "rows" | "columns",
     "value": "Revenue"            a column's heading or letter, or arithmetic on headings in
                                   square brackets: "[Units]*[Unit price]*(1-[Discount %]/100)"
     "by": "Region"                group the answer by this column
     "period": "month"             when ``by`` is a date column: week, month, quarter, year or weekday
     "where": [{"column": "Paid", "is": "No"}, {"column": "Revenue", "over": 1000}]
     "columns": ["Order ID"]       for duplicates: what makes two rows the same (default: all)
     "top": 5                      only the biggest groups (or, for rows, the first so many)
     "lowest": true                rank the groups from the smallest ("which month was worst?")
     "without_duplicates": true    leave repeated rows out
     "sheet": "Orders"}

What the answer always says: how many rows it read, and anything in the data that changes the
figure (rows repeated, a number typed as text, an empty cell, a formula that could not be
worked out). Headings that differ only in capitals or spaces are one group, and it says so.
"""

from __future__ import annotations

import csv
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from pyxi.agents.sheet_calc import Calc, CellError, Unknown, number

SHEETS = (".xlsx", ".xlsm", ".csv")
MAX_LINES = 14  # groups read out before "and N more"
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


class AskError(ValueError):
    """The question can't be answered as asked: a plain sentence for the model to pass on."""


@dataclass
class Table:
    name: str  # the file's name
    sheet: str
    headings: list[str]
    rows: list[list[Any]]  # values, formulas worked out; None for a cell that could not be
    first_row: int  # the sheet row of the first data row
    unknown: dict[int, int] = field(default_factory=dict)  # column index -> cells not worked out
    why_unknown: str = ""
    letters: list[str] = field(default_factory=list)


def _letter(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, rem = divmod(i - 1, 26)
        s = chr(65 + rem) + s
    return s


def _key(s: Any) -> str:
    return re.sub(r"[^a-z0-9%]+", "", str(s or "").casefold())


def load(path: Path, sheet: str = "") -> Table:
    """The table in a workbook or a CSV: its headings and its rows, formulas worked out."""
    path = Path(path)
    if path.suffix.lower() not in SHEETS:
        raise AskError(f"{path.name} isn't a spreadsheet I can add up (.xlsx or .csv).")
    if path.suffix.lower() == ".csv":
        with path.open(newline="", encoding="utf-8-sig", errors="replace") as f:
            grid = [row for row in csv.reader(f)]
        grid = [[_typed(v) for v in row] for row in grid if any(str(v).strip() for v in row)]
        if not grid:
            raise AskError(f"{path.name} is empty.")
        heads = [str(h).strip() for h in grid[0]]
        width = len(heads)
        rows = [(r + [None] * width)[:width] for r in grid[1:]]
        return Table(path.name, "", heads, rows, 2, letters=[_letter(i) for i in range(width)])
    from openpyxl import load_workbook

    wb = load_workbook(path)
    try:
        stored = load_workbook(path, data_only=True)
    except Exception:
        stored = None
    if sheet:
        match = next((n for n in wb.sheetnames if _key(n) == _key(sheet)), None)
        if match is None:
            raise AskError(f"There's no sheet called {sheet!r} in {path.name}. It has: {', '.join(wb.sheetnames)}.")
        ws = wb[match]
    else:  # the one with the most rows of data: a "Summary" tab in front must not hide the table
        ws = max(wb.worksheets, key=lambda w: (w.max_row or 0) * min(w.max_column or 0, 30))
    calc = Calc(wb, stored)
    top = 1
    for r in range(1, min(ws.max_row, 25) + 1):
        if sum(1 for c in range(1, ws.max_column + 1) if ws.cell(r, c).value not in (None, "")) >= 2:
            top = r
            break
    width = ws.max_column
    while width > 1 and all(ws.cell(r, width).value in (None, "") for r in range(top, min(ws.max_row, top + 200) + 1)):
        width -= 1
    heads = [str(ws.cell(top, c).value or "").strip() or f"Column {_letter(c - 1)}" for c in range(1, width + 1)]
    table = Table(path.name, ws.title, heads, [], top + 1, letters=[_letter(i) for i in range(width)])
    for r in range(top + 1, ws.max_row + 1):
        raw = [ws.cell(r, c).value for c in range(1, width + 1)]
        if all(v in (None, "") for v in raw):
            continue
        row: list[Any] = []
        for c in range(1, width + 1):
            try:
                row.append(calc.value(ws, r, c))
            except (Unknown, CellError) as exc:
                row.append(None)
                table.unknown[c - 1] = table.unknown.get(c - 1, 0) + 1
                table.why_unknown = table.why_unknown or str(exc)
        # A totals row under the table ("Total", then sums) is not one of its records.
        first = str(raw[0] or "").strip().casefold()
        if first.startswith(("total", "grand total", "sum", "subtotal")) or (
            sum(1 for v in raw if isinstance(v, str) and v.upper().startswith(("=SUM(", "=SUBTOTAL("))) >= 1
            and sum(1 for v in raw if v not in (None, "")) <= max(2, width // 2)
        ):
            continue
        table.rows.append(row)
    return table


def _typed(v: str) -> Any:
    s = v.strip()
    if not s:
        return None
    n = number(s.strip("()")) if re.fullmatch(r"[-+($€£]?\s*[\d,]*\.?\d+\s*\)?%?", s) else None
    if n is not None:
        return -n if s.startswith("(") else (int(n) if n == int(n) and "." not in s else n)
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%Y/%m/%d", "%d-%b-%Y", "%b %d, %Y"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    return s


# ------------------------------------------------------------------------------ columns
def column(table: Table, said: Any) -> int:
    """Which column they mean: its heading (capitals and punctuation aside), or its letter."""
    want = str(said or "").strip()
    if not want:
        raise AskError("Which column? " + _columns_said(table))
    keys = [_key(h) for h in table.headings]
    k = _key(want)
    if k in keys:
        return keys.index(k)
    if re.fullmatch(r"[A-Za-z]{1,2}", want) and want.upper() in table.letters:
        return table.letters.index(want.upper())
    close = [i for i, h in enumerate(keys) if k and (h.startswith(k) or k.startswith(h) or k in h)]
    if len(close) == 1:
        return close[0]
    raise AskError(f"There's no column called {want!r}. " + _columns_said(table))


def _columns_said(table: Table) -> str:
    return "The columns are: " + ", ".join(f"{h} ({ltr})" for h, ltr in zip(table.headings, table.letters, strict=True)) + "."


_BRACKET = re.compile(r"\[([^\]]+)\]")
_CLOCK = re.compile(r"(?i)^\s*(\d{1,3}):(\d{2})(?::(\d{2}))?\s*([ap])?\.?\s?m?\.?\s*$")


def hours(v: Any) -> float | None:
    """A time of day or a length of time as hours: 08:30 is 8.5, "5:15 pm" 17.25. None for
    anything else. A timesheet is mostly these, and [End]-[Start] is what is asked of it."""
    if isinstance(v, datetime):
        return v.hour + v.minute / 60 + v.second / 3600 if v.year < 1901 else None
    if isinstance(v, time):
        return v.hour + v.minute / 60 + v.second / 3600
    if isinstance(v, timedelta):
        return v.total_seconds() / 3600
    if isinstance(v, str) and (m := _CLOCK.match(v)):
        h, half = int(m.group(1)), (m.group(4) or "").lower()
        if int(m.group(2)) > 59 or (half and not 1 <= h <= 12):
            return None
        if half:
            h = h % 12 + (12 if half == "p" else 0)
        return h + int(m.group(2)) / 60 + int(m.group(3) or 0) / 3600
    return None


def values(table: Table, said: str) -> tuple[list[float | None], list[str], str]:
    """One number for each row: a column, or arithmetic on columns named in [brackets].
    Returns (values, notes about what was read oddly, what it is called)."""
    notes: list[str] = []
    if not _BRACKET.search(said or ""):
        i = column(table, said)
        out: list[float | None] = []
        as_text = blank = words = clock = 0
        for row in table.rows:
            v = row[i]
            if v is None or v == "":
                out.append(None)
                blank += 1
            elif isinstance(v, bool):
                out.append(None)
                words += 1
            elif isinstance(v, int | float):
                out.append(float(v))
            elif isinstance(v, str) and number(v) is not None:
                out.append(number(v))
                as_text += 1
            elif (h := hours(v)) is not None:
                out.append(h)
                clock += 1
            else:
                out.append(None)
                words += 1
        name = table.headings[i]
        lost = table.unknown.get(i, 0)
        if lost:
            notes.append(f"{lost} cell{'s' if lost != 1 else ''} in {name} hold a formula I couldn't work out ({table.why_unknown}), so {'they are' if lost != 1 else 'it is'} left out.")
            blank -= lost
        if as_text:
            notes.append(f"{as_text} number{'s' if as_text != 1 else ''} in {name} {'are' if as_text != 1 else 'is'} typed as text; I counted {'them' if as_text != 1 else 'it'}, but a SUM in the sheet would skip {'them' if as_text != 1 else 'it'}.")
        if clock:
            notes.append(f"{name} holds times; they are counted in hours (7:30 is 7.5).")
        if blank > 0:
            notes.append(f"{blank} row{'s have' if blank != 1 else ' has'} nothing in {name}.")
        if words:
            notes.append(f"{words} row{'s have' if words != 1 else ' has'} words, not a number, in {name}.")
        return out, notes, name
    # Arithmetic: each [Heading] becomes that row's value; the rest is plain arithmetic.
    cols = {m.group(1): column(table, m.group(1)) for m in _BRACKET.finditer(said)}
    timed = any(hours(row[i]) is not None and number(row[i]) is None for i in cols.values() for row in table.rows[:20])
    if timed:  # the sheet-formula habit of days times 24: here they are hours already
        said = re.sub(r"\*\s*24(?:\.0*)?(?![\d.])", "", said)
    rest = _BRACKET.sub("0", said)
    # No powers: "9^9^9^9" is plain arithmetic that never finishes, and nothing asked of a
    # sheet's rows needs one. Nor a number long enough to be one in disguise.
    if not re.fullmatch(r"[\d\s.+\-*/()%]*", rest) or "**" in rest or re.search(r"\d{16,}", rest) or len(said) > 400:
        raise AskError("I can only do plain arithmetic on columns there: + - * / and brackets.")
    out = []
    odd: dict[str, int] = {}
    for row in table.rows:
        missing = False

        def cell(m: re.Match[str], row: list[Any] = row) -> str:
            nonlocal missing
            v = row[cols[m.group(1)]]
            n = 0.0 if v in (None, "") else number(v) if not isinstance(v, datetime | date) else None
            if n is None and (n := hours(v)) is not None:
                odd["time:"] = odd.get("time:", 0) + 1
                return f"({n!r})"
            if v in (None, ""):
                odd[f"empty:{m.group(1)}"] = odd.get(f"empty:{m.group(1)}", 0) + 1
            elif isinstance(v, str) and n is not None:
                odd[f"text:{m.group(1)}"] = odd.get(f"text:{m.group(1)}", 0) + 1
            if n is None:
                missing = True
                return "0"
            return f"({n!r})"

        expr = _BRACKET.sub(cell, said)
        expr = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", expr)
        if missing:
            out.append(None)
            continue
        try:
            got = eval(expr, {"__builtins__": {}}, {})
            out.append(float(got))
        except ZeroDivisionError:
            out.append(None)
        except Exception:
            raise AskError("I couldn't work that arithmetic out. Use column names in [square brackets] with + - * / between them.") from None
    for k, n in odd.items():
        kind, name = k.split(":", 1)
        if kind == "time":
            below = sum(1 for v in out if v is not None and v < 0)
            if below:
                notes.append(f"{below} row{'s come' if below != 1 else ' comes'} out below zero: check the times there (a shift past midnight?).")
        elif kind == "empty":
            notes.append(f"{n} row{'s have' if n != 1 else ' has'} nothing in {name}: counted as 0.")
        else:
            notes.append(f"{n} number{'s' if n != 1 else ''} in {name} {'are' if n != 1 else 'is'} typed as text; I counted {'them' if n != 1 else 'it'}.")
    lost = sum(1 for v in out if v is None)
    if lost:
        notes.append(f"{lost} row{'s' if lost != 1 else ''} couldn't be worked out and {'are' if lost != 1 else 'is'} left out.")
    return out, notes, "hours" if timed else " ".join(re.sub(r"[\[\]]", "", said).split())


# ------------------------------------------------------------------------------ rows
def _norm(v: Any) -> Any:
    if isinstance(v, str):
        return " ".join(v.split()).casefold()
    if isinstance(v, float) and v == int(v):
        return int(v)
    if isinstance(v, datetime):
        return v.date() if (v.hour, v.minute, v.second) == (0, 0, 0) else v
    return v


def duplicates(table: Table, cols: list[int] | None = None) -> dict[int, int]:
    """row index -> the index of the first row it repeats (only rows that repeat an earlier one)."""
    seen: dict[tuple, int] = {}
    out: dict[int, int] = {}
    for i, row in enumerate(table.rows):
        key = tuple(_norm(row[c]) for c in (cols if cols is not None else range(len(row))))
        if all(k in (None, "") for k in key):
            continue
        if key in seen:
            out[i] = seen[key]
        else:
            seen[key] = i
    return out


_TESTS = ("is", "is_not", "over", "under", "at_least", "at_most", "contains", "blank", "between", "before", "after", "on")


def _when(v: Any) -> datetime | None:
    if isinstance(v, datetime):
        return v
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day)
    if isinstance(v, str):
        got = _typed(v)
        return got if isinstance(got, datetime) else None
    return None


def keep(table: Table, where: Any, computed: dict[str, list[float | None]] | None = None) -> tuple[list[bool], list[str]]:
    """Which rows pass every condition, and the conditions in words."""
    flags = [True] * len(table.rows)
    said: list[str] = []
    for cond in where if isinstance(where, list) else [where] if where else []:
        if not isinstance(cond, dict):
            continue
        name = str(cond.get("column") or "")
        tests = [t for t in _TESTS if t in cond or t.replace("_", " ") in cond]
        if not tests:
            raise AskError(f"The condition on {name or 'a column'} needs one of: is, is_not, over, under, at_least, at_most, contains, blank, between, before, after, on.")
        test = tests[0]
        want = cond.get(test, cond.get(test.replace("_", " ")))
        if computed and name in computed:
            col_vals: list[Any] = list(computed[name])
            shown = name
        else:
            i = column(table, name)
            col_vals = [row[i] for row in table.rows]
            shown = table.headings[i]
        said.append(f"{shown} {test.replace('_', ' ')} {want}" if test != "blank" else f"{shown} is {'empty' if want is not False else 'filled in'}")
        for r, v in enumerate(col_vals):
            if not flags[r]:
                continue
            flags[r] = _passes(v, test, want)
    return flags, said


def _passes(v: Any, test: str, want: Any) -> bool:
    if test == "blank":
        empty = v in (None, "")
        return empty if want is not False else not empty
    if test in ("before", "after", "on"):
        a, b = _when(v), _when(want if not isinstance(want, int | float) else str(want))
        if a is None or b is None:
            return False
        return a < b if test == "before" else a > b if test == "after" else a.date() == b.date()
    if test in ("over", "under", "at_least", "at_most", "between"):
        n = number(v) if not isinstance(v, datetime | date) and v not in (None, "") else None
        if n is None:
            return False
        if test == "between":
            lo, hi = (number(x) for x in ([*list(want), None, None])[:2]) if isinstance(want, list | tuple) else (None, None)
            return lo is not None and hi is not None and lo <= n <= hi
        w = number(want)
        if w is None:
            return False
        return {"over": n > w, "under": n < w, "at_least": n >= w, "at_most": n <= w}[test]
    wants = want if isinstance(want, list) else [want]
    if test == "contains":
        return any(_norm(str(w)) in str(_norm(v) if v is not None else "") for w in wants)
    hit = False
    for w in wants:
        nv, nw = number(v) if isinstance(v, int | float | str) and v != "" else None, number(w) if w not in (None, "") else None
        if nv is not None and nw is not None and not isinstance(v, bool):
            hit = hit or math.isclose(nv, nw, rel_tol=0, abs_tol=1e-9)
        elif isinstance(w, bool) or str(w).strip().casefold() in ("true", "false", "yes", "no"):
            yes = {"true": True, "yes": True, "y": True, "false": False, "no": False, "n": False}
            a = yes.get(str(v).strip().casefold()) if v is not None else None
            b = w if isinstance(w, bool) else yes.get(str(w).strip().casefold())
            hit = hit or (a is not None and a == b) or _norm(str(v if v is not None else "")) == _norm(str(w))
        else:
            hit = hit or _norm(str(v if v is not None else "")) == _norm(str(w))
    return hit if test == "is" else not hit


# ------------------------------------------------------------------------------ answers
def fmt(n: float) -> str:
    if abs(n - round(n)) < 5e-7:
        return f"{round(n):,}"
    return f"{n:,.2f}"


def _group_key(v: Any, period: str) -> tuple[Any, str] | None:
    """(what to sort by, what to call it) for one row's group."""
    if period:
        d = _when(v)
        if d is None:
            return None
        if period == "year":
            return (d.year,), str(d.year)
        if period == "quarter":
            q = (d.month - 1) // 3 + 1
            return (d.year, q), f"Q{q} {d.year}"
        if period == "week":
            first = d.date() - timedelta(days=d.weekday()) if isinstance(d, datetime) else d - timedelta(days=d.weekday())
            return (first.year, first.month, first.day), f"Week of {first.day} {MONTHS[first.month - 1][:3]}"
        if period == "weekday":
            return (d.weekday(),), DAYS[d.weekday()]
        return (d.year, d.month), f"{MONTHS[d.month - 1]} {d.year}"
    if v in (None, ""):
        return ("",), "(blank)"
    if isinstance(v, datetime | date):
        return (str(v),), f"{v:%Y-%m-%d}"
    if isinstance(v, float) and v == int(v):
        v = int(v)
    return (_norm(v),), str(v) if not isinstance(v, str) else " ".join(v.split())


@dataclass
class Answer:
    headline: str  # the one line that answers them
    lines: list[str] = field(default_factory=list)  # the breakdown, when there is one
    notes: list[str] = field(default_factory=list)  # what in the data changes the figure
    read: str = ""  # "242 rows of Orders in sales.xlsx"
    big: str = ""  # the number to show large, when it isn't the headline's last one

    @property
    def figure(self) -> str:
        """The headline's own number ("2,130"), for a card that shows it large ('' if none)."""
        if self.big:
            return self.big
        found = re.findall(r"-?\d[\d,]*(?:\.\d+)?", self.headline.split(":")[-1])
        return found[-1] if found else ""

    def text(self) -> str:
        return "\n".join([self.headline, *self.lines, *(f"Note: {n}" for n in self.notes), self.read]).strip()


def ask(path: Path, query: dict[str, Any]) -> Answer:
    """Answer one query about the table in this file. Raises AskError with a plain sentence."""
    table = load(Path(path), str(query.get("sheet") or ""))
    op = str(query.get("op") or "").strip().lower().replace("total", "sum").replace("mean", "average").replace("avg", "average")
    where_sheet = f"{len(table.rows):,} rows" + (f" of {table.sheet}" if table.sheet else "") + f" in {table.name}"
    if not table.rows:
        raise AskError(f"I found headings but no rows under them in {table.name}.")
    if op == "columns":
        return Answer(_columns_said(table), read=f"I read {where_sheet}.")
    notes: list[str] = []
    exact = duplicates(table)
    if op == "duplicates":
        cols = [column(table, c) for c in query.get("columns") or []] or None
        dup = duplicates(table, cols)
        on = " and ".join(table.headings[c] for c in cols) if cols else "every column"
        if not dup:
            return Answer(f"No duplicates: no two rows match on {on}.", read=f"I read {where_sheet}.")
        lines = []
        for i, first in list(dup.items())[:MAX_LINES]:
            row = table.rows[i]
            label = str(row[cols[0]] if cols else row[0])
            lines.append(f"Row {i + table.first_row} repeats row {first + table.first_row} ({label})")
        if len(dup) > MAX_LINES:
            lines.append(f"and {len(dup) - MAX_LINES} more")
        n = len(dup)
        return Answer(f"{n} duplicate row{'s' if n != 1 else ''}, matching on {on}.", lines, read=f"I read {where_sheet}.")
    if op == "problems":
        return _problems(table, exact, where_sheet)
    value_said = str(query.get("value") or "").strip()
    vals: list[float | None] | None = None
    name = ""
    computed: dict[str, list[float | None]] = {}
    if value_said:
        vals, vnotes, name = values(table, value_said)
        called = " ".join(str(query.get("called") or "").split())[:40]
        if called and _BRACKET.search(value_said):
            name = called
        notes += vnotes
        computed[value_said] = vals
        computed[name] = vals
    flags, conds = keep(table, query.get("where"), computed)
    skip_dups = bool(query.get("without_duplicates"))
    if skip_dups:
        flags = [f and i not in exact for i, f in enumerate(flags)]
    picked = [i for i, f in enumerate(flags) if f]
    cond_said = (" where " + " and ".join(conds)) if conds else ""
    dup_in = [i for i in picked if i in exact]
    if op == "rows":
        n = len(picked)
        top = int(query.get("top") or 12)
        lines = []
        for i in picked[:top]:
            row = table.rows[i]
            bits = [f"{h}: {_show(v)}" for h, v in zip(table.headings, row, strict=True) if v not in (None, "")][:6]
            if vals is not None and vals[i] is not None and name not in table.headings:
                bits.append(f"{name}: {fmt(vals[i])}")
            lines.append(f"Row {i + table.first_row}: " + ", ".join(bits))
        if n > top:
            lines.append(f"and {n - top:,} more")
        worth = ""
        if vals is not None:
            worth = f", {name} {fmt(math.fsum(v for i in picked if (v := vals[i]) is not None))} in all"
        return Answer(f"{n:,} row{'s' if n != 1 else ''}{cond_said}{worth}.", lines, notes + _dup_note(dup_in, None), f"I read {where_sheet}.")
    if op not in ("sum", "average", "min", "max", "count"):
        raise AskError("op is one of: sum, average, min, max, count, duplicates, problems, rows, columns.")
    if op != "count" and vals is None:
        raise AskError("Which column should I add up? Give `value`. " + _columns_said(table))
    by_said = str(query.get("by") or "").strip()
    period = str(query.get("period") or "").strip().lower()
    if period and period not in ("week", "month", "quarter", "year", "weekday"):
        raise AskError("period is week, month, quarter, year or weekday.")
    rate_said = str(query.get("rate") or "").strip()
    sign = m.group(0) if (m := re.search(r"[A-Z]{0,2}[$€£]", rate_said)) else ""
    try:
        rate = float(re.sub(r"[^\d.]", "", rate_said) or 0)
    except ValueError:
        raise AskError("rate is a plain number, such as 65.") from None
    if rate and op != "sum":
        raise AskError("rate goes with op 'sum': the total times that rate.")

    def figure(rows: list[int]) -> float | None:
        if op == "count":
            if vals is None:
                return float(len(rows))
            return float(sum(1 for i in rows if vals[i] is not None))
        ns = [v for i in rows if (v := vals[i]) is not None]  # type: ignore[index]
        if not ns:
            return None
        return {"sum": math.fsum(ns), "average": math.fsum(ns) / len(ns), "min": min(ns), "max": max(ns)}[op]

    def comes_to(v: float) -> str:
        """What an amount comes to at the rate they gave, in the money they gave it in."""
        worth = round(round(v, 9) * rate, 2)
        return f"{sign}{worth:,.2f}" if sign else fmt(worth)

    word = {"sum": "Total", "average": "Average", "min": "Lowest", "max": "Highest", "count": "Count"}[op]
    what = f"{word} {name}" if name else "Rows"
    if op == "count" and not name:
        what = "Rows"
    if not by_said:
        got = figure(picked)
        if got is None:
            raise AskError(f"There are no numbers in {name} to work with{cond_said}.")
        head = f"{what}{cond_said}: {fmt(got)}" + ("" if op == "count" else f", from {len(picked):,} row{'s' if len(picked) != 1 else ''}") + "."
        without = None
        if dup_in and not skip_dups:
            alt = figure([i for i in picked if i not in exact])
            without = fmt(alt) if alt is not None else None
        if rate:
            head = head.removesuffix(".") + f", which is {comes_to(got)} at {sign}{fmt(rate)} each."
        return Answer(head, [], notes + _dup_note(dup_in, without), f"I read {where_sheet}.", comes_to(got) if rate else "")
    b = column(table, by_said)
    if period and not any(_when(table.rows[i][b]) for i in picked[:50]):
        raise AskError(f"{table.headings[b]} doesn't hold dates, so I can't group it by {period}.")
    if not period and sum(1 for i in picked[:50] if isinstance(table.rows[i][b], datetime | date)) > len(picked[:50]) / 2:
        period = "month"  # a date column grouped with no period said: by month, never by the day
    groups: dict[tuple, list[int]] = {}
    labels: dict[tuple, list[str]] = {}
    undated = 0
    for i in picked:
        k = _group_key(table.rows[i][b], period)
        if k is None:
            undated += 1
            continue
        groups.setdefault(k[0], []).append(i)
        labels.setdefault(k[0], []).append(k[1])
    merged = [sorted(set(v)) for v in labels.values() if len(set(v)) > 1]
    if merged:
        notes.append("Counted as one: " + "; ".join(" and ".join(repr(x) for x in m) for m in merged[:4]) + " (they differ only in capitals or spaces).")
    if undated:
        notes.append(f"{undated} row{'s have' if undated != 1 else ' has'} no date in {table.headings[b]} and {'are' if undated != 1 else 'is'} left out.")

    def label(k: tuple) -> str:
        names = labels[k]
        # The commonest spelling stands for the group; on a tie, the tidier one (a capital first).
        best = max(dict.fromkeys(names), key=lambda s: (not (len(s) > 4 and s.isupper()), names.count(s), s[:1].isupper(), s == s.strip()))
        return best

    scored = [(k, figure(rows), len(rows)) for k, rows in groups.items()]
    scored = [(k, v, n) for k, v, n in scored if v is not None]
    if not scored:
        raise AskError(f"There's nothing to add up{cond_said}.")
    if period and period != "weekday" and len({k[0] for k, _, _ in scored}) == 1 and period in ("month", "quarter"):
        short = True  # one year only: "January", not "January 2026"
    else:
        short = False
    chrono = bool(period)
    # "Which month had the lowest revenue?" is a sum, ranked from the smallest.
    low = op == "min" or bool(query.get("lowest"))
    ranked = sorted(scored, key=lambda t: (-t[1], str(t[0])) if not low else (t[1], str(t[0])))
    best = ranked[0]
    order = sorted(scored, key=lambda t: t[0]) if chrono else ranked
    top = int(query.get("top") or 0)
    # "Which region has the most?" comes as top 1. The answer names the winner; the breakdown
    # still shows every group, ranked, with the winner marked. Live, 1 December: the card
    # for that question held one line, the winner's, and nothing to compare it with.
    if top > 1 and not chrono:
        order = order[:top]
    elif top > 1 and chrono:
        order = ranked[:top]

    def said(k: tuple) -> str:
        s = label(k)
        return s.rsplit(" ", 1)[0] if short else s

    extreme = "Lowest" if low else "Highest"
    shown = order[:MAX_LINES]
    if best not in shown:  # the winner is always on the card, however many groups there are
        shown = [*shown[: MAX_LINES - 1], best]
    several = len(scored) > 1
    lines = [
        f"{said(k)}: {fmt(v)}" + (f", {comes_to(v)}" if rate else "")
        + (f" ({n:,} row{'s' if n != 1 else ''})" if op != "count" else "")
        + (f", {extreme.lower()}" if several and k == best[0] else "")
        for k, v, n in shown
    ]
    if len(order) > len(shown):
        lines.append(f"and {len(order) - len(shown)} more")
    by_name = period if period else table.headings[b]
    head = f"{what} by {by_name}{cond_said}: {extreme} is {said(best[0])} with {fmt(best[1])}."
    big = ""
    if op == "sum" and (rate or period == "week"):  # hours for each week, and what they are owed
        whole = math.fsum(v for _, v, _ in scored)
        head = f"{what} by {by_name}{cond_said}: {fmt(whole)} in all" + (f", which is {comes_to(whole)} at {sign}{fmt(rate)} each." if rate else ".")
        big = comes_to(whole) if rate else fmt(whole)
    without = None
    if dup_in and not skip_dups:
        without = "the figures differ"
    return Answer(head, lines, notes + _dup_note(dup_in, without), f"I read {where_sheet}.", big)


def _show(v: Any) -> str:
    if isinstance(v, datetime):
        return f"{v:%Y-%m-%d}"
    if isinstance(v, float):
        return fmt(v)
    return str(v)


def _dup_note(dup_in: list[int], without: str | None) -> list[str]:
    if not dup_in:
        return []
    n = len(dup_in)
    tail = ""
    if without == "the figures differ":
        tail = " Ask again with duplicates left out for the figures without them."
    elif without:
        tail = f" Without {'them' if n != 1 else 'it'}: {without}."
    return [f"{n} of these rows {'are exact repeats of other rows' if n != 1 else 'is an exact repeat of another row'} and {'are' if n != 1 else 'is'} counted.{tail}"]


def _problems(table: Table, exact: dict[int, int], where_sheet: str) -> Answer:
    """What is wrong with the data, found by looking at every cell."""
    found: list[str] = []
    if exact:
        rows = ", ".join(str(i + table.first_row) for i in list(exact)[:6])
        found.append(f"{len(exact)} row{'s repeat' if len(exact) != 1 else ' repeats'} an earlier row exactly (row{'s' if len(exact) != 1 else ''} {rows}).")
    for c, head in enumerate(table.headings):
        col = [row[c] for row in table.rows]
        filled = [v for v in col if v not in (None, "")]
        if not filled:
            found.append(f"{head} is empty.")
            continue
        nums = [v for v in filled if isinstance(v, int | float) and not isinstance(v, bool)]
        texty = [i for i, v in enumerate(col) if isinstance(v, str) and number(v) is not None and v.strip()]
        blank = [i for i, v in enumerate(col) if v in (None, "")]
        if nums and len(nums) >= len(filled) * 0.6:
            if texty:
                found.append(f"{head}: {len(texty)} number{'s are' if len(texty) != 1 else ' is'} typed as text (row {', '.join(str(i + table.first_row) for i in texty[:5])}), so a SUM skips {'them' if len(texty) != 1 else 'it'}.")
            words = [i for i, v in enumerate(col) if isinstance(v, str) and number(v) is None]
            if words:
                found.append(f"{head}: {len(words)} cell{'s hold' if len(words) != 1 else ' holds'} words where the rest are numbers (row {', '.join(str(i + table.first_row) for i in words[:5])}).")
            neg = [i for i, v in enumerate(col) if isinstance(v, int | float) and not isinstance(v, bool) and v < 0]
            if neg and len(neg) <= max(3, len(nums) // 20):
                found.append(f"{head}: {len(neg)} negative value{'s' if len(neg) != 1 else ''} (row {', '.join(str(i + table.first_row) for i in neg[:5])}).")
        else:
            texts = [v for v in filled if isinstance(v, str)]
            spell: dict[str, set[str]] = {}
            for v in texts:
                spell.setdefault(" ".join(v.split()).casefold(), set()).add(v)
            raw_spell: dict[str, set[str]] = {}
            for row in table.rows:
                v = row[c]
                if isinstance(v, str):
                    raw_spell.setdefault(" ".join(v.split()).casefold(), set()).add(v)
            mixed = [sorted(s) for s in raw_spell.values() if len(s) > 1]
            if mixed and len(raw_spell) <= max(30, len(texts) // 3):
                found.append(f"{head}: the same value is written more than one way: " + "; ".join(" and ".join(repr(x) for x in m) for m in mixed[:4]) + ".")
        if blank and len(blank) <= len(col) * 0.5:
            found.append(f"{head}: {len(blank)} empty cell{'s' if len(blank) != 1 else ''} (row {', '.join(str(i + table.first_row) for i in blank[:5])}).")
        lost = table.unknown.get(c, 0)
        if lost:
            found.append(f"{head}: {lost} formula{'s' if lost != 1 else ''} I couldn't work out ({table.why_unknown}).")
    if not found:
        return Answer("Nothing looks wrong: no repeated rows, no numbers typed as text, no empty cells and no value spelled two ways.", read=f"I read {where_sheet}.")
    return Answer(f"{len(found)} thing{'s' if len(found) != 1 else ''} to look at in this data.", found[:MAX_LINES], read=f"I read {where_sheet}.")
