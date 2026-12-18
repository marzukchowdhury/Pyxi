"""A chart as a picture, drawn on this PC, for a document that has no chart of its own.

Google Docs has no edit that makes a chart, and a Word file's charts need Excel. Asked for "a bar
chart of how fast AI is growing" in a Doc, Ledger used to put in a table and say so (live, 2 and
17 December). A picture of the chart goes in instead: drawn here with Pillow, so the figures
never go to a chart website.

Bar (and column), line and pie. Several series are grouped bars or several lines. Figures are
drawn as given; nothing is made up or smoothed.
"""

from __future__ import annotations

import io
import math
import sys
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1600, 1000  # drawn at twice the size it shows, so it is sharp in the document
INK, SOFT, GRID, PAPER = (32, 33, 36), (95, 99, 104), (226, 228, 232), (255, 255, 255)
COLORS = [(26, 115, 232), (249, 171, 0), (52, 168, 83), (234, 67, 53), (161, 66, 244), (36, 193, 224), (255, 112, 67), (120, 144, 156)]  # fmt: skip
KINDS = {"bar": "bar", "column": "bar", "bars": "bar", "line": "line", "lines": "line", "pie": "pie", "donut": "pie"}
MAX_LABELS = 24
MAX_SERIES = 6


class ChartError(ValueError):
    pass


@dataclass
class Series:
    name: str
    values: list[float]


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    names = (
        ["segoeuib.ttf", "arialbd.ttf"] if bold else ["segoeui.ttf", "arial.ttf"]
    ) if sys.platform == "win32" else ["Helvetica.ttc", "Arial.ttf", "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"]
    dirs = [Path("C:/Windows/Fonts"), Path("/System/Library/Fonts"), Path("/Library/Fonts"), Path("/usr/share/fonts/truetype/dejavu")]
    for d in dirs:
        for n in names:
            if (d / n).exists():
                try:
                    return ImageFont.truetype(str(d / n), size)
                except OSError:
                    continue
    return ImageFont.load_default(size)


def _num(v: object) -> float:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    text = str(v).replace(",", "").replace("$", "").replace("%", "").strip()
    mult = {"k": 1e3, "m": 1e6, "b": 1e9}.get(text[-1:].lower(), 1) if text else 1
    try:
        return float(text[:-1] if mult != 1 else text) * mult
    except ValueError:
        raise ChartError(f"{v!r} isn't a number.") from None


def parse(labels: object, series: object) -> tuple[list[str], list[Series]]:
    """Labels and series as an edit gives them: series is [{"name", "values"}] or one list of values."""
    if not isinstance(labels, list) or not labels:
        raise ChartError("A chart needs labels: what each bar or point is (months, years, names).")
    labs = [str(x).strip()[:24] for x in labels][:MAX_LABELS]
    # Every shape a model writes figures in: [{"name","values"}], {"Sales": [...]}, [[...], [...]], or [...].
    if isinstance(series, dict):
        raw = (
            [series] if "values" in series
            else [{"name": k, "values": v} for k, v in series.items() if isinstance(v, list)]
        )
    else:
        raw = series if isinstance(series, list) else []
    if raw and not isinstance(raw[0], (dict, list)):
        raw = [{"name": "", "values": raw}]
    raw = [s if isinstance(s, dict) else {"name": "", "values": s} for s in raw]
    out: list[Series] = []
    for s in raw[:MAX_SERIES]:
        vals = [_num(v) for v in (s.get("values") or [])][: len(labs)]
        if len(vals) != len(labs):
            if not vals:
                raise ChartError(
                    f"the chart had no figures for {s.get('name') or 'its bars'}. Give one number for each "
                    "label: from the document or the task, or well-known published figures with their source."
                )
            raise ChartError(f"Series {s.get('name') or 1} has {len(vals)} values for {len(labs)} labels.")
        out.append(Series(str(s.get("name") or "").strip()[:30], vals))
    if not out:
        raise ChartError("A chart needs its figures: series with one value for each label.")
    return labs, out


def _nice_step(top: float) -> float:
    raw = top / 5 or 1
    mag = 10 ** math.floor(math.log10(raw))
    return next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)


def _fmt(v: float, unit: str) -> str:
    a = abs(v)
    text = (
        f"{v / 1e9:.1f}B" if a >= 1e9 else f"{v / 1e6:.1f}M" if a >= 1e6 else f"{v / 1e3:.1f}K" if a >= 1e4
        else f"{v:,.0f}" if a >= 100 or v == int(v) else f"{v:,.1f}"
    ).replace(".0K", "K").replace(".0M", "M").replace(".0B", "B")
    if unit in ("$", "€", "£", "CA$", "US$"):
        return f"{'-' if v < 0 else ''}{unit}{text.lstrip('-')}"
    return f"{text}{unit}" if unit in ("%",) else f"{text} {unit}".strip()


def from_edit(op: dict) -> tuple[bytes, str]:
    """An add_chart edit (kind, title, labels, series, unit) as its picture and what to say:
    the same in a Google Doc, a Word file, and Word or PowerPoint open in the app."""
    kind = str(op.get("kind") or op.get("type") or "bar")
    title = str(op.get("title") or "").strip()
    labels = op.get("labels") if op.get("labels") is not None else op.get("categories")
    png = render(kind, title, labels, op.get("series"), str(op.get("unit") or ""))
    said = f"Added a {KINDS.get(kind.lower().strip(), 'bar')} chart" + (f" of {title}" if title else "")
    return png, said


def render(kind: str, title: str, labels: object, series: object, unit: str = "") -> bytes:
    """The chart as a PNG."""
    k = KINDS.get(str(kind or "bar").lower().strip())
    if k is None:
        raise ChartError("kind should be bar, column, line or pie.")
    labs, ser = parse(labels, series)
    if k == "pie" and (len(ser) > 1 or any(v < 0 for v in ser[0].values)):
        raise ChartError("A pie chart takes one series of figures that aren't negative.")
    img = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(img)
    d.text((70, 50), str(title or "").strip()[:70], font=_font(46, True), fill=INK)
    top = 150
    named = [s for s in ser if s.name]
    if named or k == "pie":
        top = _legend(d, [s.name for s in ser] if k != "pie" else labs, 70, 120) + 30
    if k == "pie":
        _pie(d, labs, ser[0].values, top, unit)
    else:
        _axes(d, k, labs, ser, top, unit)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _legend(d: ImageDraw.ImageDraw, names: list[str], x: int, y: int) -> int:
    f = _font(28)
    for i, name in enumerate(names):
        w = d.textlength(name, font=f) + 70
        if x + w > W - 60:
            x, y = 70, y + 44
        d.rounded_rectangle((x, y + 6, x + 26, y + 32), 6, fill=COLORS[i % len(COLORS)])
        d.text((x + 38, y), name, font=f, fill=SOFT)
        x += int(w)
    return y + 44


def _axes(d: ImageDraw.ImageDraw, kind: str, labs: list[str], ser: list[Series], top: int, unit: str) -> None:
    vals = [v for s in ser for v in s.values]
    lo, hi = min(0.0, min(vals)), max(0.0, max(vals))
    step = _nice_step((hi - lo) or 1)
    lo, hi = math.floor(lo / step) * step, math.ceil(hi / step) * step or step
    small = _font(26)
    left = 70 + int(max(d.textlength(_fmt(t, unit), font=small) for t in (lo, hi))) + 20
    right, bottom = W - 60, H - 110
    y_of = lambda v: bottom - (v - lo) / (hi - lo) * (bottom - top)  # noqa: E731
    t = lo
    while t <= hi + step / 2:
        y = y_of(t)
        d.line((left, y, right, y), fill=GRID if t else SOFT, width=2)
        d.text((left - 16, y), _fmt(t, unit), font=small, fill=SOFT, anchor="rm")
        t += step
    slot = (right - left) / len(labs)
    label_font = _font(26 if len(labs) <= 12 else 20)
    for i, lab in enumerate(labs):
        d.text((left + slot * (i + 0.5), bottom + 22), lab, font=label_font, fill=SOFT, anchor="ma")
    figure = _font(24, True)
    if kind == "bar":
        group = slot * 0.72
        bw = group / len(ser)
        for j, s in enumerate(ser):
            for i, v in enumerate(s.values):
                x0 = left + slot * i + (slot - group) / 2 + bw * j
                y0, y1 = sorted((y_of(v), y_of(0)))
                d.rounded_rectangle((x0 + 3, y0, x0 + bw - 3, y1), 6 if y1 - y0 > 12 else 0, fill=COLORS[j % len(COLORS)])
                if len(ser) * len(labs) <= 16:
                    d.text((x0 + bw / 2, y0 - 8), _fmt(v, unit), font=figure, fill=INK, anchor="mb")
    else:
        for j, s in enumerate(ser):
            pts = [(left + slot * (i + 0.5), y_of(v)) for i, v in enumerate(s.values)]
            color = COLORS[j % len(COLORS)]
            if len(pts) > 1:
                d.line(pts, fill=color, width=7, joint="curve")
            for (x, y), v in zip(pts, s.values, strict=True):
                d.ellipse((x - 10, y - 10, x + 10, y + 10), fill=PAPER, outline=color, width=6)
                if len(ser) == 1 and len(labs) <= 12:
                    d.text((x, y - 18), _fmt(v, unit), font=figure, fill=INK, anchor="mb")


def _pie(d: ImageDraw.ImageDraw, labs: list[str], vals: list[float], top: int, unit: str) -> None:
    total = sum(vals) or 1
    r = min((H - top - 60) / 2, 330)
    cx, cy = W / 2, top + (H - top - 40) / 2
    start = -90.0
    f = _font(28, True)
    for i, v in enumerate(vals):
        sweep = v / total * 360
        d.pieslice((cx - r, cy - r, cx + r, cy + r), start, start + sweep, fill=COLORS[i % len(COLORS)], outline=PAPER, width=4)
        if sweep >= 12:
            mid = math.radians(start + sweep / 2)
            share = f"{v / total * 100:.0f}%"
            d.text((cx + math.cos(mid) * r * 0.66, cy + math.sin(mid) * r * 0.66), share, font=f, fill=PAPER, anchor="mm")
        start += sweep
