"""``summary``: totals of a table by region, by product, by month, on a sheet of their own.

It is what people who work from a spreadsheet ask for most ("paid sales by region and by product
and a chart"). Live, 24 December: the model wrote every formula of it by hand, and the same
request came back three ways: totals that showed #VALUE!, a "Total" row that was counted as one of
the products, a chart drawn from both tables at once on a stray sheet. So the model says what it
wants added up, and the sheet is made here:

* a line of the figures that matter, a table for each way of splitting them, and a chart beside
  each table that is drawn from that table and nothing else;
* every figure is a formula on the data, so it stays right when the data changes, and the tables'
  totals are of their own rows;
* the groups are the ones in the data, the biggest first (months in their order).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

MOST_GROUPS = 40
_PRODUCT = re.compile(r"\s+(?:x|times)\s+|\s*[*×]\s*", re.I)
_TEST = re.compile(r"\s*(<=|>=|<>|!=|=|<|>)?\s*(.*?)\s*", re.S)
_EVERY = {"week": '"Week of" d mmm yyyy', "month": "mmm yyyy", "quarter": "", "year": "yyyy"}
_NUMBER = re.compile(r"\s*[$€£¥]?\s*(\d[\d,]*(?:\.\d+)?)\s*")


class NoSummary(ValueError):
    """What was asked can't be added up; the words say why."""


@dataclass
class By:
    column: int
    name: str
    every: str = ""  # "", "week" (from Monday), "month", "quarter" or "year"


@dataclass
class Data:
    """The table being added up: where it is, and its values as far as they are known."""

    sheet: str  # as a formula names it
    head: int
    last: int
    names: list[str]
    rows: list[list[Any]]
    formats: list[str]

    def area(self, column: int) -> str:
        from openpyxl.utils import get_column_letter

        letter = get_column_letter(column + 1)
        return f"{self.sheet}!${letter}${self.head + 1}:${letter}${self.last}"

    def column(self, name: Any) -> int:
        want = str(name or "").strip().casefold()
        for i, n in enumerate(self.names):
            if n.strip().casefold() == want and want:
                return i
        if re.fullmatch(r"[a-z]{1,2}", want):
            from openpyxl.utils import column_index_from_string

            if (i := column_index_from_string(want.upper()) - 1) < len(self.names):
                return i
        raise NoSummary(f"There's no column called {str(name)!r}. The columns are {', '.join(n for n in self.names if n)}.")


def _day(v: Any) -> date | None:
    return v.date() if isinstance(v, datetime) else v if isinstance(v, date) else None


def _start(d: date, every: str) -> date:
    if every == "week":
        return d - timedelta(days=d.weekday())
    return date(d.year, 1 if every == "year" else (d.month - 1) // 3 * 3 + 1 if every == "quarter" else d.month, 1)


def _quoted(text: str) -> str:
    return '"' + text.replace('"', '""') + '"'


def _condition(data: Data, name: str, want: Any) -> tuple[int, str, str, Any]:
    """(column, comparison, the value as a formula writes it, the value)."""
    column = data.column(name)
    m = _TEST.fullmatch(str(want))
    sign, text = (m[1] or "=", m[2]) if m else ("=", str(want))
    sign = "<>" if sign == "!=" else sign
    if d := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", text):
        return column, sign, f"DATE({int(d[1])},{int(d[2])},{int(d[3])})", date(int(d[1]), int(d[2]), int(d[3]))
    if re.fullmatch(r"-?\d+(?:\.\d+)?", text):
        return column, sign, text, float(text)
    return column, sign, _quoted(text), text


def _holds(v: Any, sign: str, want: Any) -> bool:
    v = _day(v) or v
    if isinstance(want, str):
        a, b = str("" if v is None else v).strip().casefold(), want.strip().casefold()
        return a == b if sign == "=" else a != b if sign == "<>" else False
    if type(v) is bool or not isinstance(v, date if isinstance(want, date) else (int, float)):
        return sign == "<>"
    return {"=": v == want, "<>": v != want, "<": v < want, ">": v > want, "<=": v <= want, ">=": v >= want}[sign]


@dataclass
class Plan:
    """What the sheet will say, before a cell of it is written."""

    data: Data
    by: list[By]
    measures: list[tuple[str, list[int]]]  # ("Paid sales", its column, or two multiplied); no column: rows counted
    agg: str
    where: list[tuple[int, str, str, Any]]
    money: list[int] = field(default_factory=list)  # measures given a rate with a $ on it
    times: list[float] = field(default_factory=list)  # a plain number each measure is multiplied by: hours at $65

    def factor(self, n: int) -> float:
        return self.times[n] if n < len(self.times) else 1.0

    @property
    def called(self) -> str:
        return self.measures[0][0]

    def picked(self) -> list[list[Any]]:
        return [r for r in self.data.rows if all(_holds(r[c], sign, want) for c, sign, _, want in self.where)]

    def amount(self, row: list[Any]) -> float | None:
        total = self.factor(0)
        for c in self.measures[0][1]:
            v = row[c]
            if v in (None, ""):
                return None
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                return None
            total *= v
        return total

    def groups(self, by: By) -> list[tuple[Any, float]]:
        """Every group in the rows that count, with what it comes to as far as is known here."""
        found: dict[Any, list[Any]] = {}
        for row in self.picked():
            v = row[by.column]
            if by.every:
                d = _day(v)
                if d is None:
                    continue
                v = _start(d, by.every)
            elif v in (None, ""):
                continue
            found.setdefault(v.strip().casefold() if isinstance(v, str) else v, [v, []])[1].append(self.amount(row) or 0.0)
        worth = lambda xs: len(xs) if not self.measures[0][1] else sum(xs) / (len(xs) if self.agg == "average" else 1)  # noqa: E731
        out = [(name, float(worth(xs))) for name, xs in found.values()]
        out.sort(key=lambda g: g[0] if by.every else (-g[1], str(g[0]).casefold()))
        return out

    # ---------------------------------------------------------------- formulas
    def _tests(self, extra: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
        return [*extra, *((self.data.area(c), sign, value) for c, sign, value, _ in self.where)]

    def formula(self, extra: list[tuple[str, str, str]], agg: str = "", n: int = 0) -> str:
        made, by = self._formula(extra, agg, n), self.factor(n)
        return made if by == 1 or (agg or self.agg) == "count" else f"{made}*{by:g}"

    def _formula(self, extra: list[tuple[str, str, str]], agg: str = "", n: int = 0) -> str:
        """``extra``: what a row must be to count here, as (its cells, comparison, value)."""
        agg, values = agg or self.agg, self.measures[n][1]
        tests = self._tests(extra)
        if agg != "count" and len(values) > 1:
            both = "*".join([*(f"({area}{sign}{value})" for area, sign, value in tests), *(self.data.area(c) for c in values)])
            total = f"SUMPRODUCT({both})" if "*" in both else both
            return f"=IFERROR({total}/{self._formula(extra, 'count')[1:]},0)" if agg == "average" else f"={total}"
        pairs = []
        for area, sign, value in tests:
            if sign == "=":
                pairs += [area, value]
            elif value.startswith('"'):
                pairs += [area, f'"{sign}{value[1:]}']
            else:
                pairs += [area, f'"{sign}"&{value}']
        if agg == "count":
            return f"=COUNTIFS({','.join(pairs)})" if pairs else f"=COUNTA({self.data.area(self.by[0].column)})"
        over = self.data.area(values[0])
        if agg == "average":
            return f"=IFERROR(AVERAGEIFS({','.join([over, *pairs])}),0)" if pairs else f"=AVERAGE({over})"
        return f"=SUMIFS({','.join([over, *pairs])})" if pairs else f"=SUM({over})"

    def of_group(self, by: By, cell: str, n: int = 0) -> str:
        area = self.data.area(by.column)
        if not by.every:
            return self.formula([(area, "=", cell)], n=n)
        if by.every == "week":
            return self.formula([(area, ">=", cell), (area, "<", f"{cell}+7")], n=n)
        months = {"month": 1, "quarter": 3, "year": 12}[by.every]
        return self.formula([(area, ">=", cell), (area, "<", f"EDATE({cell},{months})")], n=n)


def read(data: Data, op: dict[str, Any]) -> Plan:
    by = []
    given = op.get("by") or op.get("group_by") or []
    for b in given if isinstance(given, list) else [given]:
        every = ""
        if isinstance(b, dict):
            every = str(b.get("every") or "").lower().removesuffix("ly")
            b = b.get("column")
        c = data.column(b)
        dates = [r[c] for r in data.rows if r[c] not in (None, "")]
        are = bool(dates) and sum(_day(v) is not None for v in dates) >= 0.7 * len(dates)
        if every and not are:
            raise NoSummary(f"{data.names[c]} doesn't hold real dates, so it can't be split by {every}. clean_table first.")
        by.append(By(c, data.names[c], every if every in _EVERY else "month" if are else ""))
    if not by:
        raise NoSummary("summary needs by: the columns to split the figures by.")
    given = op.get("value") or op.get("values") or []
    given = [v for v in (given if isinstance(given, list) else [given]) if v not in (None, "")][:4]
    names = op.get("called")
    names = [str(n) for n in names] if isinstance(names, list) else [str(names)] if names and len(given) < 2 else []
    measures: list[tuple[str, list[int]]] = []
    times: list[float] = []
    signs: list[bool] = []
    for i, value in enumerate(given):
        whole = any(n.strip().casefold() == str(value).strip().casefold() for n in data.names)  # a column that is itself called "Hours x rate"
        parts = [p for p in ([str(value)] if whole else _PRODUCT.split(str(value))) if p.strip()]
        rates = [] if whole else [p for p in parts if _NUMBER.fullmatch(p) and p.strip().casefold() not in {n.strip().casefold() for n in data.names}]
        columns = [data.column(p) for p in parts if p not in rates]
        if not columns:
            raise NoSummary(f"{value!r} names no column to add up. The columns are {', '.join(n for n in data.names if n)}.")
        times.append(math.prod(float(_NUMBER.fullmatch(p)[1].replace(",", "")) for p in rates))  # type: ignore[index]
        signs.append(any(re.search(r"[$€£¥]", p) for p in rates))
        name = names[i] if i < len(names) and names[i].strip() else data.names[columns[0]] if len(columns) == 1 else "Total"
        measures.append((name.strip()[:40], columns))
    agg = str(op.get("agg") or ("sum" if measures else "count")).lower()
    agg = {"avg": "average", "mean": "average", "total": "sum"}.get(agg, agg)
    if agg not in ("sum", "count", "average"):
        raise NoSummary("summary agg should be sum, count or average.")
    if agg != "count" and not measures:
        raise NoSummary(f"summary with {agg} needs value: the column to {agg}.")
    if agg == "count":
        measures, times = [(names[0][:40] if names else "Count", [])], []
    where = [_condition(data, name, want) for name, want in (op.get("where") or {}).items()] if isinstance(op.get("where"), dict) else []
    plan = Plan(data, by, measures, agg, where, times=times)
    plan.money = [i for i, s in enumerate(signs) if s and agg != "count"]
    if not plan.picked():
        raise NoSummary("No row fits " + " and ".join(f"{data.names[c]} {sign} {want}" for c, sign, _, want in plan.where) + ", so there is nothing to add up.")
    for c in {c for _, columns in measures for c in columns}:
        bad = [i for i, r in enumerate(data.rows) if isinstance(r[c], str) and r[c].strip()]
        if bad:
            raise NoSummary(f"{data.names[c]} has words where numbers should be (row {data.head + 1 + bad[0]}), so it can't be added up. clean_table first.")
    return plan


# ------------------------------------------------------------------------------ the sheet
def _said(plan: Plan) -> str:
    where = " and ".join(f"{plan.data.names[c]} is {want}" if sign == "=" else f"{plan.data.names[c]} {sign} {want}" for c, sign, _, want in plan.where)
    return f"From {plan.data.sheet.strip(chr(39))}" + (f", where {where}" if where else "") + ". Every figure is a formula, so it follows the data."


def _money(plan: Plan, n: int = 0) -> str:
    if not plan.measures[n][1]:
        return "#,##0"
    if n in plan.money:
        return "$#,##0.00"
    formats = [f for c in plan.measures[n][1] if (f := plan.data.formats[c]) not in ("", "General", "@")]
    if formats:
        return next((f for f in formats if re.search(r"[$€£¥]", f)), formats[0])
    seen = [r[c] for c in plan.measures[n][1] for r in plan.data.rows]
    # Whole numbers only when every one is known to be whole: 34.75 hours is never "35".
    whole = plan.agg != "average" and all(v in (None, "") or (isinstance(v, (int, float)) and float(v).is_integer()) for v in seen) and any(v not in (None, "") for v in seen)
    whole = whole and plan.factor(n).is_integer()
    return "#,##0" if whole else "#,##0.00"


def write(ws: Any, plan: Plan, *, title: str, look: Any, chart: Any = True) -> list[tuple[str, float]]:
    """The whole sheet, in the look the rest of the file has. Returns the first table's groups."""
    from openpyxl.chart import BarChart, LineChart, PieChart, Reference
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.pagebreak import Break

    from pyxi.agents.sheet_looks import dress_chart, dress_table

    money = _money(plan)
    split = plan.agg != "average"
    wide = len(plan.measures)
    share = wide + 2  # the column after the figures, then a narrow gap, then the charts
    beside = share + 2 if split else share + 1
    ws.sheet_view.showGridLines = False
    for c in range(1, beside + 8):
        ws.column_dimensions[get_column_letter(c)].width = 26 if c == 1 else 17 if c < share else 12 if c == share and split else 3 if c < beside else 11
    ws["A1"], ws["A2"] = title, _said(plan)
    ws["A1"].font, ws["A2"].font = Font(bold=True, size=20, color=look.ink), Font(size=11, color=look.muted)
    ws.row_dimensions[1].height, ws.row_dimensions[2].height, ws.row_dimensions[3].height = 36, 19, 9
    for r in (1, 2):
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=9)
        ws.cell(r, 1).alignment = Alignment(vertical="center")

    first = plan.groups(plan.by[0])[:MOST_GROUPS]
    table = 8  # where the first table's headings go
    end = table + len(first)
    # The figures that matter, across the top: as many places as fit the table and the chart.
    places = [(1, 1), (2, beside - 2 if split else 2), (beside, beside + 2), (beside + 3, beside + 5)]
    tiles: list[tuple[str, str, str]] = [
        (called if split else f"Average {called.lower()}", plan.formula([], n=n), _money(plan, n)) for n, (called, _) in enumerate(plan.measures[:2])
    ]
    if plan.measures[0][1]:
        if wide == 1 and split:
            tiles.append(("Average each", plan.formula([], "average"), money))
        tiles.append(("Rows counted", plan.formula([], "count"), "#,##0"))
    if len(first) > 1:
        best = f"=INDEX(A{table + 1}:A{end},MATCH(MAX(B{table + 1}:B{end}),B{table + 1}:B{end},0))"
        tiles.append((f"Top {plan.by[0].every or plan.by[0].name}", best, _EVERY.get(plan.by[0].every) or ("mmm yyyy" if plan.by[0].every else "General")))
    for (label, figure, shape), (a, b) in zip(tiles, places, strict=False):
        for r, v in ((5, label), (6, figure)):
            cell = ws.cell(r, a, v)
            for c in range(a, b + 1):
                ws.cell(r, c).fill = PatternFill("solid", fgColor=look.soft)
                if r == 6:
                    ws.cell(r, c).border = Border(bottom=Side(style="medium", color=look.accent))
            cell.font = Font(size=10, color=look.muted) if r == 5 else Font(bold=True, size=18, color=look.ink)
            cell.alignment = Alignment(horizontal="left", vertical="bottom" if r == 5 else "center", indent=1, shrink_to_fit=r == 6)
            if b > a:
                ws.merge_cells(start_row=r, start_column=a, end_row=r, end_column=b)
        ws.cell(6, a).number_format = shape
    ws.row_dimensions[5].height, ws.row_dimensions[6].height, ws.row_dimensions[7].height = 22, 32, 14

    row = table
    for n, by in enumerate(plan.by):
        if n and n % 3 == 0:  # printed: three to a page, never cut across one
            ws.row_breaks.append(Break(id=row - 1))
        groups = plan.groups(by)
        more = len(groups) - MOST_GROUPS
        groups = groups[:MOST_GROUPS]
        head, last = row, row + len(groups)
        heads = [by.every.capitalize() if by.every else by.name, *(called for called, _ in plan.measures), *(["Share"] if split else [])]
        for c, v in enumerate(heads, 1):
            ws.cell(head, c, v)
        for i, (name, _) in enumerate(groups, head + 1):
            cell = ws.cell(i, 1, datetime(name.year, name.month, name.day) if by.every else name)
            if by.every:
                cell.number_format = _EVERY[by.every] or 'mmm yyyy'
                cell.alignment = Alignment(horizontal="left", vertical="center", indent=1)
            for m in range(wide):
                ws.cell(i, m + 2, plan.of_group(by, f"$A{i}", m)).number_format = _money(plan, m)
            if split:
                ws.cell(i, share, f"=IF(SUM($B${head + 1}:$B${last})=0,0,B{i}/SUM($B${head + 1}:$B${last}))").number_format = "0%"
        bottom = last
        if split:
            bottom = last + 1
            ws.cell(bottom, 1, "Total")
            for c in range(2, share + 1):
                letter = get_column_letter(c)
                ws.cell(bottom, c, f"=SUM({letter}{head + 1}:{letter}{last})").number_format = "0%" if c == share else _money(plan, c - 2)
        dress_table(ws, head, bottom, 1, len(heads), total=split, look=look)
        for i in range(head + 1, bottom + 1):
            ws.row_dimensions[i].height = 22.5
        if more > 0:
            bottom += 1
            ws.cell(bottom, 1, f"and {more} smaller ones, not in this table's total").font = Font(italic=True, size=10, color=look.muted)
        deep = bottom
        if chart is not False and len(groups) > 1:
            kind = str(chart).lower() if isinstance(chart, str) else ""
            drawn = (PieChart if kind == "pie" and len(groups) <= 6 else LineChart if kind in ("line", "area") or (by.every and kind != "bar" and len(groups) > 3) else BarChart)()
            drawn.width, drawn.height = 16.5, 7.0
            drawn.add_data(Reference(ws, min_col=2, min_row=head, max_row=last), titles_from_data=True)
            drawn.set_categories(Reference(ws, min_col=1, min_row=head + 1, max_row=last))
            dress_chart(drawn, f"{plan.called} by {(by.every or by.name).lower()}", "", "", labels=len(groups) <= 12, look=look)
            ws.add_chart(drawn, f"{get_column_letter(beside)}{head}")
            deep = max(deep, head + 9)  # its height, with the row under it left free
        row = deep + 2
    ws.print_area = f"A1:{get_column_letter(beside + 7)}{row - 1}"
    ws.page_setup.orientation = "landscape" if len(plan.by) == 1 else "portrait"
    from openpyxl.worksheet.properties import PageSetupProperties

    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    shape = "%d %b %Y" if plan.by[0].every == "week" else "%b %Y"
    return [(str(n.strftime(shape) if isinstance(n, date) else n), v) for n, v in first]
