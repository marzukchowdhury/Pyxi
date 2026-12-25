"""Pyxi's small line pictures as real PowerPoint shapes: they stay sharp at any size and can be
recoloured in PowerPoint like anything else on the slide. The drawings are the ones the diagram
boards use (desktop/src/renderer/src/overlay/diagramIcons.ts; a test holds the two together)."""

from __future__ import annotations

import json
import math
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

GRID = 24  # the pictures are drawn on a 24 by 24 square
Segment = tuple[str, tuple[float, ...]]

_PIECE = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|-?(?:\d*\.\d+|\d+)")
_TAKES = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}


@lru_cache(maxsize=1)
def icons() -> dict[str, str]:
    return json.loads((Path(__file__).with_name("icons.json")).read_text(encoding="utf-8"))


def _numbers(path: str) -> list[str]:
    """The path's letters and numbers. An arc's two flags may be run together ("0 01.5")."""
    return _PIECE.findall(path)


def segments(path: str) -> list[Segment]:
    """An SVG path as moves, lines, curves and closings, every point where it really is."""
    out: list[Segment] = []
    parts = _numbers(path)
    i, x, y, sx, sy = 0, 0.0, 0.0, 0.0, 0.0
    letter, last, held = "", "", (0.0, 0.0)
    while i < len(parts):
        if parts[i].isalpha():
            letter = parts[i]
            i += 1
        kind, near = letter.upper(), letter.islower()
        v = [float(n) for n in parts[i : i + _TAKES[kind]]]
        i += _TAKES[kind]
        ox, oy = (x, y) if near else (0.0, 0.0)
        if kind == "Z":
            out.append(("Z", ()))
            x, y = sx, sy
        elif kind == "M":
            x, y = ox + v[0], oy + v[1]
            sx, sy = x, y
            out.append(("M", (x, y)))
            letter = "l" if near else "L"  # more pairs after a move are lines
        elif kind in "LHV":
            x, y = (ox + v[0], oy + v[1]) if kind == "L" else (ox + v[0], y) if kind == "H" else (x, oy + v[0])
            out.append(("L", (x, y)))
        elif kind in "CS":
            if kind == "S":
                first = (2 * x - held[0], 2 * y - held[1]) if last in "CS" and last else (x, y)
                v = [first[0] - ox, first[1] - oy, *v]
            pts = [v[k] + (ox if k % 2 == 0 else oy) for k in range(6)]
            out.append(("C", tuple(pts)))
            held, (x, y) = (pts[2], pts[3]), (pts[4], pts[5])
        elif kind in "QT":
            if kind == "T":
                first = (2 * x - held[0], 2 * y - held[1]) if last in "QT" and last else (x, y)
                v = [first[0] - ox, first[1] - oy, *v]
            qx, qy, ex, ey = ox + v[0], oy + v[1], ox + v[2], oy + v[3]
            out.append(("C", (x + (qx - x) * 2 / 3, y + (qy - y) * 2 / 3, ex + (qx - ex) * 2 / 3, ey + (qy - ey) * 2 / 3, ex, ey)))
            held, (x, y) = (qx, qy), (ex, ey)
        elif kind == "A":
            ex, ey = ox + v[5], oy + v[6]
            out += _arc(x, y, abs(v[0]), abs(v[1]), math.radians(v[2]), bool(v[3]), bool(v[4]), ex, ey)
            x, y = ex, ey
        last = kind
    return out


def _arc(x1: float, y1: float, rx: float, ry: float, turn: float, big: bool, sweep: bool, x2: float, y2: float) -> list[Segment]:
    """An SVG arc as curves (the SVG standard's own working, its appendix on arcs)."""
    if not rx or not ry or (x1, y1) == (x2, y2):
        return [("L", (x2, y2))]
    cos, sin = math.cos(turn), math.sin(turn)
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    px, py = cos * dx + sin * dy, -sin * dx + cos * dy
    grow = px * px / (rx * rx) + py * py / (ry * ry)
    if grow > 1:
        rx, ry = rx * math.sqrt(grow), ry * math.sqrt(grow)
    low = rx * rx * py * py + ry * ry * px * px
    share = math.sqrt(max(0.0, (rx * rx * ry * ry - low) / low)) * (-1 if big == sweep else 1)
    cxp, cyp = share * rx * py / ry, -share * ry * px / rx
    cx, cy = cos * cxp - sin * cyp + (x1 + x2) / 2, sin * cxp + cos * cyp + (y1 + y2) / 2
    a1 = math.atan2((py - cyp) / ry, (px - cxp) / rx)
    a2 = math.atan2((-py - cyp) / ry, (-px - cxp) / rx)
    sweep_by = a2 - a1
    if sweep and sweep_by < 0:
        sweep_by += 2 * math.pi
    elif not sweep and sweep_by > 0:
        sweep_by -= 2 * math.pi
    pieces = max(1, math.ceil(abs(sweep_by) / (math.pi / 2) - 1e-9))
    step = sweep_by / pieces
    k = 4 / 3 * math.tan(step / 4)
    out: list[Segment] = []

    def at(ux: float, uy: float) -> tuple[float, float]:
        return cx + cos * rx * ux - sin * ry * uy, cy + sin * rx * ux + cos * ry * uy

    for n in range(pieces):
        a, b = a1 + n * step, a1 + (n + 1) * step
        one = at(math.cos(a) - k * math.sin(a), math.sin(a) + k * math.cos(a))
        two = at(math.cos(b) + k * math.sin(b), math.sin(b) - k * math.cos(b))
        out.append(("C", (*one, *two, *at(math.cos(b), math.sin(b)))))
    return out


def shape(slide: Any, name: str, x: float, y: float, size: float, colour: str, *, weight: float = 2.0, alpha: float | None = None) -> Any:
    """Draw the picture called ``name`` on a slide, ``size`` inches across, as one outline."""
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.oxml import parse_xml
    from pptx.oxml.ns import nsdecls, qn
    from pptx.util import Inches

    fine = 1000  # path units to a square of the grid
    lines: list[str] = []
    for kind, v in segments(icons()[name]):
        if kind == "Z":
            lines.append("<a:close/>")
            continue
        points = "".join(f'<a:pt x="{round(v[k] * fine)}" y="{round(v[k + 1] * fine)}"/>' for k in range(0, len(v), 2))
        tag = {"M": "moveTo", "L": "lnTo", "C": "cubicBezTo"}[kind]
        lines.append(f"<a:{tag}>{points}</a:{tag}>")
    drawn = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(size), Inches(size))
    drawn.name = f"Icon: {name}"
    if (style := drawn._element.find(qn("p:style"))) is not None:
        drawn._element.remove(style)
    props = drawn._element.spPr
    props.replace(
        props.find(qn("a:prstGeom")),
        parse_xml(
            f'<a:custGeom {nsdecls("a")}><a:avLst/><a:gdLst/><a:ahLst/><a:cxnLst/><a:rect l="0" t="0" r="r" b="b"/>'
            f'<a:pathLst><a:path w="{GRID * fine}" h="{GRID * fine}" fill="none">{"".join(lines)}</a:path></a:pathLst></a:custGeom>'
        ),
    )
    props.append(parse_xml(f'<a:noFill {nsdecls("a")}/>'))
    see = f'<a:alpha val="{round(alpha * 100000)}"/>' if alpha is not None else ""
    props.append(
        parse_xml(
            f'<a:ln {nsdecls("a")} w="{round(weight * 12700)}" cap="rnd"><a:solidFill><a:srgbClr val="{colour}">{see}</a:srgbClr></a:solidFill><a:round/></a:ln>'
        )
    )
    return drawn
