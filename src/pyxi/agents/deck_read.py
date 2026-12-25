"""A PowerPoint file read as what is on each slide: the words in reading order, the pictures,
tables, charts, links and notes. For giving a deck a new look without losing anything of it
(deck_restyle.py). What only its own program can draw, SmartArt, a video, a flowchart, is carried
over as it is (:func:`place`)."""

from __future__ import annotations

import copy
import logging
import re
import unicodedata
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

EMU = 914400
_SMALL = str.maketrans("0123456789+-=()n", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₙ")
_RAISED = str.maketrans("0123456789+-=()n", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿ")


@dataclass
class Line:
    text: str
    level: int = 0
    box: int = 0  # which text box it was in
    size: float = 0.0


@dataclass
class OldSlide:
    n: int
    title: str = ""
    lines: list[Line] = field(default_factory=list)
    pictures: list[bytes] = field(default_factory=list)
    tables: list[list[list[str]]] = field(default_factory=list)
    charts: list[dict[str, Any]] = field(default_factory=list)
    links: list[tuple[str, str]] = field(default_factory=list)  # (the words, the address)
    notes: str = ""
    hidden: bool = False
    moves: bool = False  # it had animations
    kept: list[Any] = field(default_factory=list)  # shapes to carry over as they are
    first: bool = False  # drawn from a title-slide layout
    opener: bool = False  # drawn from a section layout


def words(text: str) -> Counter[str]:
    """Its words and figures, counted: how a slide is compared with what it was."""
    return Counter(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold()))


def _said(p: Any) -> str:
    """A paragraph's words, its small and raised figures (CO₂, m²) kept as such."""
    out = []
    for el in p._p.iterchildren():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "br":
            out.append(" ")
        elif tag in ("r", "fld"):
            t = "".join(x.text or "" for x in el if x.tag.endswith("}t"))
            lift = next((int(x.get("baseline") or 0) for x in el if x.tag.endswith("}rPr")), 0)
            if lift and len(t) <= 4 and all(c in "0123456789+-=()n" for c in t):
                t = t.translate(_SMALL if lift < 0 else _RAISED)
            out.append(t)
        elif tag == "AlternateContent" or tag == "m":
            raise ValueError("an equation")
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _chart(shape: Any) -> dict[str, Any] | None:
    """A chart's figures when the deck's own charts can show them, else None."""
    chart = shape.chart
    plots = list(chart.plots)
    kind = str(chart.chart_type).split(".")[-1].split(" ")[0]
    ours = {"COLUMN_CLUSTERED": "column", "BAR_CLUSTERED": "bar", "LINE": "line", "LINE_MARKERS": "line", "PIE": "pie"}.get(kind)
    if ours is None or len(plots) != 1:
        return None
    cats = [str(c) for c in plots[0].categories]
    series = [(s.name or "", list(s.values)) for s in plots[0].series]
    if not cats or not series or len(cats) > 24 or len(series) > 4 or any(v is None for _, vs in series for v in vs) or any(len(vs) != len(cats) for _, vs in series):
        return None
    out: dict[str, Any] = {"chart_type": ours, "data": {"categories": cats, "series": [(n, [float(v) for v in vs]) for n, vs in series]}}

    def named(thing: Any) -> str:
        try:
            return thing.text_frame.text.strip()
        except Exception:
            return ""

    if chart.has_title and named(chart.chart_title):
        out["name"] = named(chart.chart_title)
    if ours != "pie":
        for key, axis in (("x_name", "category_axis"), ("y_name", "value_axis")):
            try:
                if getattr(chart, axis).has_title:
                    out[key] = named(getattr(chart, axis).axis_title)
            except (ValueError, AttributeError):
                continue
    try:
        ser = plots[0].series[0]._element
        code = ser.xpath("string(.//c:numCache/c:formatCode)")
        if code:
            out["number_format"] = str(code)
    except Exception:
        pass
    return out


def _flat(shapes: Any) -> list[Any]:
    """The shapes on a slide, a group of only words and pictures opened up."""
    from pptx.enum.shapes import MSO_SHAPE_TYPE as T

    out = []
    for s in shapes:
        if s.shape_type == T.GROUP:
            inner = _flat(s.shapes)
            pieces = [i for i in inner if i.shape_type == T.PICTURE or (i.has_text_frame and i.text_frame.text.strip())]
            out += inner if len(pieces) <= 1 else [s]
        else:
            out.append(s)
    return out


def read(path: Path) -> list[OldSlide]:
    """Every slide of a deck, in order. Blocking."""
    from pptx import Presentation

    prs = Presentation(str(path))
    wide, tall = prs.slide_width, prs.slide_height
    out = [_slide(s, n, wide, tall) for n, s in enumerate(prs.slides, 1)]
    # The same few words on most slides are a footer: the new look has its own.
    if len(out) >= 4:
        often = Counter(t for s in out for t in {ln.text for ln in s.lines})
        for s in out:
            s.lines = [ln for ln in s.lines if often[ln.text] < max(3, 0.6 * len(out))]
    return out


def _slide(slide: Any, n: int, wide: int, tall: int) -> OldSlide:
    from pptx.enum.shapes import MSO_SHAPE_TYPE as T
    from pptx.enum.shapes import PP_PLACEHOLDER as P

    old = OldSlide(n, hidden=slide._element.get("show") == "0", moves=bool(slide._element.xpath("./p:timing//p:anim | ./p:timing//p:animEffect | ./p:timing//p:set")))
    layout = (slide.slide_layout.name or "").casefold()
    old.first, old.opener = "title slide" in layout or layout == "title", "section" in layout
    if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
        old.notes = slide.notes_slide.notes_text_frame.text
    shapes = _flat(slide.shapes)
    title = slide.shapes.title
    texts: list[tuple[int, int, Any]] = []
    drawn = joined = 0
    for s in shapes:
        kind = s.shape_type
        if s.is_placeholder and s.placeholder_format.type in (P.SLIDE_NUMBER, P.DATE, P.FOOTER):
            continue
        if kind == T.LINE or s._element.tag.endswith("}cxnSp"):
            joined += 1
            old.kept.append(s)
        elif getattr(s, "has_table", False) and s.has_table:
            if any(c.is_merge_origin for r in s.table.rows for c in r.cells):
                old.kept.append(s)
            else:
                old.tables.append([[" ".join(p for p in (_said(q) for q in c.text_frame.paragraphs) if p) for c in r.cells] for r in s.table.rows])
        elif getattr(s, "has_chart", False) and s.has_chart:
            found = _chart(s)
            if found is None:
                old.kept.append(s)
            else:
                old.charts.append(found)
        elif kind == T.PICTURE or (kind == T.PLACEHOLDER and s._element.tag.endswith("}pic")):
            if s.width * s.height < wide * tall * 0.012:
                continue  # a logo or a little sign in a corner
            old.pictures.append(_as_seen(s))
        elif kind in (T.GROUP, T.MEDIA, T.EMBEDDED_OLE_OBJECT, T.LINKED_OLE_OBJECT, T.IGX_GRAPHIC) or s._element.tag.endswith("}graphicFrame"):
            old.kept.append(s)
        elif s.has_text_frame and s.text_frame.text.strip():
            if title is not None and s.shape_id == title.shape_id:
                old.title = " ".join(t for t in (_said(p) for p in s.text_frame.paragraphs) if t)
                _links(s, old)
                continue
            if kind == T.AUTO_SHAPE:
                drawn += 1
            texts.append((s.top or 0, s.left or 0, s))
    # Boxes joined by lines are a flowchart: what joins what is part of what it says.
    if joined >= 1 and drawn >= 2:
        old.kept = [s for s in shapes if (title is None or s.shape_id != title.shape_id) and not (s.is_placeholder and s.placeholder_format.type in (P.SLIDE_NUMBER, P.DATE, P.FOOTER))]
        old.pictures, old.tables, old.charts = [], [], []
        return old
    old.kept = [s for s in old.kept if s.shape_type != T.LINE and not s._element.tag.endswith("}cxnSp")]  # only a rule
    band = max(1, tall // 14)
    for i, (_, _, s) in enumerate(sorted(texts, key=lambda t: (t[0] // band, t[1]))):
        for p in s.text_frame.paragraphs:
            if said := _said(p):
                if re.fullmatch(r"\d{1,3}", said) and int(said) == n and s.top > tall * 0.85:
                    continue
                size = next((r.font.size.pt for r in p.runs if r.font.size), 0.0)
                old.lines.append(Line(said, p.level or 0, i, size))
        _links(s, old)
    if not old.title and old.lines and not old.kept:
        big = max(old.lines, key=lambda ln: ln.size)
        if len(big.text) <= 140 and ((big.size and big.size > 1.25 * min((ln.size for ln in old.lines if ln.size), default=big.size)) or old.lines[0] is big):
            old.title = big.text
            old.lines.remove(big)
    return old


def _as_seen(shape: Any) -> bytes:
    """A picture as the slide shows it: with its crop."""
    import io

    from PIL import Image

    blob = shape.image.blob
    crop = [shape.crop_left, shape.crop_top, shape.crop_right, shape.crop_bottom]
    if any(c > 0.005 for c in crop) and all(c >= 0 for c in crop):
        try:
            with Image.open(io.BytesIO(blob)) as im:
                w, h = im.size
                cut = im.crop((round(w * crop[0]), round(h * crop[1]), round(w * (1 - crop[2])), round(h * (1 - crop[3]))))
                out = io.BytesIO()
                cut.save(out, "PNG")
                return out.getvalue()
        except Exception:
            return blob
    return blob


def _links(shape: Any, old: OldSlide) -> None:
    for p in shape.text_frame.paragraphs:
        for r in p.runs:
            try:
                address = r.hyperlink.address
            except Exception:
                address = None
            if address and r.text.strip():
                old.links.append((r.text.strip(), address))


def is_photo(blob: bytes) -> bool:
    """A photograph rather than a drawing, a chart or a screenshot: many colours, and few of
    its points exactly like the one beside them."""
    import io

    from PIL import Image, ImageChops

    try:
        with Image.open(io.BytesIO(blob)) as im:
            if im.mode in ("RGBA", "LA", "P") and "A" in im.convert("RGBA").getbands() and im.convert("RGBA").getextrema()[3][0] < 250:
                return False
            small = im.convert("RGB").resize((160, 120))
        flat = ImageChops.difference(small, ImageChops.offset(small, 1, 0)).convert("L").histogram()[0] / (160 * 120)
        return flat < 0.3 and len(small.quantize(64).getcolors() or []) > 40
    except Exception:
        return False


# ---------------------------------------------------------------------------- carrying a shape over
def place(shapes: list[Any], source_part: Any, wide: int, tall: int) -> Callable[[Any, tuple[float, float, float, float]], None]:
    """What puts these shapes, as they are, into an area of another deck's slide."""

    def put(slide: Any, area: tuple[float, float, float, float]) -> None:
        boxes = [(s.left or 0, s.top or 0, (s.left or 0) + (s.width or 0), (s.top or 0) + (s.height or 0)) for s in shapes]
        x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
        x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
        ax, ay, aw, ah = (v * EMU for v in area)
        grow = min(aw / max(1, x1 - x0), ah / max(1, y1 - y0), 1.4)
        dx, dy = ax + (aw - (x1 - x0) * grow) / 2, ay + (ah - (y1 - y0) * grow) / 2
        # Moved and shrunk together, as one group: their places to one another stay.
        for el in copies(shapes, source_part, slide.part):
            _set_place(el, lambda x, y, w, h: (dx + (x - x0) * grow, dy + (y - y0) * grow, w * grow, h * grow))
            if abs(grow - 1) > 0.03:
                _set_sizes(el, grow)
            _no_gloss(el)
            slide.shapes._spTree.append(el)

    return put


def _set_place(el: Any, where: Callable[[float, float, float, float], tuple[float, float, float, float]]) -> None:
    for xfrm in el.xpath("./p:spPr/a:xfrm | ./p:grpSpPr/a:xfrm | ./p:xfrm"):
        off, ext = xfrm.find("{*}off"), xfrm.find("{*}ext")
        if off is None or ext is None:
            continue
        x, y, w, h = where(*(float(v) for v in (off.get("x"), off.get("y"), ext.get("cx"), ext.get("cy"))))
        off.set("x", str(round(x)))
        off.set("y", str(round(y)))
        ext.set("cx", str(max(0, round(w))))
        ext.set("cy", str(max(0, round(h))))


def _no_gloss(el: Any) -> None:
    """A shape that takes its fill from the theme's old glossy styles: the same colour, flat. The
    gloss fades to near white, and the white words on it went with it."""
    for shape in el.iter("{http://schemas.openxmlformats.org/presentationml/2006/main}sp"):
        props, ref = shape.find("{*}spPr"), shape.find("{*}style/{*}fillRef")
        if props is None or ref is None or ref.get("idx") in (None, "0") or not len(ref):
            continue
        if any(props.find(f"{{*}}{k}") is not None for k in ("solidFill", "gradFill", "noFill", "blipFill", "pattFill", "grpFill")):
            continue
        shaped = next((g for k in ("prstGeom", "custGeom") if (g := props.find(f"{{*}}{k}")) is not None), None)
        if shaped is None:
            continue
        fill = shaped.makeelement(f"{{{A}}}solidFill", {})
        fill.append(copy.deepcopy(ref[0]))
        shaped.addnext(fill)
        if (effect := shape.find("{*}style/{*}effectRef")) is not None:
            effect.set("idx", "0")


def _set_sizes(el: Any, grow: float) -> None:
    for run in el.iter(f"{{{A}}}r"):
        props = run.find("{*}rPr")
        if props is None:
            props = run.makeelement(f"{{{A}}}rPr", {})
            run.insert(0, props)
        size = props.get("sz") or "1800"  # what a shape's words are when it doesn't say
        props.set("sz", str(max(800, round(int(size) * grow))))


A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_COPIED = 0


def copies(shapes: list[Any], source_part: Any, target_part: Any) -> list[Any]:
    """The shapes' own XML, with what each refers to (a picture, a chart and its workbook, a
    video) taken along into the other file."""
    global _COPIED
    from pptx.opc.packuri import PackURI

    out = []
    taken: dict[str, str] = {}
    moved: set[int] = set()

    def rename(part: Any) -> None:
        """A name no part of the other file has, for it and for what it brings."""
        global _COPIED
        if id(part) in moved:
            return
        moved.add(id(part))
        _COPIED += 1
        name = str(part.partname)
        stem, _, ext = name.rpartition(".")
        stem = re.sub(r"\d+$", "", stem)
        part.partname = PackURI(f"{stem}{9000 + _COPIED}.{ext}")
        for rel in getattr(part, "rels", {}).values():
            if not rel.is_external:
                rename(rel.target_part)

    for shape in shapes:
        el = copy.deepcopy(shape._element)
        for node in el.iter():
            for key, value in list(node.attrib.items()):
                if not key.startswith("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}") or not value:
                    continue
                if value not in taken:
                    try:
                        rel = source_part.rels[value]
                    except KeyError:
                        continue
                    if rel.is_external:
                        taken[value] = target_part.relate_to(rel.target_ref, rel.reltype, is_external=True)
                    elif rel.reltype.endswith("/slide"):
                        continue  # a jump to another slide of the old file
                    else:
                        rename(rel.target_part)
                        taken[value] = target_part.relate_to(rel.target_part, rel.reltype)
                node.set(key, taken[value])
        # A placeholder takes its place and looks from its layout, which stays behind.
        for ph in el.xpath(".//p:nvPr/p:ph"):
            ph.getparent().remove(ph)
        if not el.xpath("./p:spPr/a:xfrm | ./p:grpSpPr/a:xfrm | ./p:xfrm") and (sp := el.find("{*}spPr")) is not None:
            from pptx.oxml import parse_xml
            from pptx.oxml.ns import nsdecls

            sp.insert(0, parse_xml(f'<a:xfrm {nsdecls("a")}><a:off x="{shape.left or 0}" y="{shape.top or 0}"/><a:ext cx="{shape.width or 0}" cy="{shape.height or 0}"/></a:xfrm>'))
        out.append(el)
    return out
