"""How a spreadsheet Pyxi makes looks: one palette for its tables and its charts. Everything here
is only the look (colours, sizes, widths): no value and no formula is touched, and anything that
was given a look on purpose keeps it."""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

from pyxi.agents.palettes import PALETTES, Palette

PLAIN = PALETTES["indigo"]
# What a word in a Status, Progress or Priority column looks like: (fill, text).
_GREEN, _AMBER, _RED, _GREY = ("D9F3E8", "146B52"), ("FFF0C7", "7A5600"), ("FBDDD6", "9A3420"), ("E8ECF4", "4A556E")
TAGS = {
    "done": _GREEN, "complete": _GREEN, "completed": _GREEN, "finished": _GREEN, "submitted": _GREEN, "low": _GREEN,
    "in progress": _AMBER, "started": _AMBER, "doing": _AMBER, "medium": _AMBER, "pending": _AMBER,
    "overdue": _RED, "late": _RED, "blocked": _RED, "high": _RED, "urgent": _RED,
    "not started": _GREY, "to do": _GREY, "todo": _GREY,
}  # fmt: skip
_TAG_HEADS = {"status", "progress", "priority", "state", "stage"}
_STAGES = ("Not started", "In progress", "Done")
MOST_ROWS = 2000  # a longer sheet is data, not a page: its rows are left plain


def _words(size: int, color: str, *, bold: bool = False) -> Any:
    from openpyxl.drawing.text import CharacterProperties

    return CharacterProperties(sz=size * 100, b=bold, solidFill=color, latin=None)


def _rich(size: int, color: str, *, bold: bool = False) -> Any:
    from openpyxl.chart.text import RichText
    from openpyxl.drawing.text import Paragraph, ParagraphProperties

    look = _words(size, color, bold=bold)
    return RichText(p=[Paragraph(pPr=ParagraphProperties(defRPr=look), endParaRPr=look)])


def _heading(text: str, size: int, color: str, *, bold: bool = False) -> Any:
    from openpyxl.chart.text import RichText, Text
    from openpyxl.chart.title import Title
    from openpyxl.drawing.text import Paragraph, ParagraphProperties, RegularTextRun

    look = _words(size, color, bold=bold)
    run = RegularTextRun(rPr=look, t=text)
    return Title(tx=Text(rich=RichText(p=[Paragraph(pPr=ParagraphProperties(defRPr=look), r=[run])])), overlay=False)


def _line(color: str | None, points: float = 1.0) -> Any:
    from openpyxl.drawing.line import LineProperties

    return LineProperties(noFill=True) if color is None else LineProperties(solidFill=color, w=int(points * 12700))


def dress_chart(chart: Any, title: str, x_name: str = "", y_name: str = "", *, labels: bool = True, look: Palette = PLAIN) -> None:
    """A chart in Pyxi's look. Its axes are shown, and the one along the bottom says so: left
    alone, openpyxl's axes don't show in Excel, and it puts both on the left, which GenOffice
    takes at its word (the heights were drawn to the other axis's scale)."""
    from openpyxl.chart.label import DataLabelList
    from openpyxl.chart.marker import DataPoint
    from openpyxl.chart.shapes import GraphicalProperties

    kind = type(chart).__name__
    chart.title = _heading(title, 14, look.ink, bold=True)
    chart.graphical_properties = GraphicalProperties(solidFill="FFFFFF", ln=_line(look.rule))
    chart.roundedCorners = True
    if len(chart.series) == 1 and kind != "PieChart":
        chart.legend = None
    elif chart.legend is not None:
        chart.legend.position, chart.legend.txPr = "b", _rich(10, look.muted)
    if labels:
        chart.dataLabels = DataLabelList(showVal=kind != "PieChart", showPercent=kind == "PieChart")
        for part in ("showSerName", "showCatName", "showLegendKey", "showLeaderLines"):
            setattr(chart.dataLabels, part, False)
        chart.dataLabels.txPr = _rich(10, "FFFFFF" if kind == "PieChart" else look.ink, bold=True)
        if kind in ("ScatterChart", "LineChart"):
            chart.dataLabels.position = "t"
        elif kind == "BarChart":
            chart.dataLabels.position = "outEnd"
    for i, series in enumerate(chart.series):
        color = look.series[i % 8]
        drawn = series.graphicalProperties = series.graphicalProperties or GraphicalProperties()
        if kind in ("ScatterChart", "LineChart"):
            drawn.line, series.smooth = _line(color, 2.75), False
            series.marker.symbol, series.marker.size = "circle", 9
            series.marker.graphicalProperties = GraphicalProperties(solidFill="FFFFFF", ln=_line(color, 2.25))
        elif kind != "PieChart":
            drawn.solidFill, drawn.line = color, _line(None)
    if kind == "PieChart":
        count = len(chart.series[0].val.numRef.f and _cells(chart.series[0].val.numRef.f)) if chart.series else 0
        for i in range(min(count, 40)):
            spot = DataPoint(idx=i, spPr=GraphicalProperties(solidFill=look.series[i % 8], ln=_line("FFFFFF", 1.5)))
            chart.series[0].dPt.append(spot)
        return
    lying = getattr(chart, "type", None) == "bar"  # bars lying down: the names go up the side
    if kind == "BarChart":
        chart.gapWidth = 55
    (chart.y_axis if lying else chart.x_axis).axPos = "b"
    for axis, name in ((chart.x_axis, x_name), (chart.y_axis, y_name)):
        axis.delete, axis.txPr = False, _rich(10, look.muted)
        axis.graphicalProperties = GraphicalProperties(ln=_line(look.rule, 1.25))
        axis.title = _heading(name, 11, look.muted) if name else None
    chart.x_axis.majorGridlines = None
    if chart.y_axis.majorGridlines is not None:
        chart.y_axis.majorGridlines.spPr = GraphicalProperties(ln=_line("E9EDF5", 0.75))


def _cells(ref: str) -> range:
    """The rows a reference like 'Sales'!$B$2:$B$9 covers."""
    from openpyxl.utils import range_boundaries

    _, top, _, bottom = range_boundaries(ref.rsplit("!", 1)[-1])
    return range(top, bottom + 1)


def dress_table(ws: Any, head: int, last: int, first_col: int, last_col: int, *, total: bool = False, look: Palette = PLAIN) -> None:
    """One table: a dark heading row, soft bands, room to breathe. Cells already coloured on
    purpose are left as they are."""
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    def fill(color: str) -> Any:
        return PatternFill("solid", fgColor=color)

    under = Border(bottom=Side(style="thin", color=look.rule))
    columns = range(first_col, last_col + 1)
    if not any(ws.cell(head, c).fill.fill_type for c in columns):
        for c in columns:
            cell = ws.cell(head, c)
            numbers = _numbers(ws, head, last, c)
            cell.font, cell.fill = Font(bold=True, color="FFFFFF", size=11), fill(look.ink)
            cell.alignment = Alignment(horizontal="right" if numbers else "left", vertical="center", indent=1, wrap_text=True)
        ws.row_dimensions[head].height = max(ws.row_dimensions[head].height or 0, 27)
    if last - head > MOST_ROWS:
        return
    plain = not any(ws.cell(r, c).fill.fill_type for r in range(head + 1, last + 1) for c in columns)
    parts = _totals(ws, head, last, columns) - {last}
    for r in range(head + 1, last + 1):
        lines = 1
        summed = total and r == last
        part = plain and r in parts  # a total on its way: the only soft band there is
        for c in columns:
            cell = ws.cell(r, c)
            if part or (plain and not parts and (r - head) % 2 == 0 and not summed):
                cell.fill = fill(look.soft)
            if not cell.border.bottom or not cell.border.bottom.style:
                cell.border = Border(top=Side(style="medium", color=look.ink), bottom=Side(style="thin", color=look.rule)) if summed else under
            if cell.alignment.horizontal is None:
                number = isinstance(cell.value, (int, float)) or (isinstance(cell.value, str) and cell.value.startswith("="))
                cell.alignment = Alignment(
                    horizontal="right" if number else "left", vertical=cell.alignment.vertical or "center", indent=1,
                    wrap_text=cell.alignment.wrap_text or (isinstance(cell.value, str) and not number),
                )  # fmt: skip
            if summed or part:
                cell.font = Font(bold=True, color=look.ink, size=11)
            if isinstance(cell.value, str) and not cell.value.startswith("="):  # a formula shows its result
                width = max(8.0, (ws.column_dimensions[cell.column_letter].width or 13) - 3)
                lines = max(lines, sum(-(-len(part) // int(width)) or 1 for part in cell.value.split("\n")))
        ws.row_dimensions[r].height = max(ws.row_dimensions[r].height or 0, 7 + 15.5 * min(lines, 12))


def _numbers(ws: Any, head: int, last: int, c: int) -> bool:
    seen = [v for r in range(head + 1, min(last, head + 40) + 1) if (v := ws.cell(r, c).value) not in (None, "")]
    return bool(seen) and all(isinstance(v, (int, float)) or (isinstance(v, str) and v.startswith("=")) for v in seen)


def _corner(at: Any) -> tuple[int, int]:
    from openpyxl.utils import column_index_from_string
    from openpyxl.utils.cell import coordinate_from_string

    letters, row = coordinate_from_string(str(at))
    return column_index_from_string(letters), row


def _shown(value: Any) -> int:
    if isinstance(value, (dt.datetime, dt.date)):
        return 12
    return 9 if isinstance(value, str) and value.startswith("=") else max(len(x) for x in str(value).split("\n"))


def _tags(ws: Any, head: int, last: int, c: int) -> None:
    """Coloured words in a Status or Priority column. They are rules on the cells, so changing
    "Not started" to "Done" changes the colour, and a status is picked from a list."""
    from openpyxl.formatting.rule import CellIsRule
    from openpyxl.styles import Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    seen = {str(ws.cell(r, c).value).strip().casefold() for r in range(head + 1, last + 1) if ws.cell(r, c).value not in (None, "")}
    if str(ws.cell(head, c).value).strip().casefold() not in _TAG_HEADS or not seen or not seen <= set(TAGS):
        return
    top = ws.cell(head + 1, c)
    where = f"{top.coordinate}:{top.column_letter}{last}"
    steps = seen <= {s.casefold() for s in _STAGES}
    for word in sorted(seen | ({s.casefold() for s in _STAGES} if steps else set())):
        back, ink = TAGS[word]
        look = {"font": Font(color=ink, bold=True), "fill": PatternFill(bgColor=back, fill_type="solid")}
        ws.conditional_formatting.add(where, CellIsRule(operator="equal", formula=[f'"{word.capitalize()}"'], **look))
    if steps and not ws.data_validations.dataValidation:
        pick = DataValidation(type="list", formula1='"' + ",".join(_STAGES) + '"', allow_blank=True)
        pick.add(where)
        ws.add_data_validation(pick)


def _said_alone(ws: Any, r: int) -> str:
    """The words of a row that is one long line in its first cell and nothing else."""
    said = [c for c in range(1, ws.max_column + 1) if ws.cell(r, c).value not in (None, "")]
    text = ws.cell(r, 1).value if said == [1] else None
    return text if isinstance(text, str) and not text.startswith("=") and (len(text) > 34 or re.match(r"(?i)\s*(?:notes?|sources?)\b\s*:", text)) else ""


_A_TOTAL = re.compile(r"(?i)^\s*(?:[\w'’]+\s+){0,3}(?:sub-?)?totals?\s*:?\s*$")


def _totals(ws: Any, head: int, last: int, columns: range) -> set[int]:
    """Rows inside a table that add up the ones above them ("Daily total" after each day)."""
    return {
        r for r in range(head + 1, last + 1)
        if any(isinstance(v := ws.cell(r, c).value, str) and _A_TOTAL.match(v) for c in columns)
        and any(isinstance(v := ws.cell(r, c).value, str) and v.startswith("=") and "SUM" in v.upper() for c in columns)
    }


def dress_sheet(ws: Any, head: int, last: int, look: Palette = PLAIN) -> None:
    """A sheet Pyxi made from nothing: its table, the title above it if there is one, and the
    widths. A sheet with nothing that reads as a table is left alone."""
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.properties import PageSetupProperties

    filled = [c for c in range(1, ws.max_column + 1) if ws.cell(head, c).value not in (None, "")]
    if len(filled) < 2 or last <= head or not all(isinstance(ws.cell(head, c).value, str) for c in filled):
        return
    first, final = filled[0], filled[0]
    while final + 1 in filled:
        final += 1
    if final - first < 1:
        return
    foot = []  # "Note: all calories are estimates", under the table: not a row of it
    while last - head > 2 and _said_alone(ws, last):
        foot.append(last)
        last -= 1
        while last > head + 2 and not any(ws.cell(last, c).value not in (None, "") for c in range(1, ws.max_column + 1)):
            last -= 1
    for r in foot:
        cell = ws.cell(r, 1)
        cell.font, cell.alignment = Font(italic=True, size=10, color=look.muted), Alignment(vertical="center", wrap_text=False)
    for c in range(first, final + 1):
        cells = [ws.cell(r, c).value for r in range(head, min(last, head + 300) + 1)]
        want = max((_shown(v) for v in cells if v not in (None, "")), default=8) + 5
        letter = get_column_letter(c)
        # (A width it came with is kept while it is near what the words need: a column of "Day 1" as
        # wide as the dishes beside it pushed the figures off the screen, live, 25 December.)
        ws.column_dimensions[letter].width = max(13, min(52, max(want, min(want + 6, ws.column_dimensions[letter].width or 0))))
    label = str(ws.cell(last, first).value or "").strip().casefold()
    dress_table(ws, head, last, first, final, total=label in ("total", "totals", "grand total", "sum", "average", "overall") or last in _totals(ws, head, last, range(first, final + 1)), look=look)
    for c in range(first, final + 1):
        _tags(ws, head, last, c)
    for r in range(1, head):  # a title above the table
        said = [c for c in range(1, ws.max_column + 1) if ws.cell(r, c).value not in (None, "")]
        cell = ws.cell(r, said[0]) if len(said) == 1 else None
        if cell is not None and isinstance(cell.value, str) and not cell.value.startswith("=") and not cell.fill.fill_type:
            cell.font = Font(bold=r == 1, size=20 if r == 1 else 11, color=look.ink if r == 1 else look.muted)
            ws.row_dimensions[r].height = 36 if r == 1 else 19
            # Its words go over the columns beside it: merged, since some apps cut them at the cell.
            if said[0] < final and not any(m.min_row <= r <= m.max_row for m in ws.merged_cells.ranges):
                ws.merge_cells(start_row=r, start_column=said[0], end_row=r, end_column=final)
            cell.alignment = Alignment(vertical="center")
    ws.sheet_view.showGridLines = False
    if ws.freeze_panes is None:
        ws.freeze_panes = ws.cell(head + 1, 1)
    if last - head <= MOST_ROWS and not ws.print_area:
        # Every column with something in it, not only the first table's. Live, 24 December: an
        # invoice whose "Billed to" lines were two columns wide printed without its prices.
        used = [(r, c) for (r, c), cell in ws._cells.items() if cell.value not in (None, "")]
        wide, deep = max([final, *(c for _, c in used)]), max([last, *(r for r, _ in used)])
        for chart in ws._charts:  # printed whole, with the table
            at = getattr(chart.anchor, "_from", None)
            col, row = (at.col + 1, at.row + 1) if at is not None else _corner(chart.anchor)
            wide = max(wide, col + -(-int(chart.width * 10) // 18))  # a column is about 1.8 cm
            deep = max(deep, row + -(-int(chart.height * 100) // 53))  # and a row half a cm
        ws.print_area = f"A1:{get_column_letter(wide)}{deep}"
        ws.page_setup.orientation = "landscape" if wide >= 5 else ws.page_setup.orientation
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
