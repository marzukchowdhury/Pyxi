"""The graph on the board as an Excel file: the readings, and a real chart beside them to put in a
report. Made when they ask for a graph of their numbers ("make a graph of my lab results"), beside
the one Pyxi draws; a chart drawn only to explain something makes no file."""

from __future__ import annotations

import asyncio
import logging
import math
import re
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pyxi.companion.brain import Brain
    from pyxi.scenes.diagram import Diagram

log = logging.getLogger(__name__)

_ASKS = re.compile(r"(?i)\b(?:make|create|plot|draw|build|generate|give|do|turn|put)\b.*\b(?:graph|chart|plot|scatter)\b|\bplot\b|^\W*(?:graph|chart)\b")


def wanted(user_text: str, diagram: Diagram) -> bool:
    """They asked for a graph, and gave the numbers themselves."""
    if diagram.type not in ("line", "bars") or not _ASKS.search(user_text or ""):
        return False
    theirs = {float(n) for n in re.findall(r"\d+(?:\.\d+)?", (user_text or "").replace(",", ""))}
    return sum(1 for it in diagram.items if it.value in theirs) >= max(2, len(diagram.items) - 1)


_LONE_NUMBER = r"(?<![\w.])-?{}(?![\d.]*\d)\s*([a-zA-Z°%µ][\w°%µ/²³]{{0,7}}|%)?"


def name_axes(diagram: Diagram, user_text: str) -> None:
    """What the numbers are, when the model left it out: "week 1 3 cm, week 2 5 cm" is Week along
    the bottom and cm up the side. Live, a graph's columns were headed "x" and "Value"."""
    if diagram.type != "line":
        return
    if not diagram.x_name:
        firsts = {m[1].strip().capitalize() for it in diagram.items if (m := re.fullmatch(r"([^\W\d][^\d]*?)\s*-?\d[\d.,]*", it.label.strip()))}
        if len(firsts) == 1:
            diagram.x_name = firsts.pop()
    if diagram.y_name and "(" in diagram.y_name:
        return
    units, text = [], (user_text or "").replace(",", ", ")
    for it in diagram.items:
        said = {m[1] for m in re.finditer(_LONE_NUMBER.format(re.escape(f"{it.value:g}")), text)}
        units.append(said)
    shared = set.intersection(*units) - {None} if units else set()
    unit = shared.pop() if len(shared) == 1 else ""
    if unit.casefold() in {"and", "at", "in", "on", "then", "for", "to", "by", "the", (diagram.x_name or "").casefold()}:
        unit = ""
    name = diagram.y_name or re.split(r"(?i)\s+(?:over|by|vs\.?|versus|against|per|and|across|during|in)\s+", diagram.title)[0].strip()
    if unit or not diagram.y_name:
        diagram.y_name = f"{name} ({unit})" if unit and unit.casefold() != name.casefold() else name


def write(diagram: Diagram, folder: Path) -> Path:
    """One page: the title, the figures that matter (worked out by the sheet, so they follow a
    changed reading), the readings, and the graph."""
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, Reference, ScatterChart, Series
    from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, TwoCellAnchor
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.worksheet.properties import PageSetupProperties

    from pyxi.agents import sheet_looks as looks
    from pyxi.agents.ledger_results import write_results
    from pyxi.agents.palettes import suits
    from pyxi.agents.sage import as_name, unique

    line = diagram.type == "line"
    colours = suits(diagram.title, f"{diagram.x_name} {diagram.y_name}")
    heads = (diagram.x_name or ("Reading" if line else "Item"), diagram.y_name or "Value")
    rows = [((it.x or 0) if line else it.label, it.value or 0) for it in diagram.items]
    book = Workbook()
    sheet = book.active
    sheet.title = "Graph"
    sheet.sheet_view.showGridLines = False
    for col, width in zip("ABCDEFGHI", (2.5, *(max(14, min(24, len(h) + 5)) for h in heads), 3, 21, 21, 21, 21, 2.5), strict=True):
        sheet.column_dimensions[col].width = width
    sheet["B2"], sheet["B2"].font = diagram.title, Font(bold=True, size=22, color=colours.ink)
    sheet["B3"] = diagram.takeaway or diagram.subtitle or f"{len(rows)} readings"
    sheet["B3"].font = Font(size=12, color=colours.muted)
    for row, height in {1: 10, 2: 34, 3: 20, 4: 10, 5: 20, 6: 32, 7: 20, 8: 14}.items():
        sheet.row_dimensions[row].height = height
    for cell in ("B2", "B3"):
        sheet.merge_cells(f"{cell}:H{cell[1]}")  # some apps cut a long title at its own cell
        sheet[cell].alignment = Alignment(vertical="center")

    head, last = 9, 9 + len(rows)
    for c, name in enumerate(heads, 2):
        sheet.cell(head, c, name)
    for r, pair in enumerate(rows, head + 1):
        for c, value in enumerate(pair, 2):
            sheet.cell(r, c, value)
    looks.dress_table(sheet, head, last, 2, 3, look=colours)
    if line:  # two columns of readings: under the middle of their headings
        for r in range(head, last + 1):
            for c in (2, 3):
                sheet.cell(r, c).alignment = Alignment(horizontal="center", vertical="center", wrap_text=r == head)

    # The figures that matter, each on its own tile over the graph.
    names, values = f"B{head + 1}:B{last}", f"C{head + 1}:C{last}"
    ys = [y for _, y in rows]
    unit = m[1] if (m := re.search(r"\(([^()]{1,8})\)\s*$", heads[1])) else ""
    places = min(3, max((len(f"{y:g}".partition(".")[2]) for y in ys), default=0))
    shape = "#,##0" + ("." + "0" * places if places else "")
    quoted = f' "{unit}"' if unit and '"' not in unit else ""
    about = re.sub(r"\s*\([^()]*\)\s*$", "", heads[0])

    def where(best: float, pick: str) -> tuple[str, str]:
        at = rows[ys.index(best)][0]
        lead = f"at {about.lower() if about[1:].islower() else about} " if line else ""
        return f'="{lead}"&INDEX({names},MATCH({pick}({values}),{values},0))', f"{lead}{at:g}" if line else str(at)

    top, low = where(max(ys), "MAX"), where(min(ys), "MIN")
    end = (("Change", f"=C{last}-C{head + 1}", ys[-1] - ys[0], ("first to last", "first to last"), f"+{shape}{quoted};-{shape}{quoted};0{quoted}")
           if line else ("Total", f"=SUM({values})", sum(ys), (f"all {len(ys)} together",) * 2, shape + quoted))  # fmt: skip
    finer = "#,##0." + "0" * min(3, places + 1) + quoted
    tiles = [
        ("Highest", f"=MAX({values})", max(ys), top, shape + quoted),
        ("Lowest", f"=MIN({values})", min(ys), low, shape + quoted),
        ("Average", f"=AVERAGE({values})", sum(ys) / len(ys), (f"of {len(ys)} readings",) * 2, finer),
        end,
    ]
    results: dict[str, Any] = {}
    gap = Side(style="thick", color="FFFFFF")
    for c, (name, formula, value, (note, noted), look) in enumerate(tiles, 5):
        for r, (what, font) in enumerate(((name, Font(size=10, bold=True, color=colours.muted)), (formula, Font(size=20, bold=True, color=colours.accent)),
                                          (note, Font(size=10, color=colours.muted))), 5):  # fmt: skip
            cell = sheet.cell(r, c, what)
            cell.font, cell.fill = font, PatternFill("solid", fgColor=colours.soft)
            cell.alignment = Alignment(horizontal="left", vertical="center", indent=1)
            cell.border = Border(right=gap if c < 8 else None, top=Side(style="medium", color=colours.accent) if r == 5 else None)
        sheet.cell(6, c).number_format = look
        results[f"{sheet.cell(6, c).column_letter}6"] = value
        if note.startswith("="):
            results[f"{sheet.cell(7, c).column_letter}7"] = noted

    chart = ScatterChart() if line else BarChart()
    xs, ref = Reference(sheet, min_col=2, min_row=head + 1, max_row=last), Reference(sheet, min_col=3, min_row=head + 1, max_row=last)
    if line:
        chart.scatterStyle = "lineMarker"
        chart.series.append(Series(ref, xs))
        _scale(chart.x_axis, (it.x for it in diagram.items))
        _scale(chart.y_axis, (it.value for it in diagram.items))
    else:
        chart.type = "col"
        chart.add_data(ref)
        chart.set_categories(xs)
    looks.dress_chart(chart, diagram.title, *heads, labels=len(rows) <= 16, look=colours)
    # Held to the cells, so it is exactly as wide as the tiles over it in any app.
    for r in range(last + 1, head + 14):
        sheet.row_dimensions[r].height = 22
    chart.anchor = TwoCellAnchor(_from=AnchorMarker(col=4, row=head - 1), to=AnchorMarker(col=8, row=max(last, head + 13)))
    sheet.add_chart(chart)
    sheet.print_area = f"A1:I{max(last + 1, head + 14)}"  # the chart too, not only the readings
    sheet.page_setup.orientation, sheet.page_setup.fitToHeight = "landscape", 1
    sheet.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    sheet.print_options.horizontalCentered = True
    folder.mkdir(parents=True, exist_ok=True)
    path = unique(folder, f"{as_name(diagram.title) or 'Graph'}.xlsx")
    book.save(path)
    write_results(path, {"Graph": results}, book)  # for an app that shows a file without working it out
    return path


def _ends(values: Iterable[float | None]) -> tuple[float, float]:
    known = [v or 0 for v in values]
    low, high = min(known), max(known)
    return (low, high) if high > low else (min(low, 0), max(high, 0) or 1)


def _scale(axis: Any, values: Iterable[float | None]) -> None:
    """An axis from one round number to another past the readings, marked every round step."""
    low, high = _ends(values)
    if 0 <= low <= (high - low) * 0.5:
        low = 0.0
    size = 10 ** math.floor(math.log10((high - low) / 5))
    step = next(size * n for n in (1, 2, 5, 10) if (high - low) / (size * n) <= 6.5)
    axis.scaling.min, axis.scaling.max = round(math.floor(low / step) * step, 10), round(math.ceil(high / step) * step, 10)
    axis.majorUnit = round(step, 10)


async def give(brain: Brain, diagram: Diagram) -> None:
    try:
        path = await asyncio.to_thread(write, diagram, Path.home() / "Documents" / "Pyxi")
    except Exception:
        log.exception("couldn't save the graph")
        return
    await brain._notify(diagram.id, ok=True, title="Your graph, in Excel", body="Your numbers with the graph beside them, to copy into your report.", files=[str(path)])
